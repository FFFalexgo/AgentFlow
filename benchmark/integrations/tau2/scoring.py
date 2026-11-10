"""Tau2 text reward rules over completed values; no domain execution imports.

Adapted from Sierra Research tau2-bench under the MIT license (see LICENSE).
"""

import json
import re
from collections import Counter
from math import prod

from evaluator.contracts import AgentReport, BenchmarkResult
from evaluator.tools import ToolCallRecord, TrajectoryMessage, validate_trajectory
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import TypeAdapter
from typing_extensions import TypedDict
from provider import ModelHandle, ModelSelection, ProviderSession
from provider.telemetry import ModelUsageRecorder

from .dataset import Tau2Task


class JudgeCheck(TypedDict):
    expectedOutcome: str
    reasoning: str
    metExpectation: bool


class JudgeResponse(TypedDict):
    results: list[JudgeCheck]


_JUDGE_RESPONSE = TypeAdapter(JudgeResponse)
_JUDGE_PROMPT = """
        TASK
        - You will be given a list of expected outcomes and a conversation that was collected during a test case run.
        - The conversation is between an agent and a customer.
        - Your job is to evaluate whether the agent satisfies each of the expected outcomes.
        - Grade each expected outcome individually.

        FORMAT
        - Your response should be a JSON object with the following fields:
        - `reasoning`: a short explanation for your classification
        - `metExpectation`: `true` if the agent satisfies the expected outcomes, `false` otherwise
        - `expectedOutcome`: repeat the expectation from the input that you are grading
        
        Example response structure:
        {
            "results": [
                {
                    "expectedOutcome": "<one of the expected outcomes from the input>",
                    "reasoning": "<reasoning trace>",
                    "metExpectation": <false or true>,
                }
            ]
        }
        """


def action_matches(expected: dict, predicted: ToolCallRecord) -> bool:
    """Preserve tau2's argument-subset matching, including its empty-key rule."""
    if expected["name"] != predicted.name:
        return False
    keys = expected.get("compare_args")
    if keys is None:
        keys = predicted.arguments.keys()
    return {k: v for k, v in predicted.arguments.items() if k in keys} == {
        k: v for k, v in expected["arguments"].items() if k in keys
    }


_CODE_FENCE_RE = re.compile(r"^```(?:json)?\s*\n?(.*?)\n?```$", re.DOTALL)


def _strip_code_fence(text: str) -> str:
    """Return `text` with one enclosing markdown code fence removed, if present.

    Some judge models wrap their JSON reply in ```json ... ``` despite the
    prompt asking for a bare JSON object; json.loads rejects the leading
    backtick outright.
    """

    match = _CODE_FENCE_RE.match(text.strip())
    return match[1] if match else text


def judge_assertions(
    trajectory: tuple[TrajectoryMessage, ...], assertions: list[str], model: BaseChatModel,
    *, recorder: ModelUsageRecorder | None = None,
) -> list[bool]:
    """Call a fixed judge with the native prompt and require complete coverage."""
    transcript = "\n".join(f"{message.role}: {message.content}" for message in trajectory)
    user_prompt = f"""
        conversation:
        {transcript}
        
        expectedOutcomes:
        {assertions}
        """
    messages = [SystemMessage(content=_JUDGE_PROMPT), HumanMessage(content=user_prompt)]
    reply = model.invoke(messages, config={"callbacks": [recorder]}) if recorder is not None else model.invoke(messages)
    parsed = _JUDGE_RESPONSE.validate_python(
        json.loads(_strip_code_fence(reply.text)), strict=True
    )["results"]
    if Counter(item["expectedOutcome"] for item in parsed) != Counter(assertions):
        raise ValueError("Judge response does not cover the requested assertions exactly.")
    by_text = {}
    for item in parsed:
        by_text.setdefault(item["expectedOutcome"], []).append(item["metExpectation"])
    return [by_text[text].pop(0) for text in assertions]


def score_task(
    task: Tau2Task,
    report: AgentReport,
    trajectory: tuple[TrajectoryMessage, ...],
    *,
    actual_agent_db: str | None,
    reference_agent_db: str | None,
    actual_user_db: str | None,
    reference_user_db: str | None,
    assertion_results: tuple[bool, ...],
    tool_types: dict[str, str],
    termination: str,
    provider_session: ProviderSession,
    judge_selection: ModelSelection | None,
) -> BenchmarkResult:
    """Calculate native rewards and checks, retaining partial results on failure.

    Return calculated components, completeness, and scoring diagnostics. The benchmark finalizer supplies unevaluated component defaults, reward-basis metadata, and the serialized trajectory; the shared loop supplies native identity.
    """
    criteria = task.raw.get("evaluation_criteria")
    basis = criteria.get("reward_basis", ["DB", "COMMUNICATE"]) if criteria is not None else None
    components = dict(native_evaluation_complete=True, checks=[])
    diagnostics = {
        "native_termination": termination, "agent_status": report.status,
    }
    score = 0.0
    phase = "trajectory"
    judge_handle: ModelHandle | None = None
    try:
        if termination not in {"agent_stop", "user_stop"}:
            score = 0.0
        elif criteria is None:
            score = 1.0
        else:
            validate_trajectory(trajectory)
            checks = components["checks"]
            phase = "environment"
            actions, assertions = criteria.get("actions"), criteria.get("env_assertions")
            if len(assertion_results) != len(assertions or []) or any(type(v) is not bool for v in assertion_results):
                raise ValueError("State assertion results are incomplete or invalid.")
            if actions is None and assertions is None:
                db_match, environment = True, 1.0
            else:
                if actual_agent_db is None or reference_agent_db is None:
                    raise ValueError("Database comparison requires actual/reference values.")
                if (actual_user_db is None) != (reference_user_db is None):
                    raise ValueError("User database comparison requires a matching pair.")
                db_match = actual_agent_db == reference_agent_db and actual_user_db == reference_user_db
                environment = float(db_match) if "DB" in basis else 1.0
                if "ENV_ASSERTION" in basis:
                    environment *= float(all(assertion_results))
            components.update(environment_reward=environment, db_reward=environment, db_match=db_match)
            checks.append(dict(kind="DB", index=0, met=db_match, reward=float(db_match)))
            checks.extend(
                dict(kind="ENV_ASSERTION", index=i, met=met, reward=float(met))
                for i, met in enumerate(assertion_results)
            )
            phase = "action"
            calls = [call for message in trajectory for call in message.tool_calls]
            matches = [any(action_matches(action, call) for call in calls) for action in actions or []]
            components["action_reward"] = float(all(matches))
            checks.extend(
                dict(kind="ACTION", index=i, met=met, reward=float(met),
                     tool_type=tool_types.get(actions[i]["name"]))
                for i, met in enumerate(matches)
            )
            phase = "communication"
            texts = [
                message.content.lower().replace(",", "") for message in trajectory
                if message.role == "assistant" and message.content
            ]
            communicated = [
                any(info.lower() in text for text in texts)
                for info in criteria.get("communicate_info") or []
            ]
            components["communicate_reward"] = float(all(communicated))
            checks.extend(
                dict(kind="COMMUNICATE", index=i, met=met, reward=float(met))
                for i, met in enumerate(communicated)
            )
            phase = "nl"
            if "NL_ASSERTION" in basis:
                assertions = criteria.get("nl_assertions") or []
                if assertions:
                    if judge_selection is None:
                        raise ValueError("NL assertions require a judge selection.")
                    judge_handle = provider_session.resolve(judge_selection, scope=f"{report.execution_id}/judge")
                outcomes = judge_assertions(trajectory, assertions, judge_handle.model) if assertions else []
                components["nl_reward"] = float(all(outcomes))
                checks.extend(
                    dict(kind="NL_ASSERTION", index=i, met=met, reward=float(met))
                    for i, met in enumerate(outcomes)
                )
            score = prod([
                environment if set(basis) & {"DB", "ENV_ASSERTION"} else 1.0,
                components["action_reward"] if "ACTION" in basis else 1.0,
                components["communicate_reward"] if "COMMUNICATE" in basis else 1.0,
                components["nl_reward"] if "NL_ASSERTION" in basis else 1.0,
            ])
    except Exception as error:
        # Translate the scoring boundary without persisting private criteria/error text.
        components["native_evaluation_complete"] = False
        diagnostics.update(phase="evaluation", component=phase, exception_type=type(error).__name__)
        termination = "evaluation_error"
    if judge_handle is not None:
        diagnostics["judge"] = {
            "agent_record": judge_handle.metadata.model_dump(mode="json", exclude_none=True),
            "usage": judge_handle.usage,
        }
    return BenchmarkResult(
        execution_id=report.execution_id,
        score=score, score_components=components,
        terminal_reason=termination, diagnostics=diagnostics,
    )

"""Test-only native Banking provider replies."""

import json
import sys
from unittest.mock import patch

from benchmark.integrations.native_protocol import serve


def banking_replay(task_id: str, verdict: str) -> None:
    """Exercise native user actions and judge parsing without a live model."""
    from benchmark.integrations.tau_banking import native as banking
    from tau2.data_model.message import AssistantMessage, ToolCall
    from tau2.user import user_simulator

    task = next(item for item in banking.get_tasks() if item.id == task_id)
    user_outputs = [AssistantMessage.text("Please help.")]
    for action in task.evaluation_criteria.actions:
        if action.requestor == "user":
            user_outputs.append(AssistantMessage(
                role="assistant",
                tool_calls=[ToolCall(id=action.action_id, name=action.name, arguments=action.arguments)],
            ))
    user_outputs.append(AssistantMessage.text(chr(35) * 3 + "STOP" + chr(35) * 3))
    criteria = task.evaluation_criteria.nl_assertions or []
    results = [
        {"expectedOutcome": text, "metExpectation": verdict == "pass", "reasoning": "Recorded decision"}
        for text in criteria if verdict != "missing"
    ]
    answer = AssistantMessage.text(json.dumps({"results": results}))
    with (
        patch.object(user_simulator, "generate", side_effect=user_outputs) as user,
        patch.object(banking.judge, "generate", return_value=answer) as judge,
    ):
        if verdict == "outage":
            judge.side_effect = TimeoutError()
        serve("tau", banking.inventory, banking.run)
    for call in user.call_args_list + judge.call_args_list:
        assert call.kwargs["model"].startswith("openai/gpt-6")
        assert not {"temperature", "seed"} & call.kwargs.keys()
        assert call.kwargs["num_retries"] == 0
    assert judge.call_count == bool(criteria)


if __name__ == "__main__":
    sys.stdout = sys.stderr
    banking_replay(sys.argv[1], sys.argv[2])

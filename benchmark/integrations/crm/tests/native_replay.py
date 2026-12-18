"""Test-only native CRM provider replies."""

import json
import sys
from unittest.mock import AsyncMock, patch

from benchmark.integrations.native_protocol import serve


def crm_replay(verdict: str) -> None:
    """Use real native simulator parsing, semantic grading and post-turn state validation."""
    from benchmark.integrations.crm import native as crm
    from harness.models import ChatResponse

    factory = crm.runner._create_agent
    user = AsyncMock()
    user.chat.side_effect = [
        ChatResponse(content=json.dumps({"stop": not text, "exit_conditions_met": not text, "message": text}))
        for text in ("Please return my order.", "Can you check it?", "")
    ]
    judge = AsyncMock()
    if verdict == "outage":
        judge.chat.side_effect = TimeoutError()
    else:
        judge.chat.return_value = ChatResponse(content=json.dumps({
            "criteria": [{
                "criterion_id": "criterion_1", "met": True,
                "evidence": ["I cannot return that order."], "explanation": "Declined",
            }],
            "contradiction_found": False, "contradiction_evidence": "",
        }))
    original = crm.TurnAgent.run

    async def last_turn(agent, user_message, history):
        response = await original(agent, user_message, history)
        if verdict == "protected" and history:
            agent.environment.data["orders"]["ORD-9002"]["status"] = "Returned"
        return response

    with (
        patch.object(crm.runner, "_create_llm_client", side_effect=[user, judge]) as clients,
        patch.object(crm.TurnAgent, "run", last_turn),
    ):
        serve("crm", crm.inventory, crm.run)
    assert all(c.args[1].startswith("openai/gpt-6") for c in clients.call_args_list)
    assert crm.runner._create_agent is factory
    assert judge.chat.await_count == (0 if verdict == "unasserted" else 1)


if __name__ == "__main__":
    sys.stdout = sys.stderr
    crm_replay(sys.argv[2])

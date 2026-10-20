import base64
import json
from datetime import datetime

import pytest
from langchain_core.messages import AIMessage

from executor.telemetry.trajectory import write_trajectory


@pytest.mark.parametrize(
    "redacted_content", [b"\xff\x00opaque-reasoning", b"valid-utf8", b""]
)
def test_write_trajectory_base64_encodes_provider_bytes(
    tmp_path, redacted_content
) -> None:
    message = AIMessage(
        content=[
            {
                "type": "reasoning_content",
                "reasoning_content": {
                    "type": "redacted_reasoning",
                    "redacted_content": redacted_content,
                },
            }
        ],
        response_metadata={"received_at": datetime(2026, 1, 1)},
    )

    relative_path = write_trajectory(
        audit_directory=tmp_path,
        owner_id="process",
        attempt=1,
        messages=[message],
    )

    written = json.loads((tmp_path / relative_path).read_text(encoding="utf-8"))
    encoded = written[0]["content"][0]["reasoning_content"]["redacted_content"]
    assert base64.b64decode(encoded) == redacted_content
    assert written[0]["response_metadata"]["received_at"] == "2026-01-01T00:00:00"
    assert message.content[0]["reasoning_content"]["redacted_content"] == redacted_content

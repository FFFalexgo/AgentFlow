"""Persist per-node-attempt message trajectories for audit and debugging."""

import base64
import json
from pathlib import Path
from typing import Any

TRAJECTORY_DIRECTORY_NAME = "trajectories"


# ---------------------------------------------------------------------------
# Original trajectory file writer (unchanged)
# ---------------------------------------------------------------------------


def serialize_messages(messages: list[Any]) -> list[dict[str, Any]]:
    """Convert LangChain message objects into plain JSON-safe dicts.

    Input: messages -- a list of LangChain message objects (or plain dicts)
        from one Deep Agent attempt.
    Output: list[dict] using each message's native schema (type, content,
        additional_kwargs, response_metadata, id, tool_calls, etc.).
    Example: serialize_messages([HumanMessage(content="hi")]) ->
        [{"type": "human", "content": "hi", "additional_kwargs": {}, ...}]
    """

    serialized = []
    for message in messages:
        if hasattr(message, "model_dump"):
            # "json" mode so provider-native bytes blocks (e.g. an OpenAI
            # reasoning message's redacted_content on Bedrock) come out
            # base64-encoded instead of raw bytes, which json.dumps rejects.
            value = message.model_dump(mode="json")
        elif hasattr(message, "dict"):
            value = message.dict()
        elif isinstance(message, dict):
            value = message
        else:
            value = {
                "type": getattr(message, "type", type(message).__name__),
                "content": getattr(message, "content", str(message)),
            }
        serialized.append(_json_safe(value))
    return serialized


def _json_safe(value: Any) -> Any:
    """Copy nested provider data, base64-encoding opaque byte blobs."""

    if isinstance(value, bytes):
        return base64.b64encode(value).decode("ascii")
    if isinstance(value, dict):
        return {key: _json_safe(item) for key, item in value.items()}
    if isinstance(value, list | tuple):
        return [_json_safe(item) for item in value]
    return value


def write_trajectory(
    *,
    audit_directory: Path,
    owner_id: str,
    attempt: int,
    messages: list[Any],
) -> str:
    """Write one attempt's message history under the audit directory.

    Input: audit_directory -- workspace.audit_directory; owner_id -- a graph
        node ID or a hook ID; attempt -- the attempt number; messages -- raw
        LangChain messages from that attempt's Deep Agent invocation.
    Output: str -- the path relative to audit_directory that was written.
    Example: write_trajectory(audit_directory=Path("/w/audit"),
        owner_id="check_income", attempt=1, messages=[...]) ->
        "trajectories/check_income-1.json"
    """

    directory = audit_directory / TRAJECTORY_DIRECTORY_NAME
    directory.mkdir(parents=True, exist_ok=True)
    relative_path = f"{TRAJECTORY_DIRECTORY_NAME}/{owner_id}-{attempt}.json"
    (audit_directory / relative_path).write_text(
        json.dumps(serialize_messages(messages), indent=2, ensure_ascii=False)
        + "\n",
        encoding="utf-8",
    )
    return relative_path


# ---------------------------------------------------------------------------
# Structured trajectory builder
# ---------------------------------------------------------------------------


def build_trajectory(messages: list[Any]) -> dict[str, Any] | None:
    """Convert a flat list of LangChain messages into a Trajectory dict.

    Groups messages into turns where each turn is one LLM request→response
    cycle. Returns None if no AI messages are found.
    """

    serialized = serialize_messages(messages)
    if not serialized:
        return None

    turns = _group_into_turns(serialized)
    if not turns:
        return None

    return {"turns": turns}


def build_execution_summary(
    entries: list[dict[str, Any]],
    hook_entries: list[dict[str, Any]],
) -> dict[str, Any]:
    """Compute execution-level aggregate statistics from all nodes and hooks.

    Fields that were not tracked (usage/trajectory absent from all entries)
    are omitted from the summary entirely.
    """

    total_nodes = len(entries)
    total_hooks = len(hook_entries)
    total_turns = 0
    total_tool_invocations = 0
    tools_used: set[str] = set()
    nodes_by_status: dict[str, int] = {
        "completed": 0,
        "failed": 0,
        "blocked": 0,
        "needs_review": 0,
    }

    total_input_tokens = 0
    total_output_tokens = 0
    total_cache_read_tokens = 0
    total_cache_write_tokens = 0
    total_model_latency_ms = 0
    total_call_latency_ms = 0

    # Accumulate from both node entries and hook entries
    all_items = list(entries) + list(hook_entries)

    # Detect whether usage/trajectory were tracked at all
    has_usage = any("usage" in item for item in all_items)
    has_trajectory = any("trajectory" in item for item in all_items)

    if has_usage:
        for item in all_items:
            usage = item.get("usage")
            if usage:
                total_input_tokens += usage.get("input_tokens", 0)
                total_output_tokens += usage.get("output_tokens", 0)
                total_cache_read_tokens += usage.get("cache_read_tokens", 0)
                total_cache_write_tokens += usage.get("cache_write_tokens", 0)
                total_model_latency_ms += usage.get("model_latency_ms", 0)
                total_call_latency_ms += usage.get("call_latency_ms", 0)

    if has_trajectory:
        for item in all_items:
            trajectory = item.get("trajectory")
            if trajectory and trajectory.get("turns"):
                turns = trajectory["turns"]
                total_turns += len(turns)
                for turn in turns:
                    invocations = turn.get("tool_invocations", [])
                    total_tool_invocations += len(invocations)
                    for inv in invocations:
                        tool_name = inv.get("tool_name", "")
                        if tool_name:
                            tools_used.add(tool_name)

    # Count node statuses (only from node entries, not hooks)
    for entry in entries:
        status = entry.get("status", "")
        if status in nodes_by_status:
            nodes_by_status[status] += 1

    # Compute total_elapsed_ms from earliest start to latest completion
    all_timestamps_start: list[str] = []
    all_timestamps_end: list[str] = []
    for item in all_items:
        started = item.get("started_at", "")
        completed = item.get("completed_at", "")
        if started:
            all_timestamps_start.append(started)
        if completed:
            all_timestamps_end.append(completed)

    total_elapsed_ms = 0
    if all_timestamps_start and all_timestamps_end:
        first_started = min(all_timestamps_start)
        last_completed = max(all_timestamps_end)
        total_elapsed_ms = _iso_diff_ms(first_started, last_completed)

    summary: dict[str, Any] = {
        "total_nodes": total_nodes,
        "total_hooks": total_hooks,
        "total_elapsed_ms": total_elapsed_ms,
        "nodes_by_status": nodes_by_status,
    }

    if has_usage:
        summary["total_usage"] = {
            "input_tokens": total_input_tokens,
            "output_tokens": total_output_tokens,
            "cache_read_tokens": total_cache_read_tokens,
            "cache_write_tokens": total_cache_write_tokens,
            "model_latency_ms": total_model_latency_ms,
            "call_latency_ms": total_call_latency_ms,
        }

    if has_trajectory:
        summary["total_turns"] = total_turns
        summary["total_tool_invocations"] = total_tool_invocations
        summary["tools_used"] = sorted(tools_used)

    return summary


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


def _group_into_turns(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Group flat messages into turns (request→response cycles).

    Each AI message constitutes one turn. The request_message is the
    non-AI message immediately before the AI response (human or last tool
    result from the previous turn). Tool invocations pair the AI's
    tool_calls with subsequent tool messages.

    Pattern examples:
      Single-turn:  [human, ai, tool(NodeResult)]
        → Turn 0: request=human, response=ai, tools=[tool]

      Multi-turn:   [human, ai, tool(read_file), ai, tool(NodeResult)]
        → Turn 0: request=human, response=ai[0], tools=[tool(read_file)]
        → Turn 1: request=tool(read_file), response=ai[1], tools=[tool(NodeResult)]
    """

    ai_indices = [
        index
        for index, message in enumerate(messages)
        if message.get("type") == "ai"
    ]
    if not ai_indices:
        return []

    turns = []
    for turn_index, ai_idx in enumerate(ai_indices):
        # Request message: the non-AI message immediately before this AI
        if ai_idx > 0:
            request_msg = messages[ai_idx - 1]
        else:
            request_msg = {"type": "human", "content": ""}

        ai_msg = messages[ai_idx]

        # Collect tool messages immediately after this AI message
        # (up to the next AI message or end of list)
        next_ai_idx = (
            ai_indices[turn_index + 1]
            if turn_index + 1 < len(ai_indices)
            else len(messages)
        )
        tool_messages = [
            messages[j]
            for j in range(ai_idx + 1, next_ai_idx)
            if messages[j].get("type") == "tool"
        ]

        tool_invocations = _build_tool_invocations(ai_msg, tool_messages)
        turn_usage = _extract_turn_usage(ai_msg)

        turns.append(
            {
                "turn_index": turn_index,
                "request_message": _format_message(request_msg),
                "response_message": _format_message(ai_msg),
                "tool_invocations": tool_invocations,
                "usage": turn_usage,
            }
        )

    return turns


def _build_tool_invocations(
    ai_msg: dict[str, Any],
    tool_messages: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Pair AI tool_calls with their corresponding tool result messages."""

    tool_calls = ai_msg.get("tool_calls", [])
    if not tool_calls:
        return []

    # Index tool messages by tool_call_id for matching
    tool_msg_by_id: dict[str, dict[str, Any]] = {}
    for tmsg in tool_messages:
        tc_id = tmsg.get("tool_call_id", "")
        if tc_id:
            tool_msg_by_id[tc_id] = tmsg

    invocations = []
    for tc in tool_calls:
        tc_id = tc.get("id", "")
        tool_msg = tool_msg_by_id.get(tc_id, {})
        content = tool_msg.get("content", "")

        # Handle content that might be a list (e.g., image results)
        if isinstance(content, list):
            content = _summarize_content_blocks(content)

        invocations.append(
            {
                "tool_call_id": tc_id,
                "tool_name": tc.get("name", ""),
                "arguments": tc.get("args", {}),
                "status": tool_msg.get("status", "success"),
                "result": content if isinstance(content, str) else None,
            }
        )
    return invocations


def _extract_turn_usage(ai_msg: dict[str, Any]) -> dict[str, Any]:
    """Extract per-turn token usage from an AI message."""

    usage_metadata = ai_msg.get("usage_metadata", {}) or {}
    response_metadata = ai_msg.get("response_metadata", {}) or {}
    input_token_details = usage_metadata.get("input_token_details", {}) or {}

    # model_latency_ms may be a list or int
    metrics = response_metadata.get("metrics", {}) or {}
    latency = metrics.get("latencyMs", 0)
    if isinstance(latency, list):
        model_latency_ms = sum(int(v) for v in latency)
    elif isinstance(latency, int | float):
        model_latency_ms = int(latency)
    else:
        model_latency_ms = 0

    return {
        "input_tokens": int(usage_metadata.get("input_tokens", 0)),
        "output_tokens": int(usage_metadata.get("output_tokens", 0)),
        "total_tokens": int(usage_metadata.get("total_tokens", 0)),
        "cache_read_tokens": int(input_token_details.get("cache_read", 0)),
        "cache_write_tokens": int(
            input_token_details.get("ephemeral_5m_input_tokens", 0)
        )
        + int(input_token_details.get("cache_creation", 0)),
        "model_latency_ms": model_latency_ms,
    }


def _format_message(msg: dict[str, Any]) -> dict[str, Any]:
    """Format a raw message dict into the TrajectoryMessage structure."""

    msg_type = msg.get("type", "human")
    role_map = {"human": "human", "ai": "ai", "tool": "tool"}
    role = role_map.get(msg_type, msg_type)

    content = msg.get("content", "")
    # For AI messages with structured content blocks, normalize them
    if isinstance(content, list):
        content = _normalize_content_blocks(content)

    result: dict[str, Any] = {
        "role": role,
        "content": content,
    }

    # Include tool_call_id for tool messages
    tool_call_id = msg.get("tool_call_id")
    if tool_call_id:
        result["tool_call_id"] = tool_call_id
    else:
        result["tool_call_id"] = None

    # Include name for tool messages
    name = msg.get("name")
    if name:
        result["name"] = name
    else:
        result["name"] = None

    return result


def _normalize_content_blocks(blocks: list[Any]) -> list[dict[str, Any]]:
    """Normalize content blocks, replacing inline base64 with references."""

    normalized = []
    for block in blocks:
        if not isinstance(block, dict):
            continue
        block_type = block.get("type", "")
        if block_type == "tool_use":
            normalized.append(
                {
                    "type": "tool_use",
                    "tool_name": block.get("name", ""),
                    "tool_call_id": block.get("id", ""),
                    "tool_input": block.get("input", {}),
                }
            )
        elif block_type == "text":
            normalized.append({"type": "text", "text": block.get("text", "")})
        elif block_type == "image":
            source = block.get("source", {})
            normalized.append(
                {
                    "type": "image_ref",
                    "image_ref": "[inline_image]",
                    "media_type": source.get("media_type", "image/unknown"),
                }
            )
        elif block_type == "file":
            # PDF/doc blocks carry inline base64; replace it with a
            # placeholder reference (parallel to image_ref) so the schema
            # never sees an unlisted "file" content block type.
            normalized.append(
                {
                    "type": "file_ref",
                    "file_ref": "[inline_file]",
                    "media_type": block.get(
                        "mime_type", "application/octet-stream"
                    ),
                }
            )
        else:
            # Unlisted provider block types must still satisfy the history schema.
            normalized.append({"type": "text", "text": f"[{block_type}]"})
    return normalized


def _summarize_content_blocks(blocks: list[Any]) -> str:
    """Summarize list content (e.g., images) into a text reference."""

    parts = []
    for block in blocks:
        if not isinstance(block, dict):
            continue
        block_type = block.get("type", "")
        if block_type == "image":
            source = block.get("source", {})
            media_type = source.get("media_type", "image/unknown")
            parts.append(f"[image:{media_type}]")
        elif block_type == "text":
            parts.append(block.get("text", ""))
        else:
            parts.append(f"[{block_type}]")
    return " ".join(parts) if parts else "[content]"


def _iso_diff_ms(start_iso: str, end_iso: str) -> int:
    """Compute millisecond difference between two ISO timestamps."""

    from datetime import datetime, timezone

    try:
        start = datetime.fromisoformat(start_iso.replace("Z", "+00:00"))
        end = datetime.fromisoformat(end_iso.replace("Z", "+00:00"))
        delta = end - start
        return max(0, int(delta.total_seconds() * 1000))
    except (ValueError, TypeError):
        return 0

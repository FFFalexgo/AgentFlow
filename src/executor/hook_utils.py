"""Shared hook identity naming, used by both validation and execution."""


def format_hook_id(phase: str, node_id: str | None) -> str:
    """Return the execution-unique identity of one hook slot."""

    return phase if node_id is None else f"{phase}.{node_id}"

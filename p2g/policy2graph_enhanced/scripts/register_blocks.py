"""Build a validated block registry from a policy and reviewed line ranges."""

import argparse
import hashlib
import json
import shutil
import sys
from pathlib import Path
from typing import Any


class RegistrationError(ValueError):
    """Raised when a block registry cannot be created safely."""


def _sha256(content: bytes) -> str:
    return f"sha256:{hashlib.sha256(content).hexdigest()}"


def _load_plan(path: Path) -> dict[str, Any]:
    try:
        plan = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
        raise RegistrationError(f"Cannot read registration plan: {error}") from error
    if not isinstance(plan, dict):
        raise RegistrationError("Registration plan must be a JSON object.")
    return plan


def _validate_plan(plan: dict[str, Any], line_count: int) -> list[dict[str, Any]]:
    for field in ("policy_id", "version", "source_uri"):
        if not isinstance(plan.get(field), str) or not plan[field].strip():
            raise RegistrationError(f"Registration plan requires a non-empty {field}.")

    status = plan.get("status", "ready")
    if status not in {"ready", "needs_review"}:
        raise RegistrationError("status must be 'ready' or 'needs_review'.")

    review_reasons = plan.get("review_reasons", [])
    if not isinstance(review_reasons, list) or not all(
        isinstance(reason, str) and reason.strip() for reason in review_reasons
    ):
        raise RegistrationError("review_reasons must be an array of non-empty strings.")
    if status == "needs_review" and not review_reasons:
        raise RegistrationError("needs_review status requires at least one review reason.")

    blocks = plan.get("blocks")
    if not isinstance(blocks, list) or not blocks:
        raise RegistrationError("Registration plan requires at least one block.")

    expected_start = 1
    for order, block in enumerate(blocks, start=1):
        if not isinstance(block, dict):
            raise RegistrationError(f"Block {order} must be an object.")

        start = block.get("start_line")
        end = block.get("end_line")
        if not isinstance(start, int) or isinstance(start, bool):
            raise RegistrationError(f"Block {order} requires an integer start_line.")
        if not isinstance(end, int) or isinstance(end, bool):
            raise RegistrationError(f"Block {order} requires an integer end_line.")
        if start != expected_start:
            raise RegistrationError(
                f"Block {order} starts at line {start}; expected line {expected_start}."
            )
        if end < start or end > line_count:
            raise RegistrationError(f"Block {order} has invalid line range {start}-{end}.")

        heading = block.get("heading")
        if not isinstance(heading, str) or not heading.strip():
            raise RegistrationError(f"Block {order} requires a non-empty heading.")
        section_path = block.get("section_path")
        if not isinstance(section_path, list) or not section_path or not all(
            isinstance(part, str) and part.strip() for part in section_path
        ):
            raise RegistrationError(f"Block {order} requires a non-empty section_path.")
        if block.get("classification") not in {None, "info"}:
            raise RegistrationError(f"Block {order} classification must be 'info' or omitted.")

        expected_start = end + 1

    if expected_start != line_count + 1:
        raise RegistrationError(
            f"Coverage ends at line {expected_start - 1}; policy has {line_count} lines."
        )
    return blocks


def build_registry(policy_path: Path, source_bytes: bytes, plan: dict[str, Any]) -> dict[str, Any]:
    try:
        source_text = source_bytes.decode("utf-8")
    except UnicodeDecodeError as error:
        raise RegistrationError(f"Policy is not valid UTF-8: {error}") from error
    if not source_text.strip():
        raise RegistrationError("Policy is empty.")

    lines = source_text.splitlines(keepends=True)
    blocks = _validate_plan(plan, len(lines))
    registered_blocks: list[dict[str, Any]] = []

    for order, block in enumerate(blocks, start=1):
        start = block["start_line"]
        end = block["end_line"]
        text = "".join(lines[start - 1 : end])
        registered: dict[str, Any] = {
            "block_id": f"PB-{order:04d}",
            "order": order,
            "section_covered": {
                "heading": block["heading"],
                "section_path": block["section_path"],
                "line_range": {"start": start, "end": end},
            },
            "source_anchor": f"line:{start}-{end}",
            "text": text,
            "content_hash": _sha256(text.encode("utf-8")),
        }
        if block.get("classification") == "info":
            registered["classification"] = "info"
        registered_blocks.append(registered)

    return {
        "policy": {
            "policy_id": plan["policy_id"],
            "version": plan["version"],
            "source_uri": plan["source_uri"],
            "content_hash": _sha256(source_bytes),
        },
        "status": plan.get("status", "ready"),
        "review_reasons": plan.get("review_reasons", []),
        "blocks": registered_blocks,
        "coverage": {
            "complete": True,
            "uncovered_content": [],
            "overlapping_content": [],
        },
    }


def _build_report(registry: dict[str, Any]) -> str:
    reasons = registry["review_reasons"]
    reason_lines = "\n".join(f"- {reason}" for reason in reasons) if reasons else "- None"
    return "\n".join(
        [
            "# Policy Block Registration Report",
            "",
            f"- Status: `{registry['status']}`",
            f"- Policy ID: `{registry['policy']['policy_id']}`",
            f"- Version: `{registry['policy']['version']}`",
            f"- Registered blocks: {len(registry['blocks'])}",
            "- Complete line coverage: yes",
            "- Uncovered lines: none",
            "- Overlapping lines: none",
            "- Exact text and content hashes: generated from source",
            "",
            "## Review Reasons",
            "",
            reason_lines,
            "",
        ]
    )


def register(policy_path: Path, plan_path: Path, output_root: Path) -> dict[str, Any]:
    try:
        source_bytes = policy_path.read_bytes()
    except OSError as error:
        raise RegistrationError(f"Cannot read policy: {error}") from error

    output_policy = output_root / "policy.md"
    if policy_path.resolve() == output_policy.resolve():
        raise RegistrationError("Output would overwrite the source policy.")

    registry = build_registry(policy_path, source_bytes, _load_plan(plan_path))
    output_root.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(policy_path, output_policy)
    (output_root / "block-registry.json").write_text(
        json.dumps(registry, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    (output_root / "registration-report.md").write_text(
        _build_report(registry), encoding="utf-8"
    )
    return registry


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="register_blocks", description="Create a source-grounded policy block registry"
    )
    parser.add_argument("--policy", required=True, type=Path)
    parser.add_argument("--plan", required=True, type=Path)
    parser.add_argument("--output-root", required=True, type=Path)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        register(args.policy, args.plan, args.output_root)
    except RegistrationError as error:
        print(f"registration failed: {error}", file=sys.stderr)
        return 1
    print(f"wrote block registry to {args.output_root}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
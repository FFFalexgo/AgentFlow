"""The extraction lifecycle: batched extraction, one repair per batch, one reconciliation, result files."""

from collections.abc import Callable, Iterable
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys
import time

from pydantic import BaseModel

from ..persistence import write_manifest, write_result
from ..prompts import instructions_for
from ...schemas.kg_extraction.manifest import Call, Discarded, Failure, RunManifest
from ...schemas.kg_extraction.protocol import (
    PROTOCOL_VERSION, Batch, Item, LineRange, NumberedLine, Patch, Problem, Repair, Reply, Request,
)
from ...schemas.kg_extraction.result import Result
from ...schemas.common.source import SourceIndex
from ..source import index_source
from ..validation.references import uncovered_issues, uncovered_lines
from .assembly import assemble
from .parsing import as_batch, parse_batch
from .reconciliation import apply_patch
from .repair import apply_repair


Sender = Callable[[Request], Reply]
PACKAGE = Path(__file__).parents[2]
# Directories whose Python files make up the extractor implementation, for code_version().
IMPLEMENTATION = [
    PACKAGE / "kg_extraction", PACKAGE / "schemas" / "common", PACKAGE / "schemas" / "kg_extraction",
    PACKAGE / "schemas" / "graph",
]


class Extractor:
    """Sends one extract call per batch, at most one repair per batch and one reconcile call."""

    def __init__(self, index: SourceIndex, send: Sender, batch_size: int = 40):
        if isinstance(batch_size, bool) or not isinstance(batch_size, int) or batch_size < 1:
            raise ValueError("batch_size must be a positive integer")
        self.index = index
        self.send = send
        self.batch_size = batch_size
        self.items: dict[str, Item] = {}
        self.discarded: list[Discarded] = []
        self.stage = "start"

    def run(self) -> Result:
        total = len(self.index.lines)
        for first in range(1, total + 1, self.batch_size):
            self._extract(first, min(first + self.batch_size - 1, total))
        self._reconcile()
        self.stage = "result"
        return assemble(self.items, self.index)

    def _ask(
        self, phase: str, contract: type[BaseModel], known: Iterable[Item],
        focus: LineRange | None = None, failed: list[Problem] | None = None,
        uncovered: list[int] | None = None,
    ) -> str:
        request = Request(
            phase=phase, instructions=instructions_for(phase),
            source_lines=[NumberedLine(line=line.number, text=line.text) for line in self.index.lines],
            outline=self.index.outline, units=self.index.units, focus=focus,
            known_items=as_batch(known), failed_items=failed or [],
            uncovered_lines=uncovered or [], response_schema=contract.model_json_schema(),
        )

        def send() -> str:
            reply = self.send(request)
            if reply.error:
                raise RuntimeError(reply.error)
            return reply.text

        def has_fields(text: str) -> bool:
            try:
                raw = json.loads(text)
            except json.JSONDecodeError:
                return False
            required = {name for name, spec in contract.model_fields.items() if spec.is_required()}
            return isinstance(raw, dict) and required <= set(raw) <= set(contract.model_fields)

        # A reply without the contract's top-level fields (e.g. a near-empty placeholder
        # object) holds nothing to parse or repair, so the same request is sent once more.
        text = send()
        return text if has_fields(text) else send()

    def _extract(self, first: int, last: int) -> None:
        focus = LineRange(start_line=first, end_line=last)
        self.stage = f"extract:{first}-{last}"
        accepted, problems = parse_batch(
            self._ask("extract", Batch, self.items.values(), focus), self.items, self.index, first, last, self.discarded,
        )
        uncovered = uncovered_lines([*self.items.values(), *accepted.values()], self.index, first, last)
        if problems or uncovered:
            self.stage = f"repair:{first}-{last}"
            apply_repair(
                self._ask("repair", Repair, [*self.items.values(), *accepted.values()], focus, problems, uncovered),
                problems, accepted, self.items, self.index, first, last, self.discarded,
            )
            accepted.update(uncovered_issues(
                uncovered_lines([*self.items.values(), *accepted.values()], self.index, first, last),
            ))
        self.items.update(accepted)

    def _reconcile(self) -> None:
        self.stage = "reconcile"
        patch = Patch.model_validate_json(self._ask("reconcile", Patch, self.items.values()))
        self.items = apply_patch(self.items, patch, self.index, self.discarded)


def counts_of(result: Result) -> dict[str, int]:
    """Artifact counts recorded in the run manifest."""
    return {
        **{name: len(getattr(result, name)) for name in ("rules", "conditions", "information", "issues", "relations")},
        "entities": len(result.entities), "scopes": len(result.scopes), "bundles": len(result.bundles),
        "events": sum(r.event is not None for r in result.rules),
        "claims": sum(len(i.claims) for i in result.information),
        "calculations": sum(len(i.calculations) for i in result.information),
    }


def code_version() -> str:
    """Hash of the extractor implementation (kg_extraction/ and the schema contracts it uses)."""
    digest = hashlib.sha256()
    paths = sorted(p for root in IMPLEMENTATION for p in root.rglob("*.py") if "__pycache__" not in p.parts)
    for path in paths:
        digest.update(path.relative_to(PACKAGE).as_posix().encode())
        digest.update(path.read_bytes())
    return "sha256:" + digest.hexdigest()


def _total(values: list[int | None] | list[float | None]) -> float | int | None:
    return None if any(v is None for v in values) else sum(v for v in values if v is not None)


def run(
    source: Path, output: Path, send: Sender, *,
    model: str, settings: dict[str, str | int | float | bool | None], batch_size: int = 40,
) -> Result:
    """Extract rules from one Markdown policy into a new output directory.

    Writes atomic-rules.json, conditions.json, information.json, issues.json, relations.json,
    entities.json and bundles.json on success, and run-manifest.json always. A failed run writes only
    the manifest.
    """
    output.mkdir(parents=True, exist_ok=False)
    started = time.monotonic()
    manifest = RunManifest(
        status="running", code_version=code_version(),
        started_at=datetime.now(timezone.utc).isoformat(timespec="seconds"), elapsed_seconds=0,
        source=None, model=model,
        settings={**settings, "batch_size": batch_size, "protocol_version": PROTOCOL_VERSION},
        counts={}, input_tokens=None, output_tokens=None, cost_usd=None,
        calls=[], discarded=[], failures=[],
    )
    extractor: Extractor | None = None

    def save() -> None:
        manifest.elapsed_seconds = round(time.monotonic() - started, 3)
        manifest.input_tokens = _total([c.input_tokens for c in manifest.calls])
        manifest.output_tokens = _total([c.output_tokens for c in manifest.calls])
        manifest.cost_usd = _total([c.cost_usd for c in manifest.calls])
        if extractor is not None:
            manifest.discarded = list(extractor.discarded)
        write_manifest(output, manifest)

    def recorded_send(request: Request) -> Reply:
        began = time.monotonic()
        reply = send(request)
        focus = request.focus
        manifest.calls.append(Call(
            phase=request.phase, lines=f"{focus.start_line}-{focus.end_line}" if focus else None,
            seconds=round(time.monotonic() - began, 3), input_tokens=reply.input_tokens,
            output_tokens=reply.output_tokens, cost_usd=reply.cost_usd,
        ))
        save()
        return reply

    completed = False
    save()
    try:
        index = index_source(source)
        manifest.source = index.manifest
        extractor = Extractor(index, recorded_send, batch_size)
        result = extractor.run()
        write_result(output, result)
        manifest.counts = counts_of(result)
        manifest.status = "completed"
        completed = True
        return result
    finally:
        if not completed:
            error = sys.exception()
            manifest.status = "failed"
            manifest.failures.append(Failure(
                stage=extractor.stage if extractor else "source",
                error_type=type(error).__name__, message=str(error),
            ))
        save()

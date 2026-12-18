"""Validate the exported batch independently of Policy2Graph and expose scoped retrieval."""

import hashlib
import json
from importlib import import_module
from pathlib import Path
from typing import Annotated, Literal, TypedDict

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter


type Identifier = Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]{0,95}$")]
type Model = Literal["gpt-6.2-sol", "gpt-6.1-terra", "gpt-6-luna"]
type Digest = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
type Revision = Annotated[str, Field(pattern=r"^[a-f0-9]{40}$")]


class Record(BaseModel):
    """Require strict typed fields across the file and callable boundaries."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True, allow_inf_nan=False)


class Roles(Record):
    """Requested public actor and native simulator and judge model IDs."""

    actor: Model
    simulator: Model
    judge: Model


class Episode(Record):
    """Public task handle, independent of its private scenario."""

    execution_id: Identifier
    task_id: Identifier
    trial: int = Field(ge=1)
    scope_id: Identifier


class Retrieval(Record):
    """An explicit retrieval method and per-query budgets."""

    implementation: str = Field(pattern=r"^(replay|full_document|[a-zA-Z_]\w*(\.[a-zA-Z_]\w*)*:[a-zA-Z_]\w*)$")
    max_units: int = Field(gt=0)
    max_tokens: int = Field(gt=0)


class Manifest(Record):
    """The complete ordered external schedule and method identity."""

    schema_version: Literal[1]
    run_id: Identifier
    dataset: Literal["tau", "crm"]
    snapshot_id: Revision
    agentflow_revision: Revision
    method_id: Identifier
    build_id: Identifier
    controller_ref: str
    artifacts: dict[str, Digest]
    retrieval: Retrieval
    scopes: dict[Identifier, list[str]]
    roles: Roles
    role_config_id: Identifier
    max_turns: int = Field(gt=0)
    timeout: int = Field(gt=0)
    infra_retries: int = Field(default=0, ge=0)
    episodes: list[Episode] = Field(min_length=1)


class Usage(TypedDict):
    """Role-specific measurements. Unknown values stay null."""

    schema_version: Literal[1]
    execution_id: Identifier
    role: Literal["actor", "simulator", "judge", "retrieval"]
    provider: str
    requested_model: str
    resolved_model: str | None
    prompt_version: str
    latency_seconds: float | None
    input_tokens: int | None
    output_tokens: int | None
    cost: float | None
    cache_hit: bool | None
    retries: int


class Result(Record):
    """One native attempt. A null score is never converted to zero."""

    schema_version: Literal[1] = 1
    manifest_hash: Digest
    build_id: Identifier
    execution_id: Identifier
    task_id: Identifier
    trial: int = Field(ge=1)
    attempt: int = Field(ge=1)
    role_config_id: Identifier
    roles: Roles
    termination: str
    native_score: float | None = Field(ge=0, le=1)
    checks: dict[str, Literal["pass", "fail", "unasserted", "unavailable"]]
    error_kind: Literal["infra_error", "judge_error", "controller_failed", "invalid_output"] | None
    trace_ref: str
    usage: list[Usage]
    scorer_version: Revision


class Source(Record):
    """One complete public document with a native locator."""

    schema_version: Literal[1]
    corpus_id: Literal["tau", "crm"]
    doc_id: str
    unit_id: str
    text: str
    locator: str
    source_revision: Revision


class RetrievalRequest(Record):
    """Only public turn data is supplied to the configured retriever."""

    schema_version: Literal[1] = 1
    build_id: str
    scope_id: str
    query: str = Field(min_length=1, max_length=32768)
    turn: int = Field(ge=0)
    max_units: int
    max_tokens: int


class EvidenceHit(Record):
    """One original passage or a frozen structured representation."""

    schema_version: Literal[1] = 1
    doc_id: str
    unit_ids: tuple[str, ...] = Field(min_length=1)
    text: str
    record_refs: tuple[str, ...] = ()


class Batch:
    """Verify all references before importing a trusted local retrieval function."""

    def __init__(self, path: Path, retriever: str | None) -> None:
        self.root = path.resolve().parent
        data = path.read_bytes()
        self.digest = hashlib.sha256(data).hexdigest()
        self.manifest = m = Manifest.model_validate_json(data)
        ids = [e.execution_id.casefold() for e in m.episodes]
        if len(set(ids)) != len(ids) or len({(e.task_id, e.trial) for e in m.episodes}) != len(ids):
            raise ValueError("Duplicate execution or task/trial")
        if not {e.scope_id for e in m.episodes} <= m.scopes.keys():
            raise ValueError("Undefined execution scope")
        for name, expected in m.artifacts.items():
            file = (self.root / name).resolve()
            if not file.is_relative_to(self.root) or file.relative_to(self.root).as_posix() != name:
                raise ValueError("Artifact must have a normalized relative path")
            if hashlib.sha256(file.read_bytes()).hexdigest() != expected:
                raise ValueError(f"Artifact changed: {name}")
        self.controllers = self.root / m.controller_ref
        for scope in m.scopes:
            package = self.controllers / scope / "package"
            if not package.resolve().is_relative_to(self.root) or not package.is_dir():
                raise ValueError("Expected a controller package inside the batch")
            for file in package.rglob("*"):
                if file.is_dir():
                    raise ValueError("Executable controller extensions are not allowed")
                if file.name not in {"graph.json", "memory.json", "policy.md", "overlay.json"}:
                    raise ValueError("Unknown controller file")
                self.artifact(file.relative_to(self.root).as_posix())
        self.sources = {}
        for line in self.artifact("sources.jsonl").read_bytes().splitlines():
            source = Source.model_validate_json(line)
            if (
                source.source_revision != m.snapshot_id or source.corpus_id != m.dataset
                or source.unit_id != source.doc_id or source.doc_id in self.sources
            ):
                raise ValueError("Duplicate or foreign public source")
            self.sources[source.doc_id] = source
        for ids in m.scopes.values():
            if not ids or len(set(ids)) != len(ids) or not set(ids) <= self.sources.keys():
                raise ValueError("Invalid public scope")
        self.records = {}
        if "records.json" in m.artifacts:
            self.records = TypeAdapter(dict[str, EvidenceHit]).validate_json(self.artifact("records.json").read_bytes())
        implementation = m.retrieval.implementation
        if implementation == "replay":
            self.replay = TypeAdapter(dict[str, list[str]]).validate_json(self.artifact("replay.json").read_bytes())
        elif implementation != "full_document":
            if implementation != retriever:
                raise ValueError("Supply the trusted local retriever matching the manifest")
            module, function = implementation.split(":")
            self.retrieve = getattr(import_module(module), function)
            if not callable(self.retrieve):
                raise ValueError("Retrieval implementation is not callable")

    def artifact(self, name: str) -> Path:
        """Reject every unfrozen file including implicit controller dependencies."""
        if name not in self.manifest.artifacts:
            raise ValueError(f"Unpinned artifact: {name}")
        return self.root / name

    def select(self, attempt: int, history: list[Path], reason: str | None) -> list[Episode]:
        """Require a contiguous chain of unresolved technical errors before a reset."""
        m = self.manifest
        if attempt < 1 or attempt > 1 + m.infra_retries:
            raise ValueError("Attempt exceeds the manifest retry cap")
        if len(history) != attempt - 1 or bool(reason and reason.strip()) != (attempt > 1):
            raise ValueError("A reset requires each prior retry_results ledger and a replacement_reason")
        eligible = {item.execution_id: item for item in m.episodes}
        for number, path in enumerate(history, 1):
            retry = {}
            seen = set()
            with path.open(encoding="utf-8") as file:
                for line in file:
                    row = Result.model_validate_json(line)
                    key = row.execution_id
                    episode = eligible.get(key)
                    if (
                        not episode or key in seen or row.attempt != number
                        or (row.task_id, row.trial) != (episode.task_id, episode.trial)
                        or row.manifest_hash != self.digest or row.build_id != m.build_id
                        or row.role_config_id != m.role_config_id or row.roles != m.roles
                        or row.scorer_version != m.snapshot_id
                        or any(u["execution_id"] != key for u in row.usage)
                    ):
                        raise ValueError("Invalid, duplicate or previously completed retry identity")
                    seen.add(key)
                    if row.error_kind in {"infra_error", "judge_error"} and row.native_score is None:
                        retry[key] = episode
            eligible = retry
        if not eligible:
            raise ValueError("No unresolved infrastructure or judge errors to retry")
        return [item for item in m.episodes if item.execution_id in eligible]

    def search(self, scope: str, query: str, turn: int) -> tuple[list[str], list[dict]]:
        """Validate the entire ranking, then render a prefix under both budgets."""
        config = self.manifest.retrieval
        allowed = self.manifest.scopes[scope]
        request = RetrievalRequest(
            build_id=self.manifest.build_id, scope_id=scope, query=query, turn=turn,
            max_units=config.max_units, max_tokens=config.max_tokens,
        )
        if config.implementation in {"full_document", "replay"}:
            ids = allowed if config.implementation == "full_document" else self.replay[query]
            hits = [
                EvidenceHit(doc_id=key, unit_ids=(key,), text=self.sources[key].text)
                for key in ids
            ]
        else:
            hits = TypeAdapter(list[EvidenceHit]).validate_python(self.retrieve(request), strict=True)
        size = 0
        candidates = []
        documents = []
        for hit in hits:
            key = hit.doc_id
            if key not in allowed or key in candidates or hit.unit_ids != (key,):
                raise ValueError("Invalid or out-of-scope evidence")
            source = self.sources[key]
            if hit.record_refs:
                if any(self.records.get(ref) != hit for ref in hit.record_refs):
                    raise ValueError("Unknown or altered structured evidence")
            elif hit.text != source.text:
                raise ValueError("Evidence differs from source")
            candidates.append(key)
            doc = {"doc_id": key, "title": source.locator, "text": hit.text, "record_refs": hit.record_refs}
            size += len(json.dumps(doc, ensure_ascii=False).encode())
            if len(candidates) <= config.max_units and size <= config.max_tokens:
                documents.append(doc)
        return candidates, documents

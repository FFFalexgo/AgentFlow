"""Structured, locked, format-agnostic execution memory (schema/MEMORY.md).

This replaces the previous convention of letting an agent free-edit
`memory.md` through Deep Agents' generic file mount: values are read and
written through a fixed Pydantic schema (`MemoryDocument`), persisted through
`MemoryStore` under a per-file lock. Agents receive memory as an injected
prompt block (`ExecutorMemoryMiddleware`) and request changes through the
memory field of the structured result they already return (`MemoryUpdate`),
which costs no extra model round trip.
"""

import json
import re
import threading
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Annotated, Any, Literal

from langchain.agents.middleware.types import AgentMiddleware, ModelRequest, ModelResponse
from langchain_core.messages import SystemMessage
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from executor.utils import atomic_write_text
from executor.tool.tool import ToolRecoverableException


MemoryFormat = Literal["json", "md"]


# Bounds total variable count so working memory cannot grow unbounded.
MAX_VARIABLES = 500


VariableName = Annotated[
    str,
    StringConstraints(pattern=r"^[a-z][a-z0-9_]*$", min_length=1, max_length=128),
]
DefinitionText = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)
]
ScopeText = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)
]

ScopeKind = Literal["Execution", "Document", "Subject"]

NotesText = Annotated[str, StringConstraints(max_length=20_000)]


class MemoryFormatError(ValueError):
    """Raised when an unsupported memory serialization format is requested."""


class MemoryError(ToolRecoverableException):
    """Raised when a change would violate the fixed working-memory format.

    Subclasses `ToolRecoverableException`, and so `ValueError`, which the
    runtime records as `invalid_output` so the node attempt is retried rather
    than crashing the execution.
    """


class MemoryVariable(BaseModel):
    """One named value with a fixed meaning and indexing scope."""

    model_config = ConfigDict(extra="forbid")

    definition: DefinitionText = Field(
        description="Meaning and unit of this variable. Fixed at creation."
    )
    scope: ScopeText | None = Field(
        default=None,
        description=(
            "Document or subject this value is keyed by, e.g. 'paystub.pdf'. "
            "Fixed at creation."
        ),
    )
    scope_kind: ScopeKind = Field(
        description=(
            "'Execution' for one scalar value, or 'Document'/'Subject' when "
            "the value is keyed by scope."
        ),
    )
    value: Any = Field(
        default=None,
        description=(
            "Current value: a scalar if scope_kind is 'Execution', else an "
            "object keyed by identifier."
        ),
    )


class MemoryMetadata(BaseModel):
    """Executor-owned identity of one execution's memory document."""

    model_config = ConfigDict(extra="forbid")

    format_version: str = Field(
        default="1.0.0", description="Version of this memory document convention."
    )
    execution_id: str = Field(description="Execution directory and runtime identity.")
    graph_id: str = Field(description="Policy graph being executed.")


class MemoryDocument(BaseModel):
    """Fixed-shape execution memory: metadata, variables, and free notes."""

    model_config = ConfigDict(extra="forbid")

    metadata: MemoryMetadata = Field(
        description="Executor-owned identity of this execution's memory document."
    )
    predefined_variables: dict[VariableName, MemoryVariable] = Field(
        default_factory=dict,
        description=(
            "Variables derived from the policy and approved before execution; "
            "only their values may change during execution."
        ),
    )
    working_variables: dict[VariableName, MemoryVariable] = Field(
        default_factory=dict,
        description=(
            "Structured variables node agents create when reusable "
            "information does not match any predefined variable."
        ),
    )
    notes: NotesText = Field(
        default="",
        description="Free-form working-memory prose that is not a structured variable.",
    )

    @model_validator(mode="after")
    def _check_variable_budget(self) -> "MemoryDocument":
        total = len(self.predefined_variables) + len(self.working_variables)
        if total > MAX_VARIABLES:
            raise ValueError(
                f"memory documents allow at most {MAX_VARIABLES} variables, "
                f"found {total}"
            )
        overlap = set(self.predefined_variables) & set(self.working_variables)
        if overlap:
            raise ValueError(
                "working variables collide with predefined variables: "
                f"{sorted(overlap)}"
            )
        return self

    def _replace(self, **changes: Any) -> "MemoryDocument":
        """Return a validated copy with the given top-level fields replaced."""

        data = self.model_dump(mode="python")
        data.update(changes)
        return type(self).model_validate(data)

    def set_predefined_value(self, name: str, value: Any) -> "MemoryDocument":
        """Return a copy with one existing predefined variable's value replaced."""

        if name not in self.predefined_variables:
            raise MemoryError(f"Unknown predefined memory variable: {name!r}")
        updated = dict(self.predefined_variables)
        updated[name] = updated[name].model_copy(update={"value": value})
        return self._replace(predefined_variables=updated)

    def set_working_variable(
        self,
        name: str,
        *,
        definition: str,
        scope: str | None = None,
        scope_kind: ScopeKind,
        value: Any,
    ) -> "MemoryDocument":
        """Return a copy with one working variable created or updated by value."""

        if name in self.predefined_variables:
            raise MemoryError(
                f"{name!r} is a predefined memory variable; set its value "
                "with set_predefined_value instead."
            )
        existing = self.working_variables.get(name)
        if existing is not None and (
            existing.definition != definition
            or existing.scope != scope
            or existing.scope_kind != scope_kind
        ):
            raise MemoryError(
                f"Working memory variable {name!r} already exists with a "
                "different definition or scope; reuse its existing "
                "definition and scope, or choose a different name."
            )
        updated = dict(self.working_variables)
        updated[name] = MemoryVariable(
            definition=definition, scope=scope, scope_kind=scope_kind, value=value
        )
        return self._replace(working_variables=updated)

    def append_notes(self, text: str) -> "MemoryDocument":
        """Return a copy with `text` added to the free-form notes.

        Appends rather than replaces so one writer cannot discard prose another
        recorded earlier in the run. Goes through `_replace`, so exceeding the
        notes budget is a validation error rather than a silent overflow.
        """

        addition = text.strip()
        if not addition:
            return self
        existing = self.notes.strip()
        return self._replace(
            notes=f"{existing}\n\n{addition}" if existing else addition
        )

    # -- Serialization ------------------------------------------------------

    def serialize(self, format: MemoryFormat) -> str:
        """Render this document in the requested storage format."""

        if format == "json":
            return self.to_json()
        if format == "md":
            return self.to_markdown()
        raise MemoryFormatError(f"Unsupported memory format: {format!r}")

    def to_json(self) -> str:
        """Return the canonical JSON representation."""

        return self.model_dump_json(indent=2) + "\n"

    def to_markdown(self) -> str:
        """Return the Markdown representation described in schema/MEMORY.md."""

        parts = [
            "# Runtime Memory",
            (
                "## Metadata\n\n"
                f"- Memory format: {self.metadata.format_version}\n"
                f"- Execution ID: {self.metadata.execution_id}\n"
                f"- Graph ID: {self.metadata.graph_id}"
            ),
            "## Predefined variables",
        ]
        parts.extend(
            _render_variable_block(name, variable)
            for name, variable in self.predefined_variables.items()
        )
        parts.append("## Agent working memory")
        # Notes come before structured blocks so the last block's body can
        # always be bounded by the next header or the end of the document.
        if self.notes.strip():
            parts.append(self.notes.strip())
        parts.extend(
            _render_variable_block(name, variable)
            for name, variable in self.working_variables.items()
        )
        return "\n\n".join(parts) + "\n"

    @classmethod
    def parse(cls, text: str, format: MemoryFormat) -> "MemoryDocument":
        """Parse a document previously produced by `serialize`."""

        if format == "json":
            return cls.from_json(text)
        if format == "md":
            return cls.from_markdown(text)
        raise MemoryFormatError(f"Unsupported memory format: {format!r}")

    @classmethod
    def from_json(cls, text: str) -> "MemoryDocument":
        """Parse the canonical JSON representation."""

        return cls.model_validate_json(text)

    @classmethod
    def from_markdown(cls, text: str) -> "MemoryDocument":
        """Parse the Markdown representation described in schema/MEMORY.md."""

        metadata_match = re.search(
            r"## Metadata\n\n(.*?)(?=\n\n## |\Z)", text, re.DOTALL
        )
        if metadata_match is None:
            raise MemoryFormatError("Memory document is missing a Metadata section.")
        fields = dict(
            re.findall(r"^- ([^:]+):\s*(.*)$", metadata_match[1], re.MULTILINE)
        )
        try:
            metadata = MemoryMetadata(
                format_version=fields["Memory format"],
                execution_id=fields["Execution ID"].strip("`"),
                graph_id=fields["Graph ID"].strip("`"),
            )
        except KeyError as error:
            raise MemoryFormatError(f"Metadata is missing a field: {error}") from error

        # The lookahead tolerates zero, one, or two leading newlines before
        # the next header: an empty Predefined variables section is joined
        # to "## Agent working memory" by exactly one "\n\n" separator,
        # while a populated one is followed by an extra blank line. Without
        # the `\n*`, an empty section swallows the rest of the document
        # (including Agent working memory) instead of matching zero content.
        predefined_match = re.search(
            r"## Predefined variables\n\n(.*?)(?=\n*## Agent working memory|\Z)",
            text,
            re.DOTALL,
        )
        predefined_variables = _parse_variable_blocks(
            predefined_match[1] if predefined_match else ""
        )

        working_match = re.search(r"## Agent working memory\n?\n?(.*)\Z", text, re.DOTALL)
        working_text = working_match[1] if working_match else ""
        working_variables, notes = _parse_working_section(working_text)

        return cls(
            metadata=metadata,
            predefined_variables=predefined_variables,
            working_variables=working_variables,
            notes=notes,
        )


_VARIABLE_BLOCK_RE = re.compile(
    r"### `(?P<name>[a-z][a-z0-9_]*)`\n\n"
    r"Definition: (?P<definition>[^\n]+)\n\n"
    r"(?:Scope: (?P<scope>[^\n]+)\n\n)?"
    r"(?:Scope kind: (?P<scope_kind>[^\n]+)\n\n)?"
    r"(?P<label>Value|Values):"
    # The body must not start at the next variable header. Without this
    # guard an empty `Value:` cannot end here, because the terminating
    # lookahead needs "\n\n#" while the position sits on "###", so the body
    # grew instead and swallowed the following variable whole -- silently
    # dropping every empty-valued variable after the first on a
    # serialize/parse round trip.
    r"(?:\n\n(?!### `)(?P<body>.*?))?"
    # Trailing newlines must be allowed before the end of the document: the
    # last block is rendered as "Value:\n", so a bare \Z could not match an
    # empty final value and the block was dropped entirely.
    r"(?=\n\n#|\n*\Z)",
    re.DOTALL,
)
_VALUES_BULLET_RE = re.compile(r"^- `([^`]+)`:\s*(.*)$", re.MULTILINE)


def _render_scalar(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(value)
    return json.dumps(value, ensure_ascii=False)


def _render_variable_block(name: str, variable: MemoryVariable) -> str:
    header = f"### `{name}`\n\nDefinition: {variable.definition}"
    if variable.scope is not None:
        header += f"\n\nScope: {variable.scope}"
    if variable.scope_kind is not None:
        header += f"\n\nScope kind: {variable.scope_kind}"
    if isinstance(variable.value, dict):
        label = "Values"
        rendered = "\n".join(
            f"- `{key}`: {_render_scalar(entry)}"
            for key, entry in sorted(variable.value.items())
        )
    else:
        label = "Value"
        rendered = _render_scalar(variable.value)
    if rendered:
        return f"{header}\n\n{label}:\n\n{rendered}"
    return f"{header}\n\n{label}:"


def _parse_scalar(text: str) -> Any:
    text = text.strip()
    if not text:
        return None
    if text == "true":
        return True
    if text == "false":
        return False
    if text == "null":
        return None
    try:
        return int(text)
    except ValueError:
        pass
    try:
        return float(text)
    except ValueError:
        pass
    return text


def _variable_from_match(match: re.Match[str]) -> MemoryVariable:
    body = (match["body"] or "").strip()
    if match["label"] == "Values":
        value: Any = {
            key: _parse_scalar(entry) for key, entry in _VALUES_BULLET_RE.findall(body)
        }
    else:
        value = _parse_scalar(body) if body else None
    scope = match["scope"]
    scope_kind = match["scope_kind"]
    return MemoryVariable(
        definition=match["definition"].strip(),
        scope=scope.strip() if scope else None,
        scope_kind=scope_kind.strip() if scope_kind else None,
        value=value,
    )


def _parse_variable_blocks(text: str) -> dict[str, MemoryVariable]:
    return {
        match["name"]: _variable_from_match(match)
        for match in _VARIABLE_BLOCK_RE.finditer(text)
    }


_WORKING_HEADER_RE = re.compile(r"### `[a-z][a-z0-9_]*`\n\n")


def _parse_working_section(text: str) -> tuple[dict[str, MemoryVariable], str]:
    """Split free-form notes (leading) from trailing structured blocks.

    Notes always precede structured blocks in a rendered document, so the
    last block's body is unambiguously bounded by the next header or the
    end of the string.
    """

    header_match = _WORKING_HEADER_RE.search(text)
    if header_match is None:
        return {}, text.strip()
    notes = text[: header_match.start()].strip()
    variables = _parse_variable_blocks(text[header_match.start() :])
    return variables, notes


# -- Locked, format-agnostic file access -------------------------------------

_registry_lock = threading.Lock()
_path_locks: dict[str, threading.RLock] = {}


def _lock_for(path: Path) -> threading.RLock:
    """Return one process-wide re-entrant lock shared by every store for a path.

    Serializes concurrent reads/writes from multiple node or hook agents
    against the same execution's memory file within one process.
    """

    key = str(path.resolve())
    with _registry_lock:
        lock = _path_locks.get(key)
        if lock is None:
            lock = threading.RLock()
            _path_locks[key] = lock
        return lock


class MemoryStore:
    """Locked, format-agnostic read/update/write access to one memory file."""

    def __init__(self, path: Path, *, format: MemoryFormat = "json") -> None:
        if format not in ("json", "md"):
            raise MemoryFormatError(f"Unsupported memory format: {format!r}")
        self.path = path
        self.format = format
        self._lock = _lock_for(path)

    def initialize(self, document: MemoryDocument) -> None:
        """Create or replace the memory file from a starting document."""

        with self._lock:
            atomic_write_text(self.path, document.serialize(self.format))

    def read(self) -> MemoryDocument:
        """Return the current memory document."""

        with self._lock:
            text = self.path.read_text(encoding="utf-8")
            return MemoryDocument.parse(text, self.format)

    def write(self, document: MemoryDocument) -> None:
        """Replace the memory file with a complete document."""

        with self._lock:
            atomic_write_text(self.path, document.serialize(self.format))

    def update(
        self, mutate: Callable[[MemoryDocument], "MemoryDocument"]
    ) -> MemoryDocument:
        """Atomically read, transform, validate, and persist the document."""

        with self._lock:
            updated = mutate(self.read())
            if not isinstance(updated, MemoryDocument):
                raise MemoryError("mutate must return a MemoryDocument")
            self.write(updated)
            return updated


# -- Agent-facing tools -------------------------------------------------------


class MemoryUpdate(BaseModel):
    """Memory changes to apply to a Memory Document."""

    # Carried on the result the agent already produces so a memory write
    # costs no extra model round trip (a dedicated tool call would).
    model_config = ConfigDict(extra="forbid")

    predefined_values: dict[VariableName, Any] = Field(
        default_factory=dict,
        description=(
            "New values for existing predefined variables, keyed by name. "
            "Only the value changes here."
        ),
    )
    working_variables: dict[VariableName, MemoryVariable] = Field(
        default_factory=dict,
        description=(
            "New or updated variables, keyed by lower_snake_case name (not "
            "a PascalCase field name). To update one, reuse its exact "
            "definition, scope, and scope_kind — a mismatch is rejected."
        ),
    )
    append_notes: NotesText | None = Field(
        default=None,
        description=(
            "Free-form prose appended to existing notes, never replacing "
            "them. Prefer a working variable if a later step needs to read "
            "the value back."
        ),
    )

    def is_empty(self) -> bool:
        """Return whether this update would change nothing."""

        return not (
            self.predefined_values
            or self.working_variables
            or (self.append_notes or "").strip()
        )

    def apply_to(self, document: MemoryDocument) -> MemoryDocument:
        """Return `document` with every requested change applied."""

        updated = document
        for name, value in self.predefined_values.items():
            updated = updated.set_predefined_value(name, value)
        for name, variable in self.working_variables.items():
            updated = updated.set_working_variable(
                name,
                definition=variable.definition,
                scope=variable.scope,
                scope_kind=variable.scope_kind,
                value=variable.value,
            )
        addition = (self.append_notes or "").strip()
        if addition:
            updated = updated.append_notes(addition)
        return updated


_MEMORY_PROMPT_TEMPLATE = (
    "<agent_memory>\n{agent_memory}\n</agent_memory>\n\n"
    "The above <agent_memory> is shared memory for this task, loaded once "
    "and already current - there is no tool to re-read it. To change it, "
    "fill in the memory field of the structured result you already return; "
    "those changes are saved automatically. Each variable's definition and "
    "scope are fixed, so only its value can change."
)


class ExecutorMemoryMiddleware(AgentMiddleware):
    """Injects one execution's memory into the system prompt.

    Registers no tools, matching Deep Agents' own `MemoryMiddleware`: memory is
    read once and injected, and agents request changes through the memory field
    of the structured result they already return (`MemoryUpdate` for nodes,
    `HookResult.memory` for hooks), which the executor applies. A dedicated
    read/write tool pair was measured to cost a full model round trip per use
    and dominated token consumption, so there is deliberately no tool path.

    The injected block is snapshotted once, on the first model call, and then
    reused verbatim for the rest of this instance's lifetime. That keeps the
    system prompt byte-stable across the run's model calls, which prompt
    caching requires: Bedrock Converse appends its single `cachePoint` at the
    end of the whole system block, so mutable text anywhere in the system prompt
    invalidates the entire cached system prefix whenever memory changes.
    Anthropic-style `cache_control` breakpoints, which `MemoryMiddleware` uses
    to isolate a mutable memory tail, are a no-op on Bedrock, so stability is
    the only mechanism available here.

    Freshness comes from lifetime, not from re-reading: the executor builds a
    new agent (and a new middleware instance) per node attempt, so each attempt
    injects memory as of its own start.

    Usage: `create_deep_agent(..., middleware=[ExecutorMemoryMiddleware(store)])`
    instead of `memory=["/memory.md"]`.
    """

    def __init__(self, store: MemoryStore) -> None:
        self.store = store
        self._snapshot: str | None = None

    def _inject(self, request: ModelRequest) -> ModelRequest:
        """Return `request` with this instance's memory snapshot appended."""

        if self._snapshot is None:
            self._snapshot = self.store.read().serialize(self.store.format)
        block = _MEMORY_PROMPT_TEMPLATE.format(agent_memory=self._snapshot)
        system_message = request.system_message
        content = list(system_message.content_blocks) if system_message else []
        if content:
            block = f"\n\n{block}"
        content.append({"type": "text", "text": block})
        return request.override(system_message=SystemMessage(content_blocks=content))

    def wrap_model_call(
        self,
        request: ModelRequest,
        handler: Callable[[ModelRequest], ModelResponse],
    ) -> ModelResponse:
        """Inject memory, then run the model call."""

        return handler(self._inject(request))

    async def awrap_model_call(
        self,
        request: ModelRequest,
        handler: Callable[[ModelRequest], Awaitable[ModelResponse]],
    ) -> ModelResponse:
        """Inject memory, then run the async model call."""

        return await handler(self._inject(request))

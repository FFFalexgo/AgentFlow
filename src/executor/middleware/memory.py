"""Structured, locked, format-agnostic execution memory (schema/MEMORY.md).

`MemoryStore` persists one document as either JSON or Markdown under a
per-file lock, both read back by `MemoryDocument.parse`; a workspace picks the
format once (default JSON) and an optional second file renders the other
format beside it for human review only. Agents receive memory as an injected
prompt block (`ExecutorMemoryMiddleware`) and request changes through the
memory field of the structured result they already return
(`MemoryDocumentUpdate`), which costs no extra model round trip.
"""

import json
import re
import threading
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Annotated, Any, Literal, Optional

from langchain.agents.middleware.types import AgentMiddleware, ModelRequest, ModelResponse
from langchain_core.messages import SystemMessage
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from executor.tool.tool_utils import ToolRecoverableException
from executor.settings import DEFAULT_MEMORY_FORMAT
from executor.types import MemoryFormat
from executor.utils import atomic_write_text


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
VariableNoteText = Annotated[
    str, StringConstraints(strip_whitespace=True, max_length=500)
]

ScopeKind = Literal["Execution", "Document", "Subject"]

MemoryType = Literal["dict", "list", "str", "int", "float", "bool"]
MemoryValue = dict[str, Any] | list[Any] | str | int | float | bool | None

# bool is an int subclass, so the numeric types exclude it explicitly. A float
# variable also accepts an int, which JSON does not distinguish from a whole float.
_TYPE_CHECKS: dict[str, Callable[[Any], bool]] = {
    "dict": lambda value: isinstance(value, dict),
    "list": lambda value: isinstance(value, list),
    "str": lambda value: isinstance(value, str),
    "int": lambda value: isinstance(value, int) and not isinstance(value, bool),
    "float": lambda value: isinstance(value, (int, float)) and not isinstance(value, bool),
    "bool": lambda value: isinstance(value, bool),
}

NotesText = Annotated[str, StringConstraints(max_length=20_000)]


class MemoryFormatError(ValueError):
    """Raised for a memory format that cannot be rendered or read back."""


class MemoryError(ToolRecoverableException):
    """Raised when a change would violate the fixed working-memory format.

    Subclasses `ToolRecoverableException`, and so `ValueError`, which the
    runtime records as `invalid_output` so the node attempt is retried rather
    than crashing the execution.
    """


def _type_error(memory_type: str, value: Any) -> str | None:
    """Return why `value` does not fit `memory_type`, or None when it does.

    None is the unset state and fits every type.
    """

    if value is None or _TYPE_CHECKS[memory_type](value):
        return None
    return f"expected {memory_type}, got {type(value).__name__}"


class MemoryVariable(BaseModel):
    """One named value with a fixed meaning and indexing scope."""

    # `revalidate_instances` matters here: the document mutators build a new
    # variable with `model_copy`, which does not validate, and hand the instance
    # to `MemoryDocument._replace`. Pydantic accepts an already-constructed
    # model unchecked by default, which let an over-long note or definition
    # through. Revalidating makes `_replace` the real validation gate it claims
    # to be, for every current and future mutator.
    model_config = ConfigDict(extra="forbid", revalidate_instances="always")

    definition: DefinitionText = Field(
        description="Meaning and unit of this variable. Fixed at creation."
    )
    scope: Optional[ScopeText] = Field(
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
    type: MemoryType = Field(
        description=(
            "Type of the value: dict, list, str, int, float, or bool. Fixed "
            "at creation. A dict is updated field by field; every other type "
            "is replaced whole."
        ),
    )
    value: MemoryValue = Field(
        default=None,
        description="Current value. Must match `type`.",
    )
    note: Optional[VariableNoteText] = Field(
        default=None,
        description=(
            "Optional observation about this variable recorded during "
            "execution, such as how the source document labelled the value or "
            "why it is absent. Unlike `definition`, which the graph fixes at "
            "creation, this may be replaced as work proceeds. An empty string "
            "clears it. Context only: never put a value another node has to "
            "read here."
        ),
    )

    @model_validator(mode="after")
    def _check_value_matches_type(self) -> "MemoryVariable":
        problem = _type_error(self.type, self.value)
        if problem is not None:
            raise ValueError(problem)
        return self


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

    @model_validator(mode="after")
    def _check_notes_are_non_empty(self) -> "MemoryDocument":
        """A stored note is absent or non-empty; "" only clears a note in an update."""

        for variables in (self.predefined_variables, self.working_variables):
            for name, variable in variables.items():
                if variable.note == "":
                    raise ValueError(f"{name!r}: a stored note must be non-empty or null")
        return self

    def _replace(self, **changes: Any) -> "MemoryDocument":
        """Return a validated copy with the given top-level fields replaced."""

        data = self.model_dump(mode="python")
        data.update(changes)
        return type(self).model_validate(data)

    def set_predefined_value(self, name: str, value: Any) -> "MemoryDocument":
        """Return a copy with one existing predefined variable updated.

        None leaves the variable unchanged for every type. A dict variable
        takes `value` as the fields to change and keeps its other fields;
        every other type is replaced whole.
        """

        if name not in self.predefined_variables:
            raise MemoryError(f"Unknown predefined memory variable: {name!r}")
        if value is None:
            return self
        variable = self.predefined_variables[name]
        problem = _type_error(variable.type, value)
        if problem is not None:
            raise MemoryError(f"{name!r}: {problem}")
        if variable.type == "dict" and variable.value is not None:
            value = {**variable.value, **value}
        updated = dict(self.predefined_variables)
        updated[name] = variable.model_copy(update={"value": value})
        return self._replace(predefined_variables=updated)

    def set_working_variable(
        self,
        name: str,
        *,
        definition: str,
        scope: str | None = None,
        scope_kind: ScopeKind,
        type: MemoryType,
        value: Any,
        note: str | None = None,
    ) -> "MemoryDocument":
        """Return a copy with one working variable created or overridden.

        A working variable belongs to the agents, not the graph, so restating
        it with a different definition or scope overrides it rather than
        failing: rejecting the drift discarded the whole node result that
        carried it. The type is the exception: it fixes how the value is
        written, so an existing variable keeps the type it was created with.
        Keeps an existing value when `value` is None, and merges a dict value
        into an existing dict field by field, as set_predefined_value does.
        Keeps an existing note when `note` is None, so overriding a value does
        not silently drop the observation recorded with it; an empty note clears it.
        """

        if name in self.predefined_variables:
            raise MemoryError(
                f"{name!r} is a predefined memory variable; set its value "
                "with set_predefined_value instead."
            )
        existing = self.working_variables.get(name)
        if existing is not None and existing.type != type:
            raise MemoryError(
                f"{name!r} is an existing working variable of type "
                f"{existing.type}; it cannot be restated as {type}."
            )
        if existing is not None and value is None:
            value = existing.value
        elif existing is not None and existing.type == "dict" and isinstance(value, dict):
            value = {**(existing.value or {}), **value}
        if note is None:
            stored_note = existing.note if existing is not None else None
        else:
            stored_note = note.strip() or None
        updated = dict(self.working_variables)
        updated[name] = MemoryVariable(
            definition=definition,
            scope=scope,
            scope_kind=scope_kind,
            type=type,
            value=value,
            note=stored_note,
        )
        return self._replace(working_variables=updated)

    def set_variable_note(self, name: str, note: str | None) -> "MemoryDocument":
        """Return a copy with one variable's note replaced.

        None leaves the note unchanged; an empty note clears it. Works for
        predefined and working variables alike: a note is an execution-time
        observation, so unlike a definition it is not owned by the graph.
        Replaces rather than appends, matching how a value is set; run-level
        prose that must accumulate belongs in `append_notes`.
        """

        if note is None:
            return self
        stored = note.strip() or None
        if name in self.predefined_variables:
            updated = dict(self.predefined_variables)
            updated[name] = updated[name].model_copy(update={"note": stored})
            return self._replace(predefined_variables=updated)
        if name in self.working_variables:
            updated = dict(self.working_variables)
            updated[name] = updated[name].model_copy(update={"note": stored})
            return self._replace(working_variables=updated)
        raise MemoryError(
            f"Unknown memory variable: {name!r}. Create the working variable "
            "before annotating it."
        )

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
        """Return the canonical JSON representation, the stored source of truth."""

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
    header += f"\n\nScope kind: {variable.scope_kind}"
    header += f"\n\nType: {variable.type}"
    if variable.note is not None:
        header += f"\n\nNote: {variable.note}"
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


_VARIABLE_BLOCK_RE = re.compile(
    r"### `(?P<name>[a-z][a-z0-9_]*)`\n\n"
    r"Definition: (?P<definition>[^\n]+)\n\n"
    r"(?:Scope: (?P<scope>[^\n]+)\n\n)?"
    r"Scope kind: (?P<scope_kind>[^\n]+)\n\n"
    r"Type: (?P<type>[^\n]+)\n\n"
    r"(?:Note: (?P<note>[^\n]+)\n\n)?"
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
_VALUES_BULLET_RE = re.compile(r"^- `([^`]+)`:[ \t]*(.*)$", re.MULTILINE)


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
    memory_type = match["type"].strip()
    if match["label"] == "Values":
        value: Any = {
            key: _parse_scalar(entry) for key, entry in _VALUES_BULLET_RE.findall(body)
        }
    elif not body:
        value = None
    elif memory_type == "str":
        # Declared strings stay strings; guessing would turn "0.00" into a float.
        value = body
    elif memory_type == "list":
        value = json.loads(body)
    else:
        value = _parse_scalar(body)
    scope = match["scope"]
    note = match["note"]
    return MemoryVariable(
        definition=match["definition"].strip(),
        scope=scope.strip() if scope else None,
        scope_kind=match["scope_kind"].strip(),
        type=memory_type,
        value=value,
        note=note.strip() if note else None,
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


# -- Locked file access -------------------------------------------------------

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
    """Locked, format-agnostic persistence for one memory file, with a view.

    `path` holds the source of truth in `format` (default "json"). When
    `view_path` is given, every write also re-renders the whole document as
    Markdown beside it, for human review only, regardless of `format`; the
    view is never read back. The two files are not swapped atomically
    together, so a crash between them can leave the view one write behind;
    treat it as a rendering, never as data.
    """

    def __init__(
        self,
        path: Path,
        *,
        format: MemoryFormat = DEFAULT_MEMORY_FORMAT,
        view_path: Path | None = None,
    ) -> None:
        if format not in ("json", "md"):
            raise MemoryFormatError(f"Unsupported memory format: {format!r}")
        self.path = path
        self.format = format
        self.view_path = view_path
        self._lock = _lock_for(path)

    def initialize(self, document: MemoryDocument) -> None:
        """Create or replace the memory file from a starting document."""

        with self._lock:
            self._persist(document)

    def read(self) -> MemoryDocument:
        """Return the current memory document."""

        with self._lock:
            return MemoryDocument.parse(
                self.path.read_text(encoding="utf-8"), self.format
            )

    def write(self, document: MemoryDocument) -> None:
        """Replace the memory file with a complete document."""

        with self._lock:
            self._persist(document)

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

    def _persist(self, document: MemoryDocument) -> None:
        """Write the authoritative file, then re-render the optional view."""

        atomic_write_text(self.path, document.serialize(self.format))
        if self.view_path is not None:
            atomic_write_text(self.view_path, document.to_markdown())


# -- Agent-facing tools -------------------------------------------------------

class MemoryVariableUpdate(BaseModel):
    """A new value for a variable whose definition and scope are already fixed."""

    model_config = ConfigDict(extra="forbid", revalidate_instances="always")

    value: MemoryValue = Field(
        default=None,
        description=(
            "New value, matching the variable's `type`. null leaves the value "
            "unchanged. For a dict variable, give only the fields to change; "
            "its other fields are kept."
        ),
    )
    note: Optional[VariableNoteText] = Field(
        default=None,
        description=(
            "Optional observation about this variable, such as how the source "
            "document labelled the value or why it is absent. null leaves the "
            "note unchanged; an empty string clears it. Context only: a value a "
            "later node has to read belongs in `value`."
        ),
    )


class MemoryDocumentUpdate(BaseModel):
    """Memory changes to apply to a Memory Document."""

    # Carried on the result the agent already produces so a memory write
    # costs no extra model round trip (a dedicated tool call would).
    model_config = ConfigDict(extra="forbid", revalidate_instances="always")

    predefined_variable_updates: dict[VariableName, MemoryVariableUpdate] = Field(
        default_factory=dict,
        description=(
            "New values for existing predefined variables, keyed by the "
            "variable's exact lower_snake_case name. The graph owns their "
            "definition and scope, so only the value and note change here."
        ),
    )

    working_variables_overrides: dict[VariableName, MemoryVariable] = Field(
        default_factory=dict,
        description=(
            "Working variables to create or update, keyed by "
            "lower_snake_case name (not a PascalCase field name). Each entry "
            "is the whole variable, so state its definition, scope_kind and "
            "type every time; an entry naming an existing variable must repeat "
            "the type it was created with. A null value keeps the existing "
            "value, and a dict value merges into it field by field."
        ),
    )

    append_notes: Optional[NotesText] = Field(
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
            self.predefined_variable_updates
            or self.working_variables_overrides
            or (self.append_notes or "").strip()
        )

    def apply_to(self, document: MemoryDocument) -> MemoryDocument:
        """Return `document` with every requested change applied.

        Collects every rejected change and raises once, so the writer can fix
        them all in one retry. Nothing is applied when any change is rejected.
        """

        updated = document
        problems: list[str] = []
        for name, update in self.predefined_variable_updates.items():
            try:
                updated = updated.set_predefined_value(name, update.value)
                updated = updated.set_variable_note(name, update.note)
            except ValueError as error:
                problems.append(str(error))
        for name, variable in self.working_variables_overrides.items():
            try:
                updated = updated.set_working_variable(
                    name,
                    definition=variable.definition,
                    scope=variable.scope,
                    scope_kind=variable.scope_kind,
                    type=variable.type,
                    value=variable.value,
                    note=variable.note,
                )
            except ValueError as error:
                # MemoryError already names the variable; a validation error does not.
                problems.append(
                    str(error) if isinstance(error, MemoryError) else f"{name!r}: {error}"
                )
        addition = (self.append_notes or "").strip()
        if addition:
            try:
                updated = updated.append_notes(addition)
            except ValueError as error:
                problems.append(f"notes: {error}")
        if problems:
            raise MemoryError(
                "Memory update rejected and nothing was saved: "
                + "; ".join(problems)
            )
        return updated


_MEMORY_PROMPT_TEMPLATE = (
    "<agent_memory>\n{agent_memory}\n</agent_memory>\n\n"
    "The above <agent_memory> is shared memory for this task, loaded once "
    "and already current - there is no tool to re-read it. To change it, "
    "fill in the memory field of the structured result you already return; "
    "those changes are saved automatically. Each variable's definition, type "
    "and scope are fixed, so only its value can change. A null value leaves a "
    "variable unchanged; for a dict variable, give just the fields to change "
    "and the others are kept."
)


class ExecutorMemoryMiddleware(AgentMiddleware):
    """Injects one execution's memory into the system prompt.

    Registers no tools, matching Deep Agents' own `MemoryMiddleware`: memory is
    read once and injected, and agents request changes through the memory field
    of the structured result they already return (`MemoryDocumentUpdate` for
    nodes, `HookResult.memory` for hooks), which the executor applies. A
    dedicated read/write tool pair was measured to cost a full model round trip
    per use and dominated token consumption, so there is deliberately no tool
    path.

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
    instead of Deep Agents' generic `memory=[...]` file mount.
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

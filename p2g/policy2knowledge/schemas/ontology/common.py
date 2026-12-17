"""Source references, artifact format versions and shared types.

Four versions stay distinct: the extraction schema version (`kg_extraction` SCHEMA_VERSION, read from the
inputs), the format version of each ontology artifact (below), the ontology release/revision (Stage 5: a
reviewer-chosen `release_id` plus the draft `revision` it was compiled from) and the model protocol version. Every
format string here starts with `ontology-`, so none can be mistaken for the legacy `ontology.json` (version 0.1) the
extractor's skill writes.
"""

from typing import Annotated, Literal

from pydantic import Field, StringConstraints

from ..common.base import Contract, Text


PROFILES_FORMAT = "ontology-profiles/1.0"
BUILD_MANIFEST_FORMAT = "ontology-build-manifest/1.0"
SEED_FORMAT = "ontology-seed/1.0"
DECISIONS_FORMAT = "ontology-candidate-decisions/1.0"
VOCABULARY_FORMAT = "ontology-vocabulary/1.0"
ALIGNMENT_FORMAT = "ontology-alignment/1.0"
REVIEW_FORMAT = "ontology-review/1.0"
ALIGN_MANIFEST_FORMAT = "ontology-align-manifest/1.0"
PATTERNS_FORMAT = "ontology-patterns/1.0"
GENERALIZE_MANIFEST_FORMAT = "ontology-generalize-manifest/1.0"
DRAFT_FORMAT = "ontology-draft/1.0"
DRAFT_ALIGNMENTS_FORMAT = "ontology-draft-alignments/1.0"
DRAFT_REVIEW_FORMAT = "ontology-draft-review/1.0"
VALIDATION_FORMAT = "ontology-validation/1.0"
DRAFT_MANIFEST_FORMAT = "ontology-draft-manifest/1.0"
REVIEW_DECISIONS_FORMAT = "ontology-review-decisions/1.0"
RELEASE_FORMAT = "ontology-release/1.0"
RELEASE_MAPPINGS_FORMAT = "ontology-release-mappings/1.0"
RELEASE_REVIEW_FORMAT = "ontology-release-review/1.0"
CHANGESET_FORMAT = "ontology-changeset/1.0"
UPDATE_MANIFEST_FORMAT = "ontology-update-manifest/1.0"
RELEASE_MANIFEST_FORMAT = "ontology-release-manifest/1.0"
PROBES_FORMAT = "ontology-probes/1.0"
GATE_FORMAT = "ontology-release-validation/1.0"
# The seed an update derives from its base release. Its terms are reviewed release terms, never an independent seed,
# so a release never cites it as provenance; a user seed may not use this ID.
RELEASE_SEED_ID = "release"

# A document identity is unique across the inputs of one build; record IDs are only unique within a document.
InputId = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")]
Severity = Literal["info", "warning", "error"]
# exact: span found once; line_only: no mention was given; the others are unresolved mentions, told apart by the
# cited line's text (unverified: that text is not in the extraction).
EvidenceStatus = Literal["exact", "line_only", "ambiguous_span", "mention_not_found", "unverified"]


class OccurrenceRef(Contract):
    """One place in one document: a local record ID plus the expression path inside that record."""

    input_id: InputId
    record_id: Text
    path: Text | None = Field(default=None, description='Where inside the record, e.g. "condition.all[1].not".')


class EvidenceRef(Contract):
    """Source evidence as the extractor resolved it, with the quality of that resolution."""

    line: int = Field(ge=1)
    status: EvidenceStatus
    mention: Text | None = None
    span: Annotated[list[int], Field(min_length=2, max_length=2)] | None = None
    line_text: str | None = Field(default=None, description="The cited line, when the extraction carries it.")
    heading: str | None = None
    unit_id: str | None = None
    row: int | None = Field(default=None, ge=1)
    column: int | None = Field(default=None, ge=1)
    item: int | None = Field(default=None, ge=1)

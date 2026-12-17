"""Issues a human must review."""

from typing import Annotated, Literal

from pydantic import StringConstraints

from ..common.base import Contract, OriginalLines, ScopeId, Text
from .bundle import BundleId
from .entity import EntityId
from .information import CalculationId, ClaimId, InformationId
from .rule import RuleId


IssueId = Annotated[str, StringConstraints(pattern=r"^Q_L\d{4,}_\d{2,}$")]
# "uncovered" is reserved for lines no item accounts for; code creates those issues.
IssueKind = Literal["ambiguity", "missing_reference", "conflict", "uncovered"]
# Issues may also cite the semantic records they concern.
ItemId = RuleId | InformationId | IssueId | ClaimId | CalculationId | BundleId | EntityId | ScopeId


class Issue(Contract):
    issue_id: IssueId
    kind: IssueKind
    description: Text
    item_ids: list[ItemId]
    original_line: OriginalLines

"""Base contract, schema versions and primitives shared by every schema module."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, StringConstraints


SCHEMA_VERSION = "2.5"
# 2.3 and 2.4 results still load: every field added since is optional in the output contracts.
READABLE_SCHEMA_VERSIONS = ("2.3", "2.4", "2.5")
SchemaVersion = Literal["2.3", "2.4", "2.5"]

Text = Annotated[str, StringConstraints(min_length=1, pattern=r"\S")]
# Scopes are referenced by entities, conditions, rules, claims and bundles, so the ID lives here.
ScopeId = Annotated[str, StringConstraints(pattern=r"^S_L\d{4,}_\d{2,}$")]
# Source line number -> its text.
OriginalLines = dict[str, str]


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)

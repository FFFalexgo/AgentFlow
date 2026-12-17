"""Compatibility re-exports; the protocol contracts live in `schemas/protocol.py` and the prompts in `prompts/`."""

from .prompts import PHASE_INSTRUCTIONS
from .prompts.extraction import INSTRUCTIONS
from ..schemas.kg_extraction.protocol import (
    PROTOCOL_VERSION, RELATIONS, REQUIRED_KINDS, Batch, Correction, Drop, Item, ItemKind, LineRange, NumberedLine,
    Patch, Problem, ProposedInformation, ProposedInformationRelation, ProposedIssue, ProposedOrderedRelation,
    ProposedParallelGroup, ProposedRelation, ProposedRule, Repair, Reply, Request, endpoints,
)

__all__ = [
    "INSTRUCTIONS", "PHASE_INSTRUCTIONS", "PROTOCOL_VERSION", "RELATIONS", "REQUIRED_KINDS", "Batch", "Correction",
    "Drop", "Item", "ItemKind", "LineRange", "NumberedLine", "Patch", "Problem", "ProposedInformation",
    "ProposedInformationRelation", "ProposedIssue", "ProposedOrderedRelation", "ProposedParallelGroup",
    "ProposedRelation", "ProposedRule", "Repair", "Reply", "Request", "endpoints",
]

"""LLM instructions, assembled per phase. Prompts hold text only; response schemas come from the Pydantic contracts."""

from .extraction import EXTRACT, INSTRUCTIONS
from .reconciliation import RECONCILE
from .repair import REPAIR


PHASE_INSTRUCTIONS = {"extract": EXTRACT, "repair": REPAIR, "reconcile": RECONCILE}


def instructions_for(phase: str) -> str:
    return INSTRUCTIONS + "\n\n" + PHASE_INSTRUCTIONS[phase]

"""Compatibility re-exports; the extraction pipeline lives in `extraction.pipeline`."""

from .extraction.pipeline import Extractor, Sender, code_version, counts_of, run

__all__ = ["Extractor", "Sender", "code_version", "counts_of", "run"]

"""Root package for fixture policy graph packages, so tools can share code.

Graph-specific tools live under each graph's ``package/tools/`` directory.
Tools shared across fixture graphs live under ``fixtures/shared_tools/`` and
are imported into a graph's own tools module rather than referenced
directly from overlays.
"""

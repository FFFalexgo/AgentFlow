"""Tool functions shared across multiple fixture policy graphs.

Import shared tools into a graph's own package/tools module and reference that graph-level module from the overlay. The executor validates and snapshots the referenced module; imported shared dependencies remain repository dependencies.
"""

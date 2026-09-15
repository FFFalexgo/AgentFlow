**Node tools**

Overlay schema `2.4.0` supports an optional `tools` list on each node. Tools supplement the request-document tools and caller-supplied `additional_tool_list`. Existing overlays that omit `tools` retain their behavior.

**Authoring**

Create a self-contained Python file inside the policy package, for example `tools/totals.py`:

```python
from langchain_core.tools import tool


@tool
def sum_amounts(amounts: list[float]) -> float:
    """Sum the supplied amounts."""
    return sum(amounts)
```

Add the reference to that node's entry in the package's existing `overlay.json`:

```json
{
  "nodes": {
    "check_total": {
      "tools": ["tools/totals.py:sum_amounts"]
    }
  }
}
```

This is a node fragment, not a complete overlay. Keep the existing overlay metadata and target graph binding. The node ID must exist in the graph.

**Loading and execution**

1. `PolicyGraph.load()` validates unique references, their syntax, and package-local regular source files. Absolute paths, traversal, symlinks, and missing sources fail before execution. Validation does not import the tool modules.
2. `ExecutionWorkspace.initialize()` copies each referenced source into `audit/` at its package-relative path. A shared source file is snapshotted once.
3. `NodeExecutionSpec.tool_references` selects the current node's references in declared order. `NodeExecutor` imports them from the audit snapshot for each attempt and requires each named symbol to be a LangChain `BaseTool` instance.
4. Agent builders receive request-document tools, then the node's tools, then caller-supplied tools. Each attempt loads fresh tool instances. The executor's default recursion limit remains `80`, with the existing `recursion_limit` override available.

Resume uses the workspace's audited tool source, so later edits to the package source do not change that execution's tool implementation. Existing workspaces without a newly configured tool snapshot cannot run that tool; initialize a new workspace for such a configuration change. Provider configuration and evaluator-owned tools continue to use their existing interfaces.

**Source-file requirements**

Only explicitly referenced Python source files are snapshotted. Sibling modules and data files are not copied automatically. Tool functions run as trusted Python code in the executor process; audit snapshots record provenance and do not sandbox the functions. Choose distinct tool names across node tools and caller-supplied tools to keep agent selection unambiguous.

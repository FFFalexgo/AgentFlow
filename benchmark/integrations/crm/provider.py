"""CRM tools and isolated native cases."""

from pathlib import Path

from benchmark.integrations.native_case import NativeCase, worker
from benchmark.integrations.scheduled import ScheduledBenchmark

from .controllers import LOOKUP


class CrmCase(NativeCase):
    """Add policy lookup scoped to the active CRM domain."""

    search_tool = LOOKUP
    local_search = True

    def configure_tools(self, tools: list[dict]) -> None:
        """Expose the domain policy without modifying the native business registry."""
        tools.append(self._text_tool(LOOKUP, "query", "Consult this domain's policy."))


class CrmBenchmark(ScheduledBenchmark):
    """Run CRM in its own pinned Python environment."""

    case_type = CrmCase

    @staticmethod
    def command(python: Path, root: Path) -> dict:
        """Launch the CRM worker with the selected harness as its working directory."""
        return worker(python, root, Path(__file__).with_name("native.py"))

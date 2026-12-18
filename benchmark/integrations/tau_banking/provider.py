"""Banking tools and isolated native cases."""

from pathlib import Path

from benchmark.integrations.native_case import NativeCase, worker
from benchmark.integrations.scheduled import ScheduledBenchmark

from .controllers import LOOKUP


class BankingCase(NativeCase):
    """Expose only the controlled native knowledge search."""

    search_tool = LOOKUP

    def configure_tools(self, tools: list[dict]) -> None:
        """Reject alternate search paths before any action."""
        names = {tool["name"] for tool in tools}
        if LOOKUP not in names or {"shell", "grep", "KB_search_bm25", "KB_search_dense"} & names:
            raise ValueError("Unexpected Banking search paths")


class BankingBenchmark(ScheduledBenchmark):
    """Run Banking in its own pinned Python environment."""

    case_type = BankingCase

    @staticmethod
    def command(python: Path, root: Path) -> dict:
        """Launch the Banking worker with the selected harness as its working directory."""
        command = worker(python, root, Path(__file__).with_name("native.py"))
        command["env"]["TAU2_DATA_DIR"] = str(root.resolve() / "data")
        return command

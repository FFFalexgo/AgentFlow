from pathlib import Path

from sop_bench_adapter.agent import _add_benchmark_runtime_guidance


def test_adds_benchmark_guidance_to_runtime_prompt(tmp_path: Path) -> None:
    prompt_path = tmp_path / "executor.md"
    prompt_path.write_text("# Runtime\n", encoding="utf-8")

    _add_benchmark_runtime_guidance(prompt_path)

    prompt = prompt_path.read_text(encoding="utf-8")
    assert "## SOP-Bench interface contract" in prompt
    assert "## Task location" in prompt
    assert "files/task.json" in prompt
    assert "the `task.json` request document" not in prompt


def test_does_not_duplicate_benchmark_guidance(tmp_path: Path) -> None:
    prompt_path = tmp_path / "executor.md"
    prompt_path.write_text("# Runtime\n", encoding="utf-8")

    _add_benchmark_runtime_guidance(prompt_path)
    _add_benchmark_runtime_guidance(prompt_path)

    assert (
        prompt_path.read_text(encoding="utf-8").count(
            "## SOP-Bench interface contract"
        )
        == 1
    )

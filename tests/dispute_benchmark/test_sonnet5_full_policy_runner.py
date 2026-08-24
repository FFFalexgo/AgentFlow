import importlib.util
from pathlib import Path
from types import ModuleType


PROJECT_ROOT = Path(__file__).resolve().parents[2]
SCRIPT_PATH = PROJECT_ROOT / "scripts" / "run_dispute_full_policy_sonnet5.py"


def load_runner() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "run_dispute_full_policy_sonnet5",
        SCRIPT_PATH,
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_fixed_dataset_contains_expected_30_plus_5_cases() -> None:
    runner = load_runner()

    selected = runner.selected_case_ids()

    assert len(selected) == 35
    assert len(selected) == len(set(selected))
    assert [case_id[:3] for case_id in selected[:30]] == [
        f"p{index:02d}" for index in range(1, 31)
    ]
    assert [case_id[:3] for case_id in selected[30:]] == [
        "p31",
        "p35",
        "p42",
        "p46",
        "p47",
    ]


def test_command_fixes_full_policy_graph_sonnet5_configuration(
    tmp_path: Path,
) -> None:
    runner = load_runner()

    command = runner.build_command(
        runner.selected_case_ids(limit=10),
        tmp_path / "results",
        workers=3,
    )

    assert command.count("--case") == 10
    assert command[command.index("--arm") + 1] == "graph"
    assert command[command.index("--model") + 1] == (
        "global.anthropic.claude-sonnet-5"
    )
    assert command[command.index("--agent-provider") + 1] == "aws"
    assert command[command.index("--reasoning-effort") + 1] == "medium"
    assert command[command.index("--workers") + 1] == "3"


def test_aws_preflight_rejects_missing_credentials(monkeypatch) -> None:
    runner = load_runner()
    session = type("Session", (), {"get_credentials": lambda self: None})
    monkeypatch.setattr(runner.boto3, "Session", session)

    try:
        runner.require_aws_credentials()
    except RuntimeError as error:
        assert "AWS credentials are unavailable" in str(error)
    else:
        raise AssertionError("Missing AWS credentials were accepted.")

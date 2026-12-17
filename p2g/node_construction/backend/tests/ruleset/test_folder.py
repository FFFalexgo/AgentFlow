"""File-level IO of a ruleset folder: atomic writes with a .bak backup."""

import json

from ruleset.folder import write_json


def test_write_json_keeps_a_backup(tmp_path):
    assert write_json(tmp_path, "a.json", {"x": 1}) == ("a.json", False)
    assert write_json(tmp_path, "a.json", {"x": 2}) == ("a.json", True)

    assert json.loads((tmp_path / "a.json.bak").read_text())["x"] == 1
    assert json.loads((tmp_path / "a.json").read_text())["x"] == 2
    assert [p.name for p in tmp_path.iterdir() if p.name.endswith(".tmp")] == []

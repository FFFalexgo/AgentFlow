"""Dataset identity checks for the tau2 integration."""

import json

from ..dataset import load_tasks


def test_selection_preserves_source_indexes(tmp_path):
    tasks_path = tmp_path / "domains" / "retail" / "tasks.json"
    tasks_path.parent.mkdir(parents=True)
    tasks_path.write_text(json.dumps([{"id": "alpha"}, {"id": "beta"}, {"id": "gamma"}]))
    tasks = load_tasks("retail", dataset_root=tmp_path, task_ids=("gamma", "alpha"))
    assert [(task.id, task.index) for task in tasks] == [("gamma", 2), ("alpha", 0)]

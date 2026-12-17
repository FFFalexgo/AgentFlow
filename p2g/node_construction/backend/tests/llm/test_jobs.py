"""Background unit-field extraction jobs (step 2.1): FeatureJobs.start/get without going through the HTTP server."""

import json
import time

import pytest
from langchain_core.messages import AIMessage

from llm.jobs import FeatureJobs
from ruleset.validate import ValidationFailed


def dataset() -> dict[str, object]:
    return {
        "rules": {"rules": [{"rule_id": "R_L0010_01"}, {"rule_id": "R_L0011_01"}]},
        "conditions": {"conditions": []},
        "information": {"information": []},
        "relations": {"relations": [{"type": "sequential", "from": "R_L0010_01", "to": "R_L0011_01"}]},
    }


ANSWER = {
    "rules": {
        "R_L0010_01": {
            "category": "observe",
            "tools": ["get_user"],
            "llm_required": False,
            "memory_fields": [
                {
                    "name": "user",
                    "type": "dict",
                    "definition": "the user",
                    "scope": "customer",
                    "scope_kind": "Subject",
                    "consumers": ["R_L0011_01"],
                }
            ],
        },
        "R_L0011_01": {"category": "process", "tools": [], "llm_required": True, "memory_fields": []},
    },
    "conds": {},
}


class FakeModel:
    def __init__(self, text: str) -> None:
        self.text = text

    def invoke(self, _messages: object) -> AIMessage:
        return AIMessage(content=self.text)


def wait_for(jobs: FeatureJobs, job: dict[str, object]) -> dict[str, object]:
    for _ in range(100):
        snapshot = jobs.get(str(job["job_id"]))
        assert snapshot is not None
        if snapshot["status"] != "running":
            return snapshot
        time.sleep(0.05)
    raise AssertionError("feature job did not finish")


def test_job_extracts_unit_fields() -> None:
    jobs = FeatureJobs()
    snapshot = wait_for(jobs, jobs.start(dataset(), FakeModel(json.dumps(ANSWER))))

    assert snapshot["status"] == "done"
    result = snapshot["result"]
    units = {unit["id"]: unit for unit in result["unit_graph"]["units"]}
    assert units["R_L0010_01"]["tools"] == ["get_user"]
    assert units["R_L0010_01"]["memory_fields"][0]["consumers"] == ["R_L0011_01"]
    assert units["R_L0011_01"]["features"]["llm_required"] == 1
    assert result["node_json"]["nodes"]
    assert snapshot["written"] == []


def test_job_stores_the_unit_graph_and_survives_a_failing_store() -> None:
    jobs = FeatureJobs()
    stored: list[object] = []
    done = wait_for(jobs, jobs.start(dataset(), FakeModel(json.dumps(ANSWER)), store=lambda document: stored.append(document) or ["unit_graph.json"]))
    assert done["written"] == ["unit_graph.json"]
    assert stored[0]["units"][0]["id"] == "R_L0010_01"

    def failing(_document: object) -> list[str]:
        raise OSError("read-only folder")

    broken = wait_for(jobs, jobs.start(dataset(), FakeModel(json.dumps(ANSWER)), store=failing))
    assert broken["status"] == "done"
    assert "read-only folder" in broken["warnings"][-1]


def test_job_reports_unusable_model_output() -> None:
    jobs = FeatureJobs()
    snapshot = wait_for(jobs, jobs.start(dataset(), FakeModel("not json")))

    assert snapshot["status"] == "error"
    assert snapshot["error"]


def test_start_rejects_unusable_ruleset() -> None:
    with pytest.raises(ValidationFailed):
        FeatureJobs().start({"rules": {}}, FakeModel("{}"))

import json
import time
from http import HTTPStatus
from threading import Thread
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest
from langchain_core.messages import AIMessage

from api.app import create_server
from ruleset.folder import RULESET_FILES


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


@pytest.fixture
def rulesets(tmp_path):
    folder = tmp_path / "demo_run"
    folder.mkdir()
    for key, name in RULESET_FILES.items():
        if key in dataset():
            (folder / f"{name}.json").write_text(json.dumps(dataset()[key]), encoding="utf-8")
    (tmp_path / "not_a_ruleset").mkdir()
    return tmp_path


@pytest.fixture
def base_url(rulesets):
    def factory(model_id: str | None) -> FakeModel:
        if model_id == "broken":
            raise RuntimeError("no credentials")
        return FakeModel(json.dumps(ANSWER))

    server = create_server("127.0.0.1", 0, factory, rulesets)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = server.server_address
    yield f"http://{host}:{port}"
    server.shutdown()
    server.server_close()
    thread.join(timeout=5)


def post(base: str, body: dict[str, object]) -> Request:
    return Request(
        f"{base}/api/node-construction/features",
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json"},
    )


def test_serves_static_app_safely(base_url: str) -> None:
    with urlopen(f"{base_url}/rule2node/", timeout=5) as page:
        assert "app/app.js" in page.read().decode("utf-8")
        assert "frame-ancestors 'self'" in page.headers["Content-Security-Policy"]
    with urlopen(f"{base_url}/rule2node/core/api.js", timeout=5) as script:
        assert script.headers["Content-Type"].endswith("javascript; charset=utf-8")
    with urlopen(f"{base_url}/", timeout=5) as root:
        assert root.url.endswith("/rule2node/")
    with pytest.raises(HTTPError) as escaped:
        urlopen(f"{base_url}/rule2node/..%2Fbackend%2Fserver.py", timeout=5)
    assert escaped.value.code == HTTPStatus.BAD_REQUEST
    with pytest.raises(HTTPError) as missing:
        urlopen(f"{base_url}/rule2node/nope.js", timeout=5)
    assert missing.value.code == HTTPStatus.NOT_FOUND


def wait_for_api(base_url: str, job: dict[str, object]) -> dict[str, object]:
    for _ in range(100):
        with urlopen(f"{base_url}/api/node-construction/features/{job['job_id']}", timeout=5) as polled:
            snapshot = json.loads(polled.read())
        if snapshot["status"] != "running":
            return snapshot
        time.sleep(0.05)
    raise AssertionError("feature job did not finish")


def test_feature_api_runs_a_job_and_rejects_bad_requests(base_url: str, rulesets) -> None:
    with urlopen(post(base_url, {"dataset": dataset()}), timeout=5) as accepted:
        assert accepted.status == HTTPStatus.ACCEPTED
        snapshot = wait_for_api(base_url, json.loads(accepted.read()))
    assert snapshot["status"] == "done"
    assert snapshot["written"] == []
    assert not (rulesets / "demo_run" / "unit_graph.json").exists()

    for body, code in (
        ({"dataset": 1}, HTTPStatus.BAD_REQUEST),
        ({"dataset": {"rules": {}}}, HTTPStatus.UNPROCESSABLE_ENTITY),
        ({"dataset": dataset(), "model": "broken"}, HTTPStatus.BAD_GATEWAY),
        ({"dataset": dataset(), "params": {"tau": "high"}}, HTTPStatus.BAD_REQUEST),
    ):
        with pytest.raises(HTTPError) as error:
            urlopen(post(base_url, body), timeout=5)
        assert error.value.code == code, body
    with pytest.raises(HTTPError) as unknown:
        urlopen(f"{base_url}/api/node-construction/features/missing", timeout=5)
    assert unknown.value.code == HTTPStatus.NOT_FOUND


def api(base: str, route: str, body: dict[str, object], method: str = "POST") -> Request:
    return Request(f"{base}/api/node-construction/{route}", data=json.dumps(body).encode(), headers={"Content-Type": "application/json"}, method=method)


def extract_into_folder(base_url: str) -> dict[str, object]:
    with urlopen(post(base_url, {"dataset": dataset(), "folder": "demo_run"}), timeout=5) as accepted:
        return wait_for_api(base_url, json.loads(accepted.read()))


def test_extraction_writes_unit_graph_into_the_folder_and_keeps_the_old_one(base_url: str, rulesets) -> None:
    first = extract_into_folder(base_url)
    assert first["written"] == ["unit_graph.json"]
    document = json.loads((rulesets / "demo_run" / "unit_graph.json").read_text(encoding="utf-8"))
    assert document["generator"]["model"] == "unknown"
    assert document["units"][1]["features"]["llm_required"] == 1

    extract_into_folder(base_url)
    assert (rulesets / "demo_run" / "unit_graph.json.bak").is_file()


def test_build_graph_endpoint_is_synchronous_and_needs_no_model(base_url: str, rulesets) -> None:
    with urlopen(api(base_url, "build-graph", {"dataset": dataset(), "folder": "demo_run"}), timeout=5) as response:
        reply = json.loads(response.read())
    document = reply["result"]["unit_graph"]
    assert reply["written"] == ["unit_graph.json"]
    assert document["features_extracted"] is False
    assert reply["result"]["features_extracted"] is False
    assert document["units"][0]["category"] == "observe"  # stub fields: no LLM ran to classify it
    saved = json.loads((rulesets / "demo_run" / "unit_graph.json").read_text(encoding="utf-8"))
    assert saved["features_extracted"] is False

    for body, code in (({"dataset": 1}, HTTPStatus.BAD_REQUEST), ({"dataset": {"rules": {}}}, HTTPStatus.UNPROCESSABLE_ENTITY), ({"dataset": dataset(), "params": {"tau": "high"}}, HTTPStatus.BAD_REQUEST)):
        with pytest.raises(HTTPError) as error:
            urlopen(api(base_url, "build-graph", body), timeout=5)
        assert error.value.code == code, body


def test_compute_endpoint_levels_and_errors(base_url: str) -> None:
    with urlopen(api(base_url, "compute", {"dataset": dataset()}), timeout=5) as response:
        reply = json.loads(response.read())
    assert reply["level"] == 0 and reply["result"] is None

    document = extract_into_folder(base_url)["result"]["unit_graph"]
    with urlopen(api(base_url, "compute", {"dataset": {**dataset(), "unit_graph": document}, "params": {"tau": 0.5}}), timeout=5) as response:
        reply = json.loads(response.read())
    assert reply["level"] == 1
    assert reply["result"]["params"]["tau"] == 0.5
    assert reply["result"]["nodes"]
    assert set(reply["result"]["alone"]["R_L0011_01"]) == {"p", "g", "noLLM"}
    assert reply["result"]["rules"][0]["id"] == "R_L0010_01"

    with pytest.raises(HTTPError) as invalid:
        urlopen(api(base_url, "compute", {"dataset": {**dataset(), "relations": {"relations": [{"type": "sequential", "from": "R_L0010_01", "to": "R_L9999_01"}]}}}), timeout=5)
    assert invalid.value.code == HTTPStatus.UNPROCESSABLE_ENTITY
    assert json.loads(invalid.value.read())["findings"]
    for body, code in (({"dataset": 1}, 400), ({"dataset": dataset(), "params": {"k": "x"}}, 400), ({"dataset": dataset(), "edits": []}, 400)):
        with pytest.raises(HTTPError) as error:
            urlopen(api(base_url, "compute", body), timeout=5)
        assert error.value.code == code, body


def put(base: str, folder: str, body: dict[str, object]) -> Request:
    return api(base, f"rulesets/{folder}/result", body, method="PUT")


def save_body(**changes: object) -> dict[str, object]:
    return {"params": {"tau": 0.7}, "edits": {}, "rule_ids": ["R_L0010_01", "R_L0011_01"], **changes}


def test_save_recomputes_from_disk_and_backs_up_the_old_files(base_url: str, rulesets) -> None:
    with urlopen(f"{base_url}/api/node-construction/rulesets", timeout=5) as listed:
        assert json.loads(listed.read()) == {"rulesets": ["demo_run"]}
    folder = rulesets / "demo_run"

    with pytest.raises(HTTPError) as early:  # nothing extracted yet
        urlopen(put(base_url, "demo_run", save_body()), timeout=5)
    assert early.value.code == HTTPStatus.CONFLICT

    extract_into_folder(base_url)
    with urlopen(put(base_url, "demo_run", save_body()), timeout=5) as first:
        reply = json.loads(first.read())
    assert (reply["saved"], reply["backed_up"]) == (["unit_graph.json", "node.json", "params.json"], ["unit_graph.json.bak"])
    assert reply["params"]["tau"] == 0.7 and reply["node_json"]["nodes"] and reply["unit_graph"]["units"]
    assert json.loads((folder / "params.json").read_text(encoding="utf-8"))["tau"] == 0.7
    assert json.loads((folder / "node.json").read_text(encoding="utf-8"))["nodes"]

    edited = save_body(edits={"R_L0011_01": {"llm_required": False}})
    with urlopen(put(base_url, "demo_run", edited), timeout=5) as second:
        assert "node.json.bak" in json.loads(second.read())["backed_up"]
    units = json.loads((folder / "unit_graph.json").read_text(encoding="utf-8"))["units"]
    assert units[1]["llm_required"] is False
    assert units[1]["features"]["llm_required"] == 0
    assert not list(folder.glob(".*.tmp"))


def test_save_rejects_unsafe_or_mismatched_requests(base_url: str, rulesets) -> None:
    extract_into_folder(base_url)
    cases = (
        ("demo_run", save_body(rule_ids=["R_L0010_01"]), HTTPStatus.CONFLICT),
        ("demo_run", save_body(rule_ids="all"), HTTPStatus.BAD_REQUEST),
        ("demo_run", save_body(params={"tau": "high"}), HTTPStatus.BAD_REQUEST),
        ("demo_run", save_body(edits=[]), HTTPStatus.BAD_REQUEST),
        ("not_a_ruleset", save_body(), HTTPStatus.NOT_FOUND),
        ("..", save_body(), HTTPStatus.BAD_REQUEST),
        (".hidden", save_body(), HTTPStatus.BAD_REQUEST),
        ("%2e%2e%2fetc", save_body(), HTTPStatus.NOT_FOUND),
    )
    for folder, body, code in cases:
        with pytest.raises(HTTPError) as error:
            urlopen(put(base_url, folder, body), timeout=5)
        assert error.value.code == code, folder
    assert not (rulesets / "demo_run" / "node.json").exists()

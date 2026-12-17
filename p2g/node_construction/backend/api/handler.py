"""The rule2node request handler: routes, static asset serving, and request/response framing (standard library only)."""

from __future__ import annotations

import json
import mimetypes
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from typing import Any, Callable
from urllib.parse import unquote, urlsplit

from construction.run import ParamsError, clean_params, result_of
from construction.unit_graph_file import build_document
from llm.aws_errors import AWSInvocationError
from llm.features import PROMPT_VERSION, FeatureError
from llm.jobs import FeatureJobs
from ruleset.folder import FOLDER_NAME, list_rulesets
from ruleset.resume import build_from_ruleset, compute_from_files
from ruleset.save import StorageError, save_result, save_unit_graph
from ruleset.validate import ValidationFailed, check_dataset

STATIC_ROOT = Path(__file__).resolve().parents[2] / "frontend"
STATIC_PREFIX = "/rule2node/"
FEATURES_ROUTE = "/api/node-construction/features"
COMPUTE_ROUTE = "/api/node-construction/compute"
BUILD_GRAPH_ROUTE = "/api/node-construction/build-graph"
RULESETS_ROUTE = "/api/node-construction/rulesets"
MAX_REQUEST_BYTES = 18_000_000

ModelFactory = Callable[[str | None], Any]


class APIError(ValueError):
    def __init__(self, message: str, status: HTTPStatus) -> None:
        super().__init__(message)
        self.status = status


class Rule2NodeHandler(BaseHTTPRequestHandler):
    jobs: FeatureJobs
    model_factory: ModelFactory
    rulesets_root: Path
    model_name: str

    def generator(self, requested: str | None) -> dict[str, Any]:
        return {"model": requested or self.model_name, "prompt_version": PROMPT_VERSION}

    def do_GET(self) -> None:
        path = urlsplit(self.path).path
        try:
            if path in {"/", STATIC_PREFIX.rstrip("/")}:
                self._redirect(STATIC_PREFIX)
            elif path.startswith(STATIC_PREFIX):
                self._send_static(path[len(STATIC_PREFIX) :])
            elif path == RULESETS_ROUTE:
                self._send_json({"rulesets": list_rulesets(self.rulesets_root)})
            elif path.startswith(FEATURES_ROUTE + "/"):
                job = self.jobs.get(path[len(FEATURES_ROUTE) + 1 :])
                if job is None:
                    raise APIError("Feature job not found.", HTTPStatus.NOT_FOUND)
                self._send_json(job)
            else:
                raise APIError("Route not found.", HTTPStatus.NOT_FOUND)
        except APIError as error:
            self._send_json({"error": str(error)}, error.status)

    def do_POST(self) -> None:
        path = urlsplit(self.path).path
        try:
            if path not in {FEATURES_ROUTE, COMPUTE_ROUTE, BUILD_GRAPH_ROUTE}:
                raise APIError("Route not found.", HTTPStatus.NOT_FOUND)
            payload = self._read_json()
            dataset = payload.get("dataset")
            if not isinstance(dataset, dict):
                raise APIError("dataset must be an object with the ruleset files.", HTTPStatus.BAD_REQUEST)
            if path == COMPUTE_ROUTE:
                self._compute(dataset, payload)
            elif path == BUILD_GRAPH_ROUTE:
                self._build_graph(dataset, payload)
            else:
                self._start_extraction(dataset, payload)
        except APIError as error:
            self._send_json({"error": str(error)}, error.status)
        except (json.JSONDecodeError, UnicodeDecodeError):
            self._send_json({"error": "Request body must be valid JSON."}, HTTPStatus.BAD_REQUEST)
        except Exception as error:
            self._send_json({"error": f"Server error ({type(error).__name__})."}, HTTPStatus.INTERNAL_SERVER_ERROR)

    def _compute(self, dataset: dict[str, Any], payload: dict[str, Any]) -> None:
        """Steps 1-5 from the ruleset and the unit_graph.json it carries. Level 0 means the extraction (LLM) has to run first."""

        edits = payload.get("edits")
        if edits is not None and not isinstance(edits, dict):
            raise APIError("edits must be an object.", HTTPStatus.BAD_REQUEST)
        try:
            outcome = compute_from_files(dataset, payload.get("params"), edits, payload.get("use_saved_partition") is True)
        except ValidationFailed as error:
            self._send_json({"error": str(error), "findings": error.findings}, HTTPStatus.UNPROCESSABLE_ENTITY)
        except ParamsError as error:
            raise APIError(str(error), HTTPStatus.BAD_REQUEST) from error
        else:
            self._send_json({"level": outcome.level, "findings": outcome.findings, "result": outcome.result})

    def _store_for(self, dataset: dict[str, Any], folder: str | None) -> Callable[[dict[str, Any]], list[str]] | None:
        """unit_graph.json is only written when `folder` is one of the backend's known rulesets (never an arbitrary path)."""

        if not folder or not FOLDER_NAME.match(folder) or folder not in list_rulesets(self.rulesets_root):
            return None
        rule_ids = [rule.get("rule_id") for rule in (dataset.get("rules") or {}).get("rules", [])]
        root = self.rulesets_root

        def store(document: dict[str, Any]) -> list[str]:
            return save_unit_graph(root, folder, rule_ids, document)

        return store

    def _build_graph(self, dataset: dict[str, Any], payload: dict[str, Any]) -> None:
        """Steps 1-5 from the ruleset alone (no LLM, stub step 2.1 fields): a fast preview to show before the LLM runs."""

        folder = payload.get("folder")
        if folder is not None and not isinstance(folder, str):
            raise APIError("folder must be a string.", HTTPStatus.BAD_REQUEST)
        try:
            findings = check_dataset(dataset)
            clean_params(payload.get("params"))
            done = build_from_ruleset(dataset, payload.get("params"))
        except ValidationFailed as error:
            self._send_json({"error": str(error), "findings": error.findings}, HTTPStatus.UNPROCESSABLE_ENTITY)
            return
        except ParamsError as error:
            raise APIError(str(error), HTTPStatus.BAD_REQUEST) from error
        result = result_of(done)
        document = build_document(done.graph, done.fields, done.scorer.features, self.generator(None), features_extracted=False)
        result["unit_graph"] = document
        result["features_extracted"] = False
        written: list[str] = []
        store = self._store_for(dataset, folder)
        if store is not None:
            try:
                written = store(document)
            except Exception as error:  # the preview is still useful even if it cannot be written to disk
                findings = [*findings, {"level": "warn", "text": f"unit_graph.json was not written: {error}"}]
        self._send_json({"findings": findings, "result": result, "written": written})

    def _start_extraction(self, dataset: dict[str, Any], payload: dict[str, Any]) -> None:
        model_id = payload.get("model")
        folder = payload.get("folder")
        if model_id is not None and not isinstance(model_id, str):
            raise APIError("model must be a string.", HTTPStatus.BAD_REQUEST)
        if folder is not None and not isinstance(folder, str):
            raise APIError("folder must be a string.", HTTPStatus.BAD_REQUEST)
        try:
            check_dataset(dataset)
            clean_params(payload.get("params"))
        except ValidationFailed as error:
            self._send_json({"error": str(error), "findings": error.findings}, HTTPStatus.UNPROCESSABLE_ENTITY)
            return
        except ParamsError as error:
            raise APIError(str(error), HTTPStatus.BAD_REQUEST) from error
        try:
            model = self.model_factory((model_id or "").strip() or None)
        except Exception as error:
            detail = str(error) if isinstance(error, AWSInvocationError) else f"{type(error).__name__}: {error}"
            raise APIError(f"Cannot create the model: {detail}", HTTPStatus.BAD_GATEWAY) from error
        store = self._store_for(dataset, folder)
        try:
            job = self.jobs.start(dataset, model, payload.get("params"), self.generator(model_id), store)
        except (FeatureError, ParamsError) as error:
            raise APIError(str(error), HTTPStatus.BAD_REQUEST) from error
        self._send_json(job, HTTPStatus.ACCEPTED)

    def do_PUT(self) -> None:
        parts = unquote(urlsplit(self.path).path).split("/")
        try:
            prefix = RULESETS_ROUTE.split("/")
            if len(parts) != len(prefix) + 2 or parts[: len(prefix)] != prefix or parts[-1] != "result":
                raise APIError("Route not found.", HTTPStatus.NOT_FOUND)
            self._send_json(save_result(self.rulesets_root, parts[len(prefix)], self._read_json()))
        except (APIError, StorageError) as error:
            self._send_json({"error": str(error)}, error.status)
        except (json.JSONDecodeError, UnicodeDecodeError):
            self._send_json({"error": "Request body must be valid JSON."}, HTTPStatus.BAD_REQUEST)
        except OSError as error:
            self._send_json({"error": f"Cannot write the files: {error.strerror or type(error).__name__}."}, HTTPStatus.INTERNAL_SERVER_ERROR)
        except Exception as error:
            self._send_json({"error": f"Server error ({type(error).__name__})."}, HTTPStatus.INTERNAL_SERVER_ERROR)

    def _read_json(self) -> dict[str, Any]:
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError as error:
            raise APIError("Content-Length must be an integer.", HTTPStatus.BAD_REQUEST) from error
        if length <= 0 or length > MAX_REQUEST_BYTES:
            raise APIError("Request body is empty or too large.", HTTPStatus.REQUEST_ENTITY_TOO_LARGE)
        payload = json.loads(self.rfile.read(length).decode("utf-8"))
        if not isinstance(payload, dict):
            raise APIError("Request body must be a JSON object.", HTTPStatus.BAD_REQUEST)
        return payload

    def _send_static(self, request_path: str) -> None:
        candidate = (STATIC_ROOT / (unquote(request_path).lstrip("/") or "index.html")).resolve()
        try:
            candidate.relative_to(STATIC_ROOT)
        except ValueError as error:
            raise APIError("Static path is invalid.", HTTPStatus.BAD_REQUEST) from error
        if not candidate.is_file():
            raise APIError("Asset not found in node_construction/frontend.", HTTPStatus.NOT_FOUND)
        content_type = mimetypes.guess_type(candidate.name)[0] or "application/octet-stream"
        if content_type.startswith("text/") or content_type in {"application/javascript", "application/json"}:
            content_type += "; charset=utf-8"
        content = candidate.read_bytes()
        self.send_response(HTTPStatus.OK)
        self._security_headers()
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    def _send_json(self, document: dict[str, Any], status: HTTPStatus = HTTPStatus.OK) -> None:
        content = json.dumps(document, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self._security_headers()
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    def _redirect(self, location: str) -> None:
        self.send_response(HTTPStatus.MOVED_PERMANENTLY)
        self.send_header("Location", location)
        self.end_headers()

    def _security_headers(self) -> None:
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; style-src 'self' 'unsafe-inline'; script-src 'self'; img-src 'self' data:; "
            "font-src 'self'; connect-src 'self'; frame-ancestors 'self'",
        )

    def log_message(self, format_text: str, *arguments: Any) -> None:
        print(f"[{self.log_date_time_string()}] {format_text % arguments}")

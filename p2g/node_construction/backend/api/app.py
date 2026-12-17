"""The rule2node server: defaults, `create_server`, and the CLI entry point (`main`)."""

from __future__ import annotations

import argparse
from http.server import ThreadingHTTPServer
from pathlib import Path
from typing import Any

from api.handler import ModelFactory, Rule2NodeHandler
from llm.jobs import FeatureJobs

DEFAULT_RULESETS_ROOT = Path(__file__).resolve().parents[2] / "data"
DEFAULT_PORT = 8767


def create_server(
    host: str, port: int, model_factory: ModelFactory, rulesets_root: Path = DEFAULT_RULESETS_ROOT, model_name: str = "unknown"
) -> ThreadingHTTPServer:
    """`model_factory(model_id_or_None)` returns the chat model for one extraction job; `rulesets_root` bounds where results are saved."""

    attributes = {"jobs": FeatureJobs(), "model_factory": staticmethod(model_factory), "rulesets_root": Path(rulesets_root), "model_name": model_name}
    handler = type("Handler", (Rule2NodeHandler,), attributes)
    return ThreadingHTTPServer((host, port), handler)


def main() -> None:
    from llm.aws_settings import DEFAULT_CONFIG, AWSConfigurationError, load_settings
    from llm.bedrock import build_model, probe_credentials

    parser = argparse.ArgumentParser(description="Serve the rule2node app and its feature-extraction API (standard library only).")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--aws-config", type=Path, default=DEFAULT_CONFIG, help="AWS and model settings (TOML)")
    parser.add_argument("--model-id", help="overrides [model] model_id")
    parser.add_argument("--region", help="overrides the region in [aws]")
    parser.add_argument("--rulesets-root", type=Path, default=DEFAULT_RULESETS_ROOT, help="folder whose ruleset sub-folders may be saved to")
    args = parser.parse_args()

    try:
        settings = load_settings(args.aws_config).with_overrides(args.model_id, args.region)
    except AWSConfigurationError as error:
        raise SystemExit(str(error)) from error

    def factory(requested: str | None) -> Any:
        return build_model(settings.with_overrides(model_id=requested))

    print(f"AWS settings ({args.aws_config}): {settings.diagnostics()}")
    print(probe_credentials(settings))  # informational: a login made after startup is picked up per job

    server = create_server(args.host, args.port, factory, args.rulesets_root.resolve(), settings.model.model_id)
    print(f"rule2node: http://{args.host}:{server.server_address[1]}/ (Ctrl+C to stop)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()

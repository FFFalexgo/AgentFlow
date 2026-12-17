"""Bedrock Converse sender: forced tool use and no SDK retries."""

import dataclasses
import json

from ..schemas.kg_extraction.protocol import Reply, Request


TOOL_NAME = "submit"


def _as_object(value: object) -> dict | None:
    """The value as a JSON object, decoding JSON text; None for anything else."""
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except json.JSONDecodeError:
            return None
    return value if isinstance(value, dict) else None


class BedrockSender:
    """Send each request as one Bedrock Converse call and return the tool input as JSON.

    Cost is computed from reported usage only when both prices are given.
    """

    def __init__(
        self, *, model_id: str, max_tokens: int,
        input_usd_per_mtok: float | None = None, output_usd_per_mtok: float | None = None,
        reasoning_effort: str | None = None, read_timeout: int | None = None,
    ):
        from provider.aws_service.bedrock import create_bedrock_client
        from provider.aws_service.settings import load_aws_settings

        # Automatic retries could bill a call twice without it being recorded.
        settings = dataclasses.replace(load_aws_settings(), max_attempts=1)
        if read_timeout is not None:
            settings = dataclasses.replace(settings, read_timeout=read_timeout)
        self.client = create_bedrock_client(settings)
        self.model_id = model_id
        self.max_tokens = max_tokens
        self.input_usd_per_mtok = input_usd_per_mtok
        self.output_usd_per_mtok = output_usd_per_mtok
        self.reasoning_effort = reasoning_effort

    def __call__(self, request: Request) -> Reply:
        context = request.model_dump_json(exclude={"instructions", "response_schema"})
        arguments: dict[str, object] = {
            "modelId": self.model_id,
            "system": [{"text": request.instructions}],
            "messages": [{"role": "user", "content": [{"text": context}]}],
            "toolConfig": {
                "tools": [{"toolSpec": {
                    "name": TOOL_NAME,
                    "description": f"Submit the {request.phase} response",
                    "inputSchema": {"json": request.response_schema},
                }}],
                "toolChoice": {"tool": {"name": TOOL_NAME}},
            },
            "inferenceConfig": {"maxTokens": self.max_tokens},
        }
        if self.reasoning_effort:
            arguments["additionalModelRequestFields"] = {"output_config": {"effort": self.reasoning_effort}}
        response = self.client.converse(**arguments)
        usage = response.get("usage", {})
        input_tokens, output_tokens = usage.get("inputTokens"), usage.get("outputTokens")
        cost = None
        if None not in (input_tokens, output_tokens, self.input_usd_per_mtok, self.output_usd_per_mtok):
            cost = (input_tokens * self.input_usd_per_mtok + output_tokens * self.output_usd_per_mtok) / 1_000_000
        tool_input = next(
            (block["toolUse"]["input"] for block in response["output"]["message"]["content"]
             if "toolUse" in block and block["toolUse"]["name"] == TOOL_NAME),
            None,
        )
        stop_reason = response.get("stopReason")
        # Claude sometimes nests the whole tool input under template placeholder keys such as
        # "$PARAMETER_NAME" or {"$FUNCTION_NAME", "$PARAMETER_NAME", "$PARAMETER_VALUE"}, as an
        # object or as JSON text. When no key is a schema field and exactly one value is an
        # object (or JSON text of one), that object is the input.
        properties = request.response_schema.get("properties")
        if isinstance(tool_input, dict) and isinstance(properties, dict) and not set(tool_input) & set(properties):
            wrapped = [value for value in map(_as_object, tool_input.values()) if value is not None]
            if len(wrapped) == 1:
                tool_input = wrapped[0]
        error = None
        if stop_reason != "tool_use" or tool_input is None:
            error = f"Model stopped with {stop_reason!r} without a complete tool input"
        return Reply(
            text="" if error else json.dumps(tool_input), input_tokens=input_tokens,
            output_tokens=output_tokens, cost_usd=cost, error=error,
        )

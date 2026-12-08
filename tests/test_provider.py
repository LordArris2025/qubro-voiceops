# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 Hasrizal Husin
"""OpenAICompatProvider against a fake OpenAI-style SSE server (no network)."""
import json

import httpx
import pytest
from fastapi import FastAPI
from fastapi.responses import JSONResponse, StreamingResponse

from app.llm_base import Done, MalformedToolCall, ProviderError, Started, Token, ToolCall
from app.llm_openai import OpenAICompatProvider


def chunk(delta: dict, finish=None) -> str:
    return "data: " + json.dumps({"id": "x", "object": "chat.completion.chunk", "created": 0, "model": "m",
                                  "choices": [{"index": 0, "delta": delta, "finish_reason": finish}]}) + "\n\n"


def server(mode: str) -> FastAPI:
    app = FastAPI()

    @app.post("/v1/chat/completions")
    async def completions(body: dict):
        assert body["stream"] is True and body["tools"][0]["function"]["name"] == "record_details"
        if mode == "500":
            return JSONResponse({"error": {"message": "boom"}}, status_code=500)

        async def gen():
            if mode == "text":
                for t in ["Which ", "site", "?"]:
                    yield chunk({"content": t})
            elif mode == "tool":  # arguments split over several chunks, like real servers do
                yield chunk({"tool_calls": [{"index": 0, "id": "c1", "type": "function",
                                             "function": {"name": "record_details", "arguments": '{"zone": "bloc'}}]})
                yield chunk({"tool_calls": [{"index": 0, "function": {"arguments": 'k_b"}'}}]})
            elif mode == "badjson":
                yield chunk({"tool_calls": [{"index": 0, "id": "c1", "type": "function",
                                             "function": {"name": "record_details", "arguments": '{"zone": '}}]})
            yield chunk({}, "stop")  # mode "empty" sends nothing else
            yield "data: [DONE]\n\n"
        return StreamingResponse(gen(), media_type="text/event-stream")
    return app


def provider(mode: str) -> OpenAICompatProvider:
    client = httpx.AsyncClient(transport=httpx.ASGITransport(app=server(mode)), base_url="http://fake")
    return OpenAICompatProvider(name="local", base_url="http://fake/v1", api_key="k", model="m", http_client=client)


async def collect(p):
    return [ev async for ev in p.stream([{"role": "user", "content": "hi"}],
                                        __import__("app.tools", fromlist=["x"]).LLM_TOOL_SPECS, {})]


async def test_streams_tokens():
    evs = await collect(provider("text"))
    assert isinstance(evs[0], Started) and isinstance(evs[-1], Done)
    assert "".join(e.text for e in evs if isinstance(e, Token)) == "Which site?"


async def test_assembles_split_tool_call():
    evs = await collect(provider("tool"))
    assert ToolCall("record_details", {"zone": "block_b"}) in evs


async def test_bad_json_arguments_are_malformed():
    with pytest.raises(MalformedToolCall):
        await collect(provider("badjson"))


async def test_http_500_is_provider_error_with_status():
    with pytest.raises(ProviderError) as ei:
        await collect(provider("500"))
    assert ei.value.status == 500


async def test_empty_reply_triggers_failover():
    with pytest.raises(ProviderError) as ei:
        await collect(provider("empty"))
    assert ei.value.kind == "empty"

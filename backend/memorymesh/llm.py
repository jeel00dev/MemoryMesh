"""Client for a local, OpenAI-compatible model server (llama.cpp's llama-server).

MemoryMesh only asks the model for JSON that matches a schema; the server turns
the schema into a grammar, so the output is valid by construction. No data
leaves the machine.
"""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any, Protocol

DEFAULT_URL = "http://127.0.0.1:8088/v1"
DEFAULT_MODEL = "qwen3.5-4b-iq4_xs"


class LLMError(RuntimeError):
    pass


@dataclass
class Completion:
    data: Any
    model: str
    prompt_tokens: int
    completion_tokens: int
    cached_tokens: int  # prompt tokens reused from the server's prefix cache
    latency_ms: float


class JsonModel(Protocol):
    model: str

    def complete_json(self, system: str, user: str, schema: dict[str, Any], max_tokens: int = ...) -> Completion: ...


class LocalLLM:
    def __init__(self, base_url: str | None = None, model: str | None = None, timeout: float = 600):
        self.base_url = (base_url or os.environ.get("MEMORYMESH_LLM_URL", DEFAULT_URL)).rstrip("/")
        self.model = model or os.environ.get("MEMORYMESH_LLM_MODEL", DEFAULT_MODEL)
        self.timeout = timeout

    def available(self) -> bool:
        try:
            with urllib.request.urlopen(self.base_url.removesuffix("/v1") + "/health", timeout=3) as resp:
                return resp.status == 200
        except (urllib.error.URLError, OSError):
            return False

    def complete_json(self, system: str, user: str, schema: dict[str, Any], max_tokens: int = 700) -> Completion:
        body = {
            "model": self.model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "temperature": 0,
            "max_tokens": max_tokens,
            "response_format": {"type": "json_schema", "json_schema": {"name": "facts", "strict": True, "schema": schema}},
            "chat_template_kwargs": {"enable_thinking": False},
            "cache_prompt": True,
        }
        request = urllib.request.Request(
            self.base_url + "/chat/completions", data=json.dumps(body).encode(),
            headers={"Content-Type": "application/json"},
        )
        began = time.perf_counter()
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                payload = json.loads(response.read())
        except urllib.error.HTTPError as exc:
            raise LLMError(f"model server error {exc.code}: {exc.read()[:500]!r}") from exc
        except (urllib.error.URLError, OSError) as exc:
            raise LLMError(
                f"local model server not reachable at {self.base_url} ({exc}); start it with scripts/llm-server.sh"
            ) from exc
        latency = (time.perf_counter() - began) * 1000
        choice = payload["choices"][0]
        if choice.get("finish_reason") == "length":
            raise LLMError("the model's answer was cut off at max_tokens")
        try:
            data = json.loads(choice["message"]["content"])
        except (json.JSONDecodeError, TypeError) as exc:
            raise LLMError(f"model returned invalid JSON: {choice['message'].get('content')!r:.300}") from exc
        usage = payload.get("usage") or {}
        timings = payload.get("timings") or {}
        return Completion(
            data=data,
            model=self.model,
            prompt_tokens=int(usage.get("prompt_tokens", 0)),
            completion_tokens=int(usage.get("completion_tokens", 0)),
            cached_tokens=int(timings.get("cache_n", 0)),
            latency_ms=latency,
        )

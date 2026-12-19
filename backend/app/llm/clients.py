"""LLM clients behind one interface so SAR drafting runs live, recorded, or fully offline.

* ``AnthropicClient`` - the official SDK (streaming, adaptive thinking, explicit effort, prompt
  caching, server-side refusal fallbacks).
* ``ReplayClient``   - serves recorded responses; zero network, zero cost. Used by CI and the
  public demo.
* ``RecordingClient`` - live calls that also write replay fixtures.
* ``ScriptedClient`` - canned responses for unit tests.

Requests and responses are plain dicts (the wire format), which keeps fixtures human-readable and
lets callers pass assistant content back unchanged.

Replay keys hash the prompt version, the user's text turns and any tool calls. Callers keep request
text deterministic (no generated ids or wall-clock times) so recorded responses replay after a re-seed.
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any, Protocol

import structlog

log = structlog.get_logger("llm")

FALLBACK_BETA = "server-side-fallback-2026-07-01"


class LLMError(RuntimeError):
    pass


class ReplayMissError(LLMError):
    def __init__(self, key: str) -> None:
        super().__init__(f"No recorded response for this conversation (replay key {key[:12]}).")
        self.key = key


class LLMClient(Protocol):
    mode: str

    async def create(self, request: dict[str, Any]) -> dict[str, Any]: ...


def _norm_text(s: str) -> str:
    return re.sub(r"\s+", " ", s.strip().lower())


def trajectory_key(request: dict[str, Any], prompt_version: str) -> str:
    parts: list[Any] = [prompt_version]
    for msg in request["messages"]:
        content = msg["content"]
        if isinstance(content, str):
            parts.append([msg["role"], _norm_text(content)])
            continue
        for block in content:
            if block.get("type") == "text" and msg["role"] == "user":
                parts.append(["user", _norm_text(block["text"])])
            elif block.get("type") == "tool_use":
                parts.append(["tool", block["name"], block.get("input", {})])
    blob = json.dumps(parts, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(blob.encode()).hexdigest()


class AnthropicClient:
    mode = "live"

    def __init__(self, model: str, effort: str, max_tokens: int, timeout_s: float = 120.0) -> None:
        import anthropic  # imported lazily so replay/test modes need no credentials

        # zero-arg client resolves ANTHROPIC_API_KEY or an `ant auth login` profile
        self._client = anthropic.AsyncAnthropic(timeout=timeout_s, max_retries=2)
        self.model = model
        self.effort = effort
        self.max_tokens = max_tokens

    async def create(self, request: dict[str, Any]) -> dict[str, Any]:
        request = {k: v for k, v in request.items() if not k.startswith("_")}  # "_label" etc. are local metadata
        params = {
            "model": self.model,
            "max_tokens": self.max_tokens,
            "thinking": {"type": "adaptive"},
            "cache_control": {"type": "ephemeral"},  # the system prompt prefix is frozen, so it caches
            "betas": [FALLBACK_BETA],
            "fallbacks": "default",
            **request,
            # merged, so a request's structured-output format keeps the configured effort
            "output_config": {"effort": self.effort, **request.get("output_config", {})},
        }
        async with self._client.beta.messages.stream(**params) as stream:
            message = await stream.get_final_message()
        data: dict[str, Any] = message.to_dict()
        log.info(
            "llm_call",
            model=data.get("model"),
            stop_reason=data.get("stop_reason"),
            request_id=getattr(message, "_request_id", None),
            usage=data.get("usage"),
        )
        return data


class ReplayClient:
    mode = "replay"

    def __init__(self, fixtures_dir: Path, prompt_version: str) -> None:
        self.dir = fixtures_dir
        self.prompt_version = prompt_version

    def path_for(self, key: str) -> Path:
        return self.dir / f"{key}.json"

    async def create(self, request: dict[str, Any]) -> dict[str, Any]:
        key = trajectory_key(request, self.prompt_version)
        path = self.path_for(key)
        if not path.exists():
            raise ReplayMissError(key)
        response: dict[str, Any] = json.loads(path.read_text())["response"]
        return response


class RecordingClient:
    mode = "record"

    def __init__(self, live: AnthropicClient, replay: ReplayClient) -> None:
        self.live = live
        self.replay = replay

    async def create(self, request: dict[str, Any]) -> dict[str, Any]:
        response = await self.live.create(request)
        key = trajectory_key(request, self.replay.prompt_version)
        self.replay.dir.mkdir(parents=True, exist_ok=True)
        first_user = next((m["content"] for m in request["messages"] if isinstance(m["content"], str)), "")
        label = request.get("_label") or first_user[:120]
        self.replay.path_for(key).write_text(
            json.dumps({"key": key, "label": label, "response": response}, indent=1, sort_keys=True, default=str)
        )
        return response


class ScriptedClient:
    """Returns pre-baked responses in order; records the requests it saw."""

    mode = "scripted"

    def __init__(self, responses: list[dict[str, Any]]) -> None:
        self.responses = list(responses)
        self.requests: list[dict[str, Any]] = []

    async def create(self, request: dict[str, Any]) -> dict[str, Any]:
        self.requests.append(json.loads(json.dumps(request, default=str)))
        if not self.responses:
            raise LLMError("ScriptedClient exhausted")
        return self.responses.pop(0)


def build_client(
    mode: str, *, model: str, effort: str, max_tokens: int, fixtures_dir: Path, prompt_version: str
) -> LLMClient:
    replay = ReplayClient(fixtures_dir, prompt_version)
    if mode == "replay":
        return replay
    live = AnthropicClient(model, effort, max_tokens)
    return RecordingClient(live, replay) if mode == "record" else live

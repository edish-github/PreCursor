"""Calls to hosted models. Every request and reply is stored, and nothing is ever asked twice.

A request is identified by the SHA-256 of its canonical form, so the same prompt, model and
settings always find the stored reply. The replay client only reads stored replies.
"""

from __future__ import annotations

import hashlib
import json
import os
import threading
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol

import httpx

from precursor.config import ROOT, Config

GOOGLE = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
GROQ = "https://api.groq.com/openai/v1/chat/completions"


class ModelError(Exception):
    """The provider failed in a way that may pass: overloaded, timed out, or a server error."""


class QuotaError(ModelError):
    """The provider refused because a limit was reached."""

    def __init__(self, detail: str, *, daily: bool, retry_after: float) -> None:
        super().__init__(detail)
        self.daily = daily
        self.retry_after = retry_after


class MissingReplyError(LookupError):
    """Replay needed a reply that was never stored."""


@dataclass(frozen=True)
class Request:
    model: str
    prompt_version: str
    system: str
    user: str
    schema: dict[str, Any]
    max_output_tokens: int
    thinking: str | None = None

    @property
    def id(self) -> str:
        canonical = json.dumps(self.__dict__, sort_keys=True, ensure_ascii=False)
        return hashlib.sha256(canonical.encode()).hexdigest()


@dataclass(frozen=True)
class Reply:
    artifact_id: str
    model: str
    model_version: str | None
    text: str
    finish: str | None
    input_tokens: int
    output_tokens: int


class ArtifactStore:
    def __init__(self, root: Path) -> None:
        self.root = root

    def path(self, artifact_id: str) -> Path:
        return self.root / artifact_id[:2] / f"{artifact_id}.json"

    def get(self, artifact_id: str) -> dict[str, Any] | None:
        path = self.path(artifact_id)
        return json.loads(path.read_text()) if path.exists() else None

    def reply(self, request: Request) -> Reply | None:
        record = self.get(request.id)
        return parse_reply(record) if record else None

    def put(self, request: Request, response: dict[str, Any], seconds: float) -> dict[str, Any]:
        record = {
            "artifact_id": request.id,
            "request": request.__dict__,
            "response": response,
            "received_at": datetime.now(UTC).isoformat(timespec="seconds"),
            "seconds": round(seconds, 2),
        }
        path = self.path(request.id)
        path.parent.mkdir(parents=True, exist_ok=True)
        partial = path.with_suffix(f".{threading.get_ident()}.partial")
        partial.write_text(json.dumps(record, ensure_ascii=False, sort_keys=True))
        partial.replace(path)
        return record


class ModelClient(Protocol):
    def stored(self, request: Request) -> Reply | None: ...

    def complete(self, request: Request) -> Reply: ...


class ReplayClient:
    """Reads stored replies only. Used for rebuilding results and for tests."""

    def __init__(self, store: ArtifactStore) -> None:
        self.store = store

    def stored(self, request: Request) -> Reply | None:
        return self.store.reply(request)

    def complete(self, request: Request) -> Reply:
        if reply := self.stored(request):
            return reply
        raise MissingReplyError(f"no stored reply for {request.model} request {request.id[:12]}")


class HostedClient:
    """Asks Google or Groq, unless the reply is already stored."""

    def __init__(self, store: ArtifactStore, timeout: float) -> None:
        self.store = store
        self.keys = load_keys()
        self.http = httpx.Client(timeout=timeout)

    def stored(self, request: Request) -> Reply | None:
        return self.store.reply(request)

    def complete(self, request: Request) -> Reply:
        if reply := self.stored(request):
            return reply
        started = time.monotonic()
        response = self._send(request)
        return parse_reply(self.store.put(request, response, time.monotonic() - started))

    def _send(self, request: Request) -> dict[str, Any]:
        google = is_google(request.model)
        name = "GEMINI_API_KEY" if google else "GROQ_API_KEY"
        if name not in self.keys:
            raise RuntimeError(f"{name} is not set in .env")
        url = GOOGLE.format(model=request.model) if google else GROQ
        auth = (
            {"x-goog-api-key": self.keys[name]}
            if google
            else {"Authorization": f"Bearer {self.keys[name]}"}
        )
        body = google_body(request) if google else groq_body(request)
        try:
            response = self.http.post(url, json=body, headers=auth)
        except httpx.HTTPError as error:
            raise ModelError(type(error).__name__) from None
        if response.status_code == 429:
            raise quota_error(response)
        if response.status_code >= 500:
            raise ModelError(f"HTTP {response.status_code}")
        if response.status_code >= 400:
            raise RuntimeError(f"{request.model} rejected the request: {response.text[:500]}")
        result: dict[str, Any] = response.json()
        return result


def is_google(model: str) -> bool:
    return model.startswith(("gemini-", "gemma-"))


def google_body(request: Request) -> dict[str, Any]:
    generation: dict[str, Any] = {
        "maxOutputTokens": request.max_output_tokens,
        "responseMimeType": "application/json",
        "responseJsonSchema": request.schema,
    }
    if request.thinking:
        generation["thinkingConfig"] = {"thinkingLevel": request.thinking}
    return {
        "systemInstruction": {"parts": [{"text": request.system}]},
        "contents": [{"role": "user", "parts": [{"text": request.user}]}],
        "generationConfig": generation,
    }


def groq_body(request: Request) -> dict[str, Any]:
    return {
        "model": request.model,
        "messages": [
            {"role": "system", "content": request.system},
            {"role": "user", "content": request.user},
        ],
        "max_completion_tokens": request.max_output_tokens,
        "response_format": {
            "type": "json_schema",
            "json_schema": {"name": "reply", "strict": True, "schema": request.schema},
        },
    }


def parse_reply(record: dict[str, Any]) -> Reply:
    response, model = record["response"], record["request"]["model"]
    if is_google(model):
        candidate = (response.get("candidates") or [{}])[0]
        parts = candidate.get("content", {}).get("parts", [])
        usage = response.get("usageMetadata", {})
        return Reply(
            record["artifact_id"],
            model,
            response.get("modelVersion"),
            "".join(p.get("text", "") for p in parts if not p.get("thought")),
            candidate.get("finishReason"),
            usage.get("promptTokenCount", 0),
            usage.get("candidatesTokenCount", 0) + usage.get("thoughtsTokenCount", 0),
        )
    choice, usage = response["choices"][0], response.get("usage", {})
    return Reply(
        record["artifact_id"],
        model,
        response.get("model"),
        choice["message"].get("content") or "",
        choice.get("finish_reason"),
        usage.get("prompt_tokens", 0),
        usage.get("completion_tokens", 0),
    )


def quota_error(response: httpx.Response) -> QuotaError:
    """Read which limit was hit. Google names it in the error details."""
    try:
        error = response.json().get("error", {})
    except ValueError:
        error = {}
    details = error.get("details", []) if isinstance(error, dict) else []
    violations = [v for d in details for v in d.get("violations", [])]
    delays = [d["retryDelay"] for d in details if "retryDelay" in d]
    seconds = float(delays[0].rstrip("s")) if delays else None
    if seconds is None:
        seconds = float(response.headers.get("retry-after", 30))
    limits = ", ".join(f"{v.get('quotaId')}={v.get('quotaValue')}" for v in violations)
    message = str(error.get("message", "")) if isinstance(error, dict) else ""
    daily = "PerDay" in limits or "per day" in message.lower()
    return QuotaError(limits or message[:200] or "HTTP 429", daily=daily, retry_after=seconds)


def load_keys() -> dict[str, str]:
    """Keys from .env, overridden by the environment. Never logged, never stored."""
    keys: dict[str, str] = {}
    path = ROOT / ".env"
    if path.exists():
        for line in path.read_text().splitlines():
            name, found, value = line.partition("=")
            if found and not name.strip().startswith("#") and value.strip():
                keys[name.strip()] = value.strip().strip("\"'")
    names = ("GEMINI_API_KEY", "GROQ_API_KEY")
    return {n: os.environ.get(n) or keys[n] for n in names if os.environ.get(n) or n in keys}


def artifact_store(config: Config) -> ArtifactStore:
    return ArtifactStore(config.data / "artifacts")

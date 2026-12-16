"""What every model adapter shares: messages, the streaming interface, errors."""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from typing import AsyncIterator, Protocol

import httpx

TIMEOUT = httpx.Timeout(connect=15.0, read=120.0, write=30.0, pool=15.0)
USER_AGENT = "opendive"


@dataclass
class Message:
    role: str  # "system", "user" or "assistant"
    content: str


@dataclass
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0


class ModelError(RuntimeError):
    """A provider refused or failed a request. The text never holds a key."""


class ChatModel(Protocol):
    name: str
    usage: Usage

    def stream(self, messages: list[Message], max_tokens: int = 1500) -> AsyncIterator[str]: ...


_KEYISH = re.compile(r"(sk|key|token|bearer)[-_ ]?[A-Za-z0-9_\-]{12,}", re.I)


def scrub(text: str, limit: int = 300) -> str:
    """Provider error text, safe to show: no environment key values, no
    long key-shaped strings, at most `limit` characters."""
    for name, value in os.environ.items():
        if value and len(value) >= 12 and any(w in name for w in ("KEY", "TOKEN", "SECRET")):
            text = text.replace(value, "***")
    text = _KEYISH.sub("***", text)
    return " ".join(text.split())[:limit]


def error_message(status: int, body: bytes) -> str:
    try:
        data = json.loads(body)
        err = data.get("error", data) if isinstance(data, dict) else data
        if isinstance(err, dict):
            err = err.get("message") or err.get("detail") or err
        text = err if isinstance(err, str) else json.dumps(err)
    except ValueError:
        text = body.decode("utf-8", "replace")
    return f"HTTP {status}: {scrub(text)}"


async def sse_events(client: httpx.AsyncClient, url: str, headers: dict, payload: dict) -> AsyncIterator[dict]:
    """POST `payload` and yield each JSON `data:` event of the server-sent
    event stream, until the stream ends or sends [DONE]."""
    async with client.stream("POST", url, headers=headers, json=payload, timeout=TIMEOUT) as resp:
        if resp.status_code >= 400:
            raise ModelError(error_message(resp.status_code, await resp.aread()))
        async for line in resp.aiter_lines():
            if not line.startswith("data:"):
                continue
            data = line[5:].strip()
            if not data:
                continue
            if data == "[DONE]":
                return
            try:
                event = json.loads(data)
            except ValueError:
                continue
            if isinstance(event, dict):
                yield event


@dataclass
class HTTPModel:
    """Base for adapters: holds the model name, key, URL and an HTTP client
    (tests pass their own client with a mock transport)."""

    model: str
    api_key: str | None
    base_url: str
    vendor: str = ""
    client: httpx.AsyncClient | None = None
    usage: Usage = field(default_factory=Usage)

    def __post_init__(self) -> None:
        """Hook for adapters that adjust their URL or model after creation."""

    @property
    def name(self) -> str:
        return f"{self.vendor}:{self.model}"

    def http(self) -> httpx.AsyncClient:
        if self.client is None:
            self.client = httpx.AsyncClient(headers={"user-agent": USER_AGENT})
        return self.client

    def require_key(self, env_hint: str) -> str:
        if not self.api_key:
            raise ModelError(f"no API key for {self.vendor} (set {env_hint})")
        return self.api_key

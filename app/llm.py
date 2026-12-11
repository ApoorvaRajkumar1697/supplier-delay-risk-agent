"""The model client: one small HTTPS client for the Anthropic Messages API, standard library only.

This is the only module that touches the network. It sends a conversation (system text, messages, tool definitions) and returns the
reply as plain data. It never sees raw tables and never computes anything. Errors carry the status and the provider's message, never
a header and never the key. Temporary failures (rate limit, overload, timeout) are retried a small number of times; anything else is
raised as LLMError for the agent to handle (it falls back to the fixed rule and says so).

Environment: ANTHROPIC_API_KEY (needed for a live run), ANTHROPIC_MODEL (optional), ANTHROPIC_BASE_URL (optional; tests point it at a
local stand-in server).
"""
import json
import os
import re
import time
import urllib.error
import urllib.request
from pathlib import Path

API_VERSION = "2023-06-01"
DEFAULT_BASE_URL = "https://api.anthropic.com"
DEFAULT_MODEL = "claude-sonnet-5-5"
RETRY_STATUSES = (429, 500, 502, 503, 529)
MAX_ATTEMPTS = 3
MAX_WAIT_SECONDS = 20
MODEL_ID = re.compile(r"^claude-[a-z0-9][a-z0-9.-]{0,60}$")
KNOWN_STOP_REASONS = ("end_turn", "tool_use", "max_tokens", "stop_sequence")


class LLMError(Exception):
    """The model could not be used. The message is safe to show: it holds no header and no key."""

    def __init__(self, message, kind="error"):
        super().__init__(message)
        self.kind = kind        # "no_key" | "config" | "http" | "network" | "format" | "truncated" | "refused" | "error"


def load_env_file(path=".env", environ=None):
    """Read KEY=VALUE lines from a file into the environment without overriding values already set. Missing file: nothing happens."""
    environ = os.environ if environ is None else environ
    file = Path(path)
    if not file.is_file():
        return
    for line in file.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key, value = key.strip(), value.strip().strip('"').strip("'")
        if key and value and key not in environ:
            environ[key] = value


class Client:
    def __init__(self, api_key=None, model=None, base_url=None, timeout=60, sleep=time.sleep, environ=None):
        env = os.environ if environ is None else environ
        self.api_key = api_key if api_key is not None else env.get("ANTHROPIC_API_KEY", "")
        self.model = model or env.get("ANTHROPIC_MODEL") or DEFAULT_MODEL
        self.base_url = (base_url or env.get("ANTHROPIC_BASE_URL") or DEFAULT_BASE_URL).rstrip("/")
        self.timeout, self.sleep = timeout, sleep
        self.calls = 0

    @property
    def available(self):
        return bool(self.api_key)

    def describe(self):
        """What the run may state about the model: its id, never the key. A setting that is not a model id is not shown."""
        return {"provider": "Anthropic", "model": self.model if self.model_ok else "invalid model setting"}

    @property
    def model_ok(self):
        return bool(MODEL_ID.match(self.model)) and not (self.api_key and self.api_key in self.model)

    def messages(self, system, messages, tools=None, max_tokens=2048):
        """One model turn. Returns {"content": [blocks], "stop_reason": str, "usage": dict, "model": str}."""
        if not self.available:
            raise LLMError("no API key is set, so the model cannot be used", "no_key")
        if not self.model_ok:
            raise LLMError("the model setting is not a model id (check ANTHROPIC_MODEL in the environment or .env; it is not the place for the key)", "config")
        body = {"model": self.model, "max_tokens": max_tokens, "system": system, "messages": messages}
        if tools:
            body["tools"] = tools
        reply = self._post("/v1/messages", body)
        content, stop = reply.get("content"), reply.get("stop_reason")
        if not isinstance(content, list) or not isinstance(stop, str):
            raise LLMError("the model's reply did not have the expected shape", "format")
        if stop == "max_tokens":
            raise LLMError("the model's reply was cut off at the length limit", "truncated")
        if stop == "refusal":
            raise LLMError("the model declined to answer", "refused")
        if stop not in KNOWN_STOP_REASONS:
            raise LLMError("the model stopped for a reason this client does not handle: %s" % stop[:40], "format")
        return {"content": content, "stop_reason": stop, "usage": reply.get("usage") or {}, "model": reply.get("model", self.model)}

    # ------------------------------------------------------------------------------------------------------------- transport
    def _post(self, path, body):
        data = json.dumps(body).encode("utf-8")
        headers = {"content-type": "application/json", "x-api-key": self.api_key, "anthropic-version": API_VERSION}
        for attempt in range(1, MAX_ATTEMPTS + 1):
            self.calls += 1
            request = urllib.request.Request(self.base_url + path, data=data, headers=headers, method="POST")
            try:
                with urllib.request.urlopen(request, timeout=self.timeout) as response:
                    return self._parse(response.read())
            except urllib.error.HTTPError as error:
                status, wait = error.code, error.headers.get("retry-after") if error.headers else None
                text = self._error_text(error)
                if status in RETRY_STATUSES and attempt < MAX_ATTEMPTS:
                    self.sleep(self._wait(attempt, wait))
                    continue
                raise LLMError("the model service answered %s: %s" % (status, text), "http") from None
            except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as error:
                if attempt < MAX_ATTEMPTS:
                    self.sleep(self._wait(attempt, None))
                    continue
                raise LLMError("the model service could not be reached (%s)" % type(error).__name__, "network") from None
        raise LLMError("the model service did not answer", "network")

    @staticmethod
    def _wait(attempt, retry_after):
        try:
            return min(MAX_WAIT_SECONDS, float(retry_after)) if retry_after is not None else min(MAX_WAIT_SECONDS, 2 ** attempt)
        except ValueError:
            return min(MAX_WAIT_SECONDS, 2 ** attempt)

    @staticmethod
    def _parse(raw):
        try:
            value = json.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            raise LLMError("the model service sent something that is not JSON", "format") from None
        if not isinstance(value, dict):
            raise LLMError("the model service sent an unexpected reply", "format")
        return value

    @staticmethod
    def _error_text(error):
        """The provider's own error message when it sent one, else the status phrase. Never a header."""
        try:
            value = json.loads(error.read().decode("utf-8"))
            message = value["error"]["message"]
            return str(message)[:300]
        except Exception:      # any malformed error body: fall back to the plain phrase
            return str(error.reason)[:100] if getattr(error, "reason", None) else "error"

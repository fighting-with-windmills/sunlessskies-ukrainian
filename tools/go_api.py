"""Minimal client for the OpenCode Go inference API (OpenAI-compatible).

Go exposes the same models through ``https://opencode.ai/inference/go/v1``.
This module only needs the standard library, so the batch translator works in
the development venv without extra dependencies.

The API key is read from ``OPENCODE_API_KEY``; never pass it on the command
line. Prices and monthly allowances below match the public
``/inference/go/v1/models`` endpoint (checked 2026-12-02) and are only used for
cost estimates, not for billing.
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
import uuid

DEFAULT_BASE_URL = os.environ.get(
    "OPENCODE_GO_BASE_URL", "https://opencode.ai/inference/go/openai/v1"
)


class GoError(RuntimeError):
    """Raised for transport or API errors, with the response body attached."""

    def __init__(self, message: str, status: int | None = None, body: str = ""):
        super().__init__(message)
        self.status = status
        self.body = body


# model id -> (input $/1M tokens, output $/1M tokens, monthly Go allowance in $)
MODELS: dict[str, tuple[float, float, int]] = {
    "claude-haiku-5-5": (0.10, 0.50, 15),
    "gpt-6-luna": (0.10, 0.50, 15),
    "gpt-5.6-luna": (0.20, 1.20, 15),
    "deepseek-v4.1-flash": (0.15, 0.60, 100),
    "deepseek-v4-pro": (0.66, 1.98, 15),
    "glm-5.3-flash": (0.15, 0.50, 60),
    "glm-5.3": (1.40, 4.40, 200),
    "minimax-m3": (0.30, 1.20, 60),
    "minimax-m3.1-flash": (0.15, 0.60, 20),
    "qwen3.7-plus": (0.40, 1.60, 60),
    "qwen4-max": (1.50, 4.50, 15),
    "qwen3.8-max": (2.00, 6.00, 15),
    "kimi-k3.1-pro": (2.00, 10.00, 60),
    "kimi-k3": (3.00, 15.00, 15),
    "gemini-4-argon": (4.00, 20.00, 15),
    "grok-4.7": (2.00, 6.00, 15),
    "longcat-2.5": (0.30, 1.20, 60),
    "step-5": (1.00, 2.70, 15),
    "mimo-v2.6-flash": (0.14, 0.28, 60),
    "mimo-v2.6-pro": (0.435, 0.87, 15),
    "hy4": (0.834, 2.501, 60),
    "hy4-flash": (0.07, 0.281, 100),
}


def api_key() -> str:
    key = os.environ.get("OPENCODE_API_KEY", "").strip()
    if not key:
        raise GoError(
            "OPENCODE_API_KEY is not set. Create a key in the OpenCode Console "
            "and set it in the environment (do not paste it into chat)."
        )
    return key


def cost_usd(model: str, prompt_tokens: int, completion_tokens: int) -> float | None:
    prices = MODELS.get(model)
    if prices is None:
        return None
    price_in, price_out, _allowance = prices
    return prompt_tokens / 1_000_000 * price_in + completion_tokens / 1_000_000 * price_out


def estimate_full_pass(
    words: int,
    model: str,
    *,
    tokens_per_word_in: float = 1.45,
    tokens_per_word_out: float = 2.6,
) -> dict[str, float] | None:
    prices = MODELS.get(model)
    if prices is None:
        return None
    price_in, price_out, allowance = prices
    prompt_tokens = words * tokens_per_word_in
    completion_tokens = words * tokens_per_word_out
    cost = prompt_tokens / 1_000_000 * price_in + completion_tokens / 1_000_000 * price_out
    return {
        "model": model,
        "words": words,
        "cost_usd": round(cost, 2),
        "allowance_usd": allowance,
        "monthly_share_percent": round(cost / allowance * 100, 1) if allowance else 0.0,
        "passes_per_month": round(allowance / cost, 1) if cost else 0.0,
    }


class ChatResult:
    __slots__ = ("text", "prompt_tokens", "completion_tokens", "allowance", "raw")

    def __init__(
        self,
        text: str,
        prompt_tokens: int,
        completion_tokens: int,
        allowance: str | None,
        raw: dict,
    ):
        self.text = text
        self.prompt_tokens = prompt_tokens
        self.completion_tokens = completion_tokens
        self.allowance = allowance
        self.raw = raw

    @property
    def cost_usd(self) -> float | None:
        return cost_usd(self.raw.get("model", ""), self.prompt_tokens, self.completion_tokens)


class GoClient:
    def __init__(
        self,
        base_url: str | None = None,
        key: str | None = None,
        timeout: float = 240.0,
    ):
        self.base_url = (
            base_url or os.environ.get("OPENCODE_GO_BASE_URL") or DEFAULT_BASE_URL
        ).rstrip("/")
        self.key = key or api_key()
        self.timeout = timeout
        # Go asks clients to send a stable session id so requests can be routed
        # and prompt-cached; one id per client (i.e. per run) is enough.
        self.session_id = uuid.uuid4().hex

    def chat(
        self,
        model: str,
        system: str,
        user: str,
        *,
        temperature: float = 0.3,
        max_tokens: int = 8192,
        extra: dict | None = None,
    ) -> ChatResult:
        payload: dict = {
            "model": model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        if extra:
            payload.update(extra)
        request_body = json.dumps(payload, ensure_ascii=False).encode("utf-8")

        def post(body: bytes):
            request = urllib.request.Request(
                f"{self.base_url}/chat/completions",
                data=body,
                headers={
                    "Authorization": f"Bearer {self.key}",
                    "Content-Type": "application/json",
                    "User-Agent": "sunless-skies-ukrainian/1.0",
                    "x-opencode-session": self.session_id,
                },
                method="POST",
            )
            try:
                with urllib.request.urlopen(request, timeout=self.timeout) as response:
                    return (
                        response.read().decode("utf-8", "replace"),
                        response.headers.get("opencode.allowance")
                        or response.headers.get("x-opencode-allowance"),
                    )
            except urllib.error.HTTPError as exc:
                body_text = exc.read().decode("utf-8", "replace")
                raise GoError(
                    f"HTTP {exc.code} from Go API", status=exc.code, body=body_text
                ) from exc
            except urllib.error.URLError as exc:
                raise GoError(f"network error: {exc.reason}") from exc
            except OSError as exc:
                # Read timeouts, connection resets and TLS errors surface here.
                raise GoError(f"network error: {exc}") from exc

        try:
            raw_body, allowance = post(request_body)
        except GoError as exc:
            # Some models reject max_tokens or temperature; retry once without them.
            if exc.status == 400 and "max_tokens" in exc.body and "max_completion_tokens" not in payload:
                payload.pop("max_tokens", None)
                payload["max_completion_tokens"] = max_tokens
                raw_body, allowance = post(
                    json.dumps(payload, ensure_ascii=False).encode("utf-8")
                )
            elif exc.status == 400 and "temperature" in exc.body and "temperature" in payload:
                payload.pop("temperature", None)
                raw_body, allowance = post(
                    json.dumps(payload, ensure_ascii=False).encode("utf-8")
                )
            else:
                raise

        try:
            data = json.loads(raw_body)
        except ValueError as exc:
            raise GoError("Go API returned non-JSON", body=raw_body[:2000]) from exc

        choices = data.get("choices") or []
        if not choices:
            raise GoError("Go API returned no choices", body=raw_body[:2000])
        message = choices[0].get("message") or {}
        text = message.get("content")
        if isinstance(text, list):  # some providers return content parts
            text = "".join(part.get("text", "") for part in text if isinstance(part, dict))
        usage = data.get("usage") or {}
        return ChatResult(
            text or "",
            int(usage.get("prompt_tokens") or 0),
            int(usage.get("completion_tokens") or 0),
            allowance,
            data,
        )

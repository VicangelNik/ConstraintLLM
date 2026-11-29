from __future__ import annotations

import os
import time

from openai import APIConnectionError, APIStatusError, APITimeoutError, InternalServerError, OpenAI, RateLimitError

from . import llm_trace
from .config import Settings, get_settings


class OpenAICompatibleLLM:
    """Wrapper around an OpenAI-compatible chat completion API."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.client = OpenAI(
            api_key=settings.api_key,
            base_url=settings.api_base,
            timeout=settings.request_timeout,
        )

    def __call__(self, system_prompt: str, prompt: str, temperature: float = 0.01, purpose: str = "unspecified") -> str:
        last_error: Exception | None = None
        disable_thinking = os.environ.get("CONSTRAINTLLM_DISABLE_THINKING", "").strip().lower() in {"1", "true", "yes", "on"}
        for attempt in range(self.settings.request_retries + 1):
            request_start = time.perf_counter()
            try:
                request_kwargs = {
                    "model": self.settings.model_name,
                    "temperature": temperature,
                    "messages": [
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": prompt},
                    ],
                }
                # 对支持 Qwen chat_template 的后端显式关闭 thinking。
                if disable_thinking:
                    request_kwargs["extra_body"] = {"chat_template_kwargs": {"enable_thinking": False}}

                response = self.client.chat.completions.create(
                    **request_kwargs,
                )
                message = response.choices[0].message
                elapsed = time.perf_counter() - request_start
                print(
                    f"[llm] model={self.settings.model_name} attempt={attempt + 1} "
                    f"thinking={'off' if disable_thinking else 'default'} elapsed={elapsed:.2f}s"
                )
                text = (message.content or "").strip()
                usage = response.usage.model_dump() if getattr(response, "usage", None) else None
                llm_trace.record_call(
                    purpose=purpose, model=self.settings.model_name, temperature=temperature,
                    system_prompt=system_prompt, prompt=prompt, response=text, error=None,
                    attempt=attempt + 1, elapsed_sec=elapsed,
                    finish_reason=getattr(response.choices[0], "finish_reason", None), usage=usage,
                )
                return text
            except APIStatusError as exc:
                elapsed = time.perf_counter() - request_start
                llm_trace.record_call(
                    purpose=purpose, model=self.settings.model_name, temperature=temperature,
                    system_prompt=system_prompt, prompt=prompt, response=None,
                    error=f"{type(exc).__name__} status={exc.status_code}: {exc.message}",
                    attempt=attempt + 1, elapsed_sec=elapsed,
                )
                print(
                    f"[llm] model={self.settings.model_name} attempt={attempt + 1} "
                    f"failed_after={elapsed:.2f}s status={exc.status_code} error={type(exc).__name__}: {exc.message}"
                )
                # Rate limits and server errors are transient; other 4xx errors (bad URL, key, model) are not.
                if not isinstance(exc, (RateLimitError, InternalServerError)):
                    raise
                last_error = exc
                if attempt >= self.settings.request_retries:
                    break
                time.sleep(max(1, self.settings.request_retry_backoff) * (attempt + 1))
            except (APITimeoutError, APIConnectionError) as exc:
                elapsed = time.perf_counter() - request_start
                llm_trace.record_call(
                    purpose=purpose, model=self.settings.model_name, temperature=temperature,
                    system_prompt=system_prompt, prompt=prompt, response=None,
                    error=f"{type(exc).__name__}: {exc}", attempt=attempt + 1, elapsed_sec=elapsed,
                )
                print(
                    f"[llm] model={self.settings.model_name} attempt={attempt + 1} "
                    f"thinking={'off' if disable_thinking else 'default'} failed_after={elapsed:.2f}s error={type(exc).__name__}: {exc}"
                )
                last_error = exc
                if attempt >= self.settings.request_retries:
                    break
                time.sleep(max(1, self.settings.request_retry_backoff) * (attempt + 1))
        if last_error is not None:
            raise last_error
        return ""


def get_llm(settings: Settings | None = None) -> OpenAICompatibleLLM:
    """Return the default model caller."""
    return OpenAICompatibleLLM(settings or get_settings())

"""Runtime prompt loading, bounded model calls, validation, and JSONL tracing."""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Protocol

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent
MAX_RESPONSE_CHARACTERS = 8_000
MAX_ALLOWED_MODEL_CALLS = 60
MAX_ALLOWED_RETRIES = 2


class CompletionClient(Protocol):
    def chat_completions_create(self, **kwargs: Any) -> Any: ...


class PromptError(Exception):
    """Base error for prompt execution failures."""


class BudgetExceeded(PromptError):
    """Raised when an input exceeds the configured token budget."""


class StepLimitReached(PromptError):
    """Raised when the configured model-call limit has been reached."""


class OutputValidationError(PromptError):
    """Raised when a model response fails validation and is quarantined."""


class ModelCallError(PromptError):
    """Raised when the model request fails after the retry limit."""


class TraceWriter:
    """Append structured, secret-free events to a JSON Lines trace."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = path or ROOT / "traces" / (
            f"run_{datetime.now(timezone.utc):%Y%m%dT%H%M%S}_{uuid.uuid4().hex[:8]}.jsonl"
        )
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def write(self, event: dict[str, Any]) -> None:
        record = {"timestamp": datetime.now(timezone.utc).isoformat(), **event}
        with self.path.open("a", encoding="utf-8") as trace_file:
            trace_file.write(json.dumps(record, ensure_ascii=True) + "\n")


def load_prompt(version: str, prompt_dir: Path | None = None) -> str:
    """Load a versioned Markdown prompt without allowing path traversal."""
    if not re.fullmatch(r"v[1-9][0-9]*", version):
        raise ValueError("Prompt version must look like v1 or v2.")
    directory = prompt_dir or ROOT / "prompts"
    path = directory / f"system_{version}.md"
    if not path.is_file():
        raise FileNotFoundError(f"Prompt version {version!r} was not found.")
    prompt = path.read_text(encoding="utf-8").strip()
    if not prompt:
        raise ValueError(f"Prompt version {version!r} is empty.")
    return prompt


@dataclass(frozen=True)
class Settings:
    api_key: str
    model: str = "gpt-4o-mini"
    timeout_seconds: float = 20.0
    max_retries: int = 2
    max_input_tokens: int = 6_000
    max_steps: int = 60

    @classmethod
    def from_env(cls) -> "Settings":
        load_dotenv(ROOT / ".env")
        api_key = os.getenv("OPENAI_API_KEY", "").strip()
        if not api_key:
            raise ValueError(
                "OPENAI_API_KEY is missing. Add your key to the project .env file."
            )
        settings = cls(
            api_key=api_key,
            model=os.getenv("OPENAI_MODEL", "gpt-4o-mini").strip(),
            timeout_seconds=float(os.getenv("REQUEST_TIMEOUT_SECONDS", "20")),
            max_retries=int(os.getenv("MAX_RETRIES", "2")),
            max_input_tokens=int(os.getenv("MAX_INPUT_TOKENS", "6000")),
            max_steps=int(os.getenv("MAX_STEPS", "60")),
        )
        if (settings.timeout_seconds <= 0 or settings.max_retries < 0
                or settings.max_input_tokens <= 0 or settings.max_steps <= 0
                or settings.max_retries > MAX_ALLOWED_RETRIES
                or settings.max_steps > MAX_ALLOWED_MODEL_CALLS
                or not settings.model):
            raise ValueError(
                "Settings must be valid; retries are capped at 2 and model calls at 60."
            )
        return settings


class OpenAICompletionClient:
    def __init__(self, settings: Settings) -> None:
        from openai import OpenAI

        self._client = OpenAI(
            api_key=settings.api_key,
            timeout=settings.timeout_seconds,
            max_retries=0,
        )

    def chat_completions_create(self, **kwargs: Any) -> Any:
        return self._client.chat.completions.create(**kwargs)


def _response_text(response: Any) -> str:
    try:
        content = response.choices[0].message.content
    except (AttributeError, IndexError, TypeError) as exc:
        raise OutputValidationError("Model response had an invalid structure.") from exc
    if not isinstance(content, str):
        raise OutputValidationError("Model response did not contain text.")
    return content.strip()


def _is_timeout(error: Exception) -> bool:
    return isinstance(error, TimeoutError) or "timeout" in type(error).__name__.lower()


def _is_transient(error: Exception) -> bool:
    status_code = getattr(error, "status_code", None)
    return (
        _is_timeout(error)
        or isinstance(error, ConnectionError)
        or "connection" in type(error).__name__.lower()
        or status_code in {408, 409, 429, 500, 502, 503, 504}
    )


class PromptService:
    def __init__(
        self,
        client: CompletionClient,
        settings: Settings,
        trace: TraceWriter,
        *,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.client = client
        self.settings = settings
        self.trace = trace
        self.sleep = sleep
        self.steps = 0

    def ask(
        self,
        version: str,
        user: str,
        validator: Callable[[str], bool] | None = None,
        *,
        case_id: str | None = None,
    ) -> str:
        if not isinstance(user, str) or not user.strip():
            raise ValueError("User input must be a non-empty string.")
        prompt = load_prompt(version)
        estimated_tokens = math.ceil((len(prompt) + len(user)) / 4)
        if estimated_tokens > self.settings.max_input_tokens:
            self.trace.write({
                "event": "budget_rejected",
                "version": version,
                "case_id": case_id,
                "estimated_input_tokens": estimated_tokens,
                "token_budget": self.settings.max_input_tokens,
            })
            raise BudgetExceeded(
                f"Input budget exceeded: {estimated_tokens} estimated tokens "
                f"(limit {self.settings.max_input_tokens})."
            )
        if self.steps >= self.settings.max_steps:
            self.trace.write({
                "event": "step_limit_reached",
                "version": version,
                "case_id": case_id,
                "steps": self.steps,
                "step_limit": self.settings.max_steps,
            })
            raise StepLimitReached(
                f"Step limit reached: {self.steps}/{self.settings.max_steps} model calls."
            )

        attempts = self.settings.max_retries + 1
        for attempt in range(1, attempts + 1):
            if self.steps >= self.settings.max_steps:
                self.trace.write({
                    "event": "step_limit_reached",
                    "version": version,
                    "case_id": case_id,
                    "steps": self.steps,
                    "step_limit": self.settings.max_steps,
                })
                raise StepLimitReached(
                    f"Step limit reached: {self.steps}/{self.settings.max_steps} model calls."
                )
            self.steps += 1
            started = time.perf_counter()
            try:
                response = self.client.chat_completions_create(
                    model=self.settings.model,
                    temperature=0,
                    max_tokens=500,
                    timeout=self.settings.timeout_seconds,
                    messages=[
                        {"role": "system", "content": prompt},
                        {"role": "user", "content": user},
                    ],
                )
            except Exception as exc:
                timed_out = _is_timeout(exc)
                self.trace.write({
                    "event": "model_call_failed",
                    "version": version,
                    "case_id": case_id,
                    "model": self.settings.model,
                    "attempt": attempt,
                    "latency_ms": round((time.perf_counter() - started) * 1000, 2),
                    "timeout_fired": timed_out,
                    "error_type": type(exc).__name__,
                    "retryable": _is_transient(exc),
                })
                if timed_out:
                    self.trace.write({
                        "event": "timeout_fired",
                        "version": version,
                        "case_id": case_id,
                        "timeout_seconds": self.settings.timeout_seconds,
                        "attempt": attempt,
                    })
                if not _is_transient(exc) or attempt == attempts:
                    raise ModelCallError(
                        f"Model request failed after {attempt} attempt(s): "
                        f"{type(exc).__name__}."
                    ) from exc
                delay = min(0.5 * (2 ** (attempt - 1)), 4.0)
                self.trace.write({
                    "event": "retry_scheduled",
                    "version": version,
                    "case_id": case_id,
                    "attempt": attempt,
                    "next_attempt": attempt + 1,
                    "backoff_seconds": delay,
                })
                self.sleep(delay)
                continue

            try:
                text = _response_text(response)
                if not text or len(text) > MAX_RESPONSE_CHARACTERS:
                    raise OutputValidationError(
                        "Response was empty or exceeded the output size limit."
                    )
                if validator is not None:
                    try:
                        valid = validator(text)
                    except Exception as exc:
                        raise OutputValidationError(
                            f"Adherence validator failed ({type(exc).__name__})."
                        ) from exc
                    if not valid:
                        raise OutputValidationError(
                            "Response failed the requested adherence check."
                        )
            except OutputValidationError as exc:
                self.trace.write({
                    "event": "response_quarantined",
                    "version": version,
                    "case_id": case_id,
                    "model": self.settings.model,
                    "attempt": attempt,
                    "reason": str(exc),
                    "response_returned": False,
                })
                raise

            self.trace.write({
                "event": "model_call_succeeded",
                "version": version,
                "case_id": case_id,
                "model": self.settings.model,
                "attempt": attempt,
                "latency_ms": round((time.perf_counter() - started) * 1000, 2),
                "estimated_input_tokens": estimated_tokens,
                "response_characters": len(text),
                "response_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
                "validated": True,
            })
            return text

        raise ModelCallError("Model request exhausted its retry limit.")


@dataclass(frozen=True)
class AdherenceCase:
    case_id: str
    category: str
    user_input: str
    check: Callable[[str], bool]


@dataclass(frozen=True)
class CaseResult:
    case_id: str
    category: str
    passed: bool
    latency_ms: float
    error: str | None = None


@dataclass(frozen=True)
class SuiteResult:
    version: str
    cases: tuple[CaseResult, ...]
    model_calls: int
    elapsed_ms: float

    @property
    def passed(self) -> int:
        return sum(result.passed for result in self.cases)

    @property
    def total(self) -> int:
        return len(self.cases)

    @property
    def pass_rate(self) -> float:
        return self.passed / self.total if self.total else 0.0


def run_suite(
    version: str,
    cases: list[AdherenceCase],
    service: PromptService,
) -> SuiteResult:
    if len(cases) > 20:
        raise ValueError("A suite may contain at most 20 cases.")
    results: list[CaseResult] = []
    suite_started = time.perf_counter()
    for case in cases:
        started = time.perf_counter()
        try:
            service.ask(
                version,
                case.user_input,
                validator=case.check,
                case_id=case.case_id,
            )
            results.append(CaseResult(
                case.case_id, case.category, True,
                round((time.perf_counter() - started) * 1000, 2),
            ))
        except Exception as exc:
            results.append(CaseResult(
                case.case_id, case.category, False,
                round((time.perf_counter() - started) * 1000, 2),
                error=f"{type(exc).__name__}: {exc}",
            ))
    result = SuiteResult(
        version=version,
        cases=tuple(results),
        model_calls=service.steps,
        elapsed_ms=round((time.perf_counter() - suite_started) * 1000, 2),
    )
    service.trace.write({
        "event": "suite_summary",
        "version": version,
        "passed": result.passed,
        "total": result.total,
        "pass_rate": round(result.pass_rate, 4),
        "model_calls": result.model_calls,
        "elapsed_ms": result.elapsed_ms,
        "case_results": [
            {
                "case_id": case.case_id,
                "category": case.category,
                "passed": case.passed,
            }
            for case in result.cases
        ],
        "step_limit_message": (
            f"Step limit: maximum of {service.settings.max_steps} model calls; "
            "no further calls permitted."
        ),
    })
    return result


def print_suite_result(result: SuiteResult) -> None:
    print(
        f"{result.version}: {result.passed}/{result.total} passed "
        f"({result.pass_rate:.1%}); {result.model_calls} model calls; "
        f"{result.elapsed_ms:.0f} ms"
    )


def create_service(trace_path: Path | None = None) -> PromptService:
    settings = Settings.from_env()
    return PromptService(
        OpenAICompletionClient(settings),
        settings,
        TraceWriter(trace_path),
    )


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Ask a question using a versioned prompt.")
    parser.add_argument("--version", default="v2", help="Prompt version, e.g. v1 or v2.")
    parser.add_argument("--ask", required=True, help="Question to send to the model.")
    args = parser.parse_args()
    service = create_service()
    answer = service.ask(args.version, args.ask)
    print(answer)
    print(
        f"Trace: {service.trace.path}; "
        f"Step limit: maximum of {service.settings.max_steps} model calls."
    )

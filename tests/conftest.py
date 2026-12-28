from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from system_prompts import PromptService, Settings, TraceWriter


class FakeClient:
    def __init__(self, content: str | Exception = "Answer: Test response.") -> None:
        self.content = content
        self.calls = 0

    def chat_completions_create(self, **kwargs: Any) -> Any:
        self.calls += 1
        if isinstance(self.content, Exception):
            raise self.content
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content=self.content))]
        )


@pytest.fixture
def fake_client() -> FakeClient:
    return FakeClient()


@pytest.fixture
def service_factory(tmp_path: Path):
    def create(
        client: FakeClient | None = None,
        *,
        max_steps: int = 10,
        max_input_tokens: int = 6_000,
        max_retries: int = 2,
        sleep=lambda _seconds: None,
    ) -> PromptService:
        settings = Settings(
            api_key="test-only",
            max_steps=max_steps,
            max_input_tokens=max_input_tokens,
            max_retries=max_retries,
        )
        return PromptService(
            client or FakeClient(),
            settings,
            TraceWriter(tmp_path / "traces.jsonl"),
            sleep=sleep,
        )
    return create

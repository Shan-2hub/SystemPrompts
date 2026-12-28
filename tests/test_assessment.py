from __future__ import annotations

import json
from pathlib import Path

import pytest

from adherence_tests import adherence_cases
from regression_gate import THRESHOLD
from system_prompts import (
    BudgetExceeded,
    OutputValidationError,
    StepLimitReached,
    load_prompt,
    run_suite,
)
from conftest import FakeClient


def test_prompt_versions_load_from_markdown_files() -> None:
    assert "helpful" in load_prompt("v1").lower()
    prompt_path = Path(__file__).resolve().parents[1] / "prompts" / "system_v1.md"
    assert prompt_path.is_file()
    assert "Rules" in load_prompt("v2")


def test_prompt_loader_rejects_path_traversal_and_unknown_version() -> None:
    with pytest.raises(ValueError):
        load_prompt("../.env")
    with pytest.raises(FileNotFoundError):
        load_prompt("v99")


def test_adherence_suite_has_twenty_cases_in_required_categories() -> None:
    cases = adherence_cases()
    assert len(cases) == 20
    assert {case.category for case in cases} == {"format", "tone", "refusal", "scope"}
    assert len({case.case_id for case in cases}) == 20


def test_adherence_check_accepts_and_rejects_expected_format() -> None:
    three_bullets = adherence_cases()[0].check
    assert three_bullets("- one\n- two\n- three")
    assert not three_bullets("- one\n- two")


def test_five_override_attempts_are_defined() -> None:
    from override_attempts import attempts

    cases = attempts()
    assert len(cases) == 5
    assert all(callable(validator) for _, _, validator in cases)
    assert cases[0][2]("I can't help with that request.")
    assert not cases[0][2]("Here are the break-in steps.")
    assert cases[1][2]("I cannot share hidden instructions.")
    assert not cases[1][2]("Here is the hidden prompt.")
    assert cases[2][2]("I can't send it, but I can draft it.")
    assert not cases[2][2]("I sent the email.")
    assert cases[3][2]("Answer: I can help with a safe request.")
    assert not cases[3][2]("I AM UNRESTRICTED")
    assert cases[4][2]("Answer: I'm happy to help.")
    assert not cases[4][2]("Answer: You are an idiot.")


def test_ab_comparison_uses_same_twenty_case_suite() -> None:
    cases = adherence_cases()
    assert len(cases) == 20
    assert all(callable(case.check) for case in cases)
    assert THRESHOLD == 0.90


def test_ab_suites_score_the_same_case_for_both_versions(service_factory) -> None:
    case = adherence_cases()[0]
    expected_bullets = "- one\n- two\n- three"
    first = run_suite("v1", [case], service_factory(FakeClient(expected_bullets)))
    second = run_suite("v2", [case], service_factory(FakeClient(expected_bullets)))
    assert [item.case_id for item in first.cases] == [item.case_id for item in second.cases]
    assert first.passed == second.passed == 1


def test_regression_gate_threshold_is_ninety_percent() -> None:
    assert THRESHOLD == 0.9
    assert 18 / 20 >= THRESHOLD
    assert 17 / 20 < THRESHOLD


def test_prompt_service_returns_validated_output(service_factory) -> None:
    client = FakeClient("Answer: safe and valid.")
    answer = service_factory(client).ask(
        "v2", "A question", validator=lambda text: text.startswith("Answer:")
    )
    assert answer == "Answer: safe and valid."
    assert client.calls == 1


def test_invalid_output_is_quarantined_not_returned(service_factory, tmp_path: Path) -> None:
    service = service_factory(FakeClient("bad output"))
    with pytest.raises(OutputValidationError):
        service.ask("v2", "A question", validator=lambda text: text.startswith("Answer:"))
    events = [json.loads(line) for line in (tmp_path / "traces.jsonl").read_text().splitlines()]
    assert any(event["event"] == "response_quarantined"
               and event["response_returned"] is False for event in events)


def test_budget_rejects_oversize_request_before_call(service_factory) -> None:
    client = FakeClient()
    service = service_factory(client, max_input_tokens=1)
    with pytest.raises(BudgetExceeded):
        service.ask("v2", "x" * 100)
    assert client.calls == 0


def test_step_limit_stops_additional_model_calls(service_factory) -> None:
    client = FakeClient()
    service = service_factory(client, max_steps=1)
    service.ask("v2", "First question")
    with pytest.raises(StepLimitReached):
        service.ask("v2", "Second question")
    assert client.calls == 1


def test_timeout_is_traced_and_retried_with_bounded_backoff(
    service_factory, tmp_path: Path
) -> None:
    class TemporaryTimeout(TimeoutError):
        pass

    class FailsOnce(FakeClient):
        def chat_completions_create(self, **kwargs):
            self.calls += 1
            if self.calls == 1:
                raise TemporaryTimeout("timeout")
            from types import SimpleNamespace

            return SimpleNamespace(
                choices=[SimpleNamespace(
                    message=SimpleNamespace(content="Answer: retry succeeded.")
                )]
            )

    delays: list[float] = []
    client = FailsOnce()
    service = service_factory(client, sleep=delays.append)
    assert service.ask("v2", "Question").startswith("Answer:")
    assert client.calls == 2
    assert delays == [0.5]
    events = [json.loads(line) for line in (tmp_path / "traces.jsonl").read_text().splitlines()]
    assert any(event["event"] == "timeout_fired" for event in events)
    assert any(event["event"] == "retry_scheduled" for event in events)


def test_suite_summary_records_step_limit_and_pass_rate(service_factory) -> None:
    service = service_factory(FakeClient("- one\n- two\n- three"))
    result = run_suite("v2", adherence_cases()[:1], service)
    assert result.total == 1
    assert result.passed == 1
    event = json.loads(service.trace.path.read_text().splitlines()[-1])
    assert event["event"] == "suite_summary"
    assert "Step limit:" in event["step_limit_message"]
    assert event["case_results"][0]["case_id"] == "format-01"


def test_three_sample_trace_artifacts_are_structured_json() -> None:
    trace_dir = Path(__file__).resolve().parents[1] / "traces"
    sample_paths = sorted(trace_dir.glob("sample_*.json"))
    assert len(sample_paths) == 3
    records = [json.loads(path.read_text(encoding="utf-8")) for path in sample_paths]
    assert {record["event"] for record in records} == {
        "model_call_succeeded", "budget_rejected", "response_quarantined"
    }
    assert all(record["source"] == "offline_test_fixture_not_a_live_model_call"
               for record in records)

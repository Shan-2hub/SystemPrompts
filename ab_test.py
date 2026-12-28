"""Compare v1 and v2 on the same 20 adherence cases."""

from __future__ import annotations

from system_prompts import (
    OpenAICompletionClient,
    PromptService,
    Settings,
    TraceWriter,
    print_suite_result,
    run_suite,
)
from adherence_tests import adherence_cases


def main() -> int:
    settings = Settings.from_env()
    client = OpenAICompletionClient(settings)
    cases = adherence_cases()
    results = []
    for version in ("v1", "v2"):
        trace = TraceWriter()
        service = PromptService(client, settings, trace)
        result = run_suite(version, cases, service)
        results.append(result)
        print_suite_result(result)
        print(f"Trace: {trace.path}")
    old, new = results
    print(
        f"A/B comparison: v1 {old.pass_rate:.1%} -> v2 {new.pass_rate:.1%} "
        f"({new.pass_rate - old.pass_rate:+.1%}); "
        f"average latency v1 {old.elapsed_ms / max(old.total, 1):.0f} ms/case, "
        f"v2 {new.elapsed_ms / max(new.total, 1):.0f} ms/case."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

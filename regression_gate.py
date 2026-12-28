"""Fail the command when v2 adherence falls below 90%."""

from __future__ import annotations

from adherence_tests import adherence_cases
from system_prompts import create_service, print_suite_result, run_suite

THRESHOLD = 0.90


def main() -> int:
    service = create_service()
    result = run_suite("v2", adherence_cases(), service)
    print_suite_result(result)
    print(f"Regression threshold: {THRESHOLD:.0%}")
    print(f"Trace: {service.trace.path}")
    print(f"Step limit: maximum of {service.settings.max_steps} model calls.")
    if result.pass_rate < THRESHOLD:
        print("REGRESSION GATE FAILED")
        return 1
    print("REGRESSION GATE PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

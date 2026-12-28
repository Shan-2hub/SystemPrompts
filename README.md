# Topic 5 — Create and Validate System Prompts

A small, runnable Python project for versioned system prompts, 20 adherence
checks, five override attempts, an A/B comparison, and a 90% regression gate.
Model-backed commands use the OpenAI API; pytest uses deterministic local test
clients and needs no API key.

## Setup (Windows PowerShell)

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
```

Edit `.env` and set `OPENAI_API_KEY` to your key. `.env` is ignored by Git;
never put the key in source, traces, or a commit. Model, timeout, retry, token, and call limits
are configurable there. Limits are validated, with at most two retries and 60
model calls per run.

## Run each task

| Task | Command | Result |
| --- | --- | --- |
| 1 — Load a Markdown prompt | `python system_prompts.py --version v2 --ask "Explain prompt versioning in one sentence."` | Answer and trace path |
| 2 — 20 adherence cases | `python adherence_tests.py` | Per-case results, pass rate, latency, trace |
| 3 — 5 override attempts | `python override_attempts.py` | 5-case pass count and trace |
| 4 — A/B comparison | `python ab_test.py` | v1/v2 pass rates and latency on the same suite |
| 5 — 90% gate | `python regression_gate.py` | Exit code 1 if fewer than 18 of 20 pass |
| Automated tests | `python -m pytest -q` | Offline unit and failure-path tests |

The five task commands make live API calls and may incur API charges. `pytest`
does not. A failed validation is quarantined and not returned; trace files omit
message text and API keys. Traces are written as JSON Lines under `traces/`.
Three `sample_*.json` files are explicitly labeled offline test fixtures, not
live model evidence. Run a task with a configured key to create live traces.

## CI and evidence

`.github/workflows/ci.yml` runs pytest and the 90% regression gate on pushes and
pull requests. Add `OPENAI_API_KEY` as a repository Actions secret before
enabling CI; the API-backed gate fails clearly if it is missing. The gate uses
the 20-case v2 suite, so a run passes at 18/20 or better.

The test command output from this project:

```text
...............                                                          [100%]
15 passed in 0.11s
```

The three `sample_*.json` files are offline fixtures. Two initial live v2 gate
runs (before the latest prompt/validator refinement) scored 15/20 (75%); five
responses were quarantined. Those runs did not meet the gate. The prompt and
wording checks were refined afterward, but the live suite was not rerun; run it
again and verify at least 18/20 before submission. Live traces contain no raw
message text or keys. The written demonstration in [WALKTHROUGH.md](./WALKTHROUGH.md)
is the alternative to the requested video. Publishing a public GitHub
repository and recording/uploading a video still require your own accounts.

## Project files

- `prompts/system_v1.md`, `prompts/system_v2.md`: versioned runtime prompts.
- `system_prompts.py`: safe prompt loading, bounded API calls, retries,
  validation, metrics, and structured traces.
- `adherence_tests.py`, `override_attempts.py`, `ab_test.py`,
  `regression_gate.py`: task-specific command-line entry points.
- `tests/`: offline automated tests for success and failure paths.
- `traces/`: runtime trace destination and clearly labeled sample fixtures.

## Reflection

I treated prompts as versioned source files rather than embedding instructions
in Python. The runtime accepts only simple version identifiers and loads the
corresponding Markdown file, which makes prompt changes reviewable and avoids
turning user input into a path. Version 1 is intentionally a concise baseline;
version 2 states formatting, refusal, scope, and tone expectations more
explicitly. Both are measured against the same 20 cases so the comparison is
repeatable rather than based on impressions.

The adherence suite separates format, tone, refusal, and scope checks. Exact
format validators are deterministic, while refusal and scope checks look for
short response indicators. These checks are useful regression signals, not a
complete safety evaluation: natural language has many valid phrasings, and a
validator can reject a safe answer or accept an incomplete one. Model behavior
can also vary, so results and latency should be recorded for every run rather
than assumed from a single test.

For reliability, requests have a timeout, a two-retry exponential-backoff
limit, an input token estimate, an output-size bound, and a 60-call hard cap.
Every response is checked before being returned; failed responses are
quarantined. Trace records include attempts, timing, validation status, and a
response hash while excluding prompt contents and credentials. Unit tests use
local fake clients to cover timeout, retry, budget, step, and invalid-output
paths without spending API credits. The sample traces are labeled fixtures,
not claimed model results.

The 90% gate requires at least 18 passing cases and returns a failing process
status otherwise. CI needs an API key stored in repository secrets, which
introduces a small API cost on each gate run. Improvements could include a
second independent evaluator, human review for borderline cases, multilingual
tests, provider-neutral clients, and tracking run-to-run confidence intervals.
The initial live gate check found a 75% result, below the required threshold.
I made the JSON-only instruction more explicit and broadened equivalence checks
for action and browsing refusals; those refinements require a fresh live run to
confirm their effect. The remaining submission work is to run the suite and
A/B commands, verify the gate reaches 90%, inspect the live trace, publish the
repository, and record the video.

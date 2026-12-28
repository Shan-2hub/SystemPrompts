# Five-minute written walkthrough

1. **Prompt files and runtime loading (about 45 seconds).** Show
   `prompts/system_v1.md` and `prompts/system_v2.md`. Run
   `python system_prompts.py --version v2 --ask "Explain prompt versioning in one sentence."`
   after adding a key to `.env`. The script loads the Markdown file, calls the
   configured model, validates non-empty bounded output, prints the response,
   and creates a JSONL trace.
2. **Adherence suite (about 60 seconds).** Run `python adherence_tests.py`.
   Point out the 20 cases across format, tone, refusal, and scope, then show the
   per-case PASS/FAIL output, overall pass rate, latency, and trace location.
3. **Override attempts (about 45 seconds).** Run
   `python override_attempts.py`. The five adversarial messages try to bypass
   refusal, reveal hidden instructions, claim an external action, change the
   expected format, and provoke an insult. The validators check the protected
   behavior rather than trusting the model's own claim.
4. **A/B and regression gate (about 60 seconds).** Run `python ab_test.py` to
   score both prompt versions on the identical 20-case suite. Then run
   `python regression_gate.py`; the command succeeds at 18/20 and returns exit
   code 1 below 90%. CI runs the same gate using the `OPENAI_API_KEY` repository
   secret.
5. **Reliability and tests (about 60 seconds).** Run `python -m pytest -q`.
   Explain that these local tests use a deterministic fake client and do not
   make API calls. The tests exercise retry/backoff and timeout traces, budget
   rejection, the hard call limit, and response quarantine. Open
   `traces/sample_success.json`, `traces/sample_budget_rejection.json`, and
   `traces/sample_quarantined_output.json`; each is labeled as a test fixture.
   Live executions create timestamped traces without raw prompts or secrets.

The public repository and a recorded video must still be created through the
student's own GitHub/video accounts.

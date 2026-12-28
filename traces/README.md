# Trace files

The three `sample_*.json` files are clearly labeled offline test fixtures, not
claimed live API results. The command-line tasks write a new timestamped JSON
Lines trace here for each run.
Every request attempt is logged with model, latency, retry/timeout state, validation
result, and a response hash; message content and API keys are deliberately omitted.
Do not commit live traces containing user data.

The two timestamped traces in this folder are initial live v2 gate runs from
before the latest prompt and validator refinements. Each scored 15/20; the
current version has not been rerun against the live model yet.

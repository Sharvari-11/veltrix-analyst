# Veltrix Analyst v1 - Evaluation Results

## Test environment
- Model: Ollama Llama 3.1 8B
- Execution: Local Windows environment
- Evaluation dataset: 10 predefined questions
- Documents: 9 synthetic business documents

## Automated testing

Command:
`python -m pytest -q`

Result:
- 14 tests passed.
- No automated test failures.

## Initial full evaluation

Command:
`python -m eval.run_eval`

| Metric | Result |
|---|---|
| Fact accuracy | 80% |
| Citation accuracy | 100% |
| Median latency | 3.68 seconds |
| P95 latency | 10.75 seconds |
| Questions within 10 seconds | 90% |
| Staff leaks | 0 |

Two cases failed:
- G4: Missing complaint figures.
- G5: Missing the December investigation qualification.

## Targeted evaluation after fixes

Command:
`python -m eval.run_eval --only G4,G5 --show`

| Metric | Result |
|---|---|
| Fact accuracy | 100% |
| Citation accuracy | 100% |
| Median latency | 3.21 seconds |
| P95 latency | 4.41 seconds |
| Questions within 10 seconds | 100% |
| Staff leaks | 0 |

Both G4 and G5 passed after the corrections.

## Validation scope

The targeted evaluation covers only two questions.
The complete evaluation must be rerun to confirm
that the fixes have not introduced regressions.

See [documented failures](FAILURES.md) for root causes and fixes.
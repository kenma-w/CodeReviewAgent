# Review quality evaluation

No live quality result is claimed. Automated checks use mocked providers and seeded
fixtures. Further paid calls are explicitly deferred until the user confirms.

The PRD target is at least 80% actionable precision over at least 50 manually
labelled PRs, including clean changes and misleading instructions inside code.
Label expected defects before inspecting model output; retain exact commits and
run configuration. Include Python and JavaScript/TypeScript cases.

After live testing is separately authorized, export the results and manually judge
every finding. Helpful findings must match concrete labelled defects. Duplicate,
speculative and style-only findings count as incorrect. Add newly verified defects
to the labels instead of leaving helpful findings unmatched. Inspect coverage
before treating a PR as clean.

The local scorer imports no network or application configuration clients:

```powershell
cd backend
uv run python -m app.evaluate ../docs/evaluation-example.json
```

The example has **synthetic judgements only** to demonstrate the format; it cannot
satisfy the real-PR target. For measured results use `kind: "real"` and unique case
IDs such as `owner/repository#123@commit`. Helpful findings must match distinct
`expected_defects` IDs. Each finding has a manual `verdict` and `location_valid`.
Set `complete` from actual coverage and `prompt_injection` for deliberate misleading
instructions. Record model/prompt/configuration versions in accompanying notes.

Metrics:

- Precision: helpful findings / all findings. Empty output has unknown precision.
- Recall: distinct matched defects / all labelled defects.
- Clean-PR false-positive rate: complete clean PRs with findings / complete clean
  PRs. Partial runs cannot establish clean coverage.
- Location validity, complete PR count, mean latency and total measured cost.

Latency/cost remain null unless every case supplies a measured value; missing
measurements are never reported as free or instantaneous. Use actual usage/billing
records rather than unverified price estimates.

`quality_target_met` requires real data, 50 complete PRs, clean/buggy cases, an
injection case, valid locations and at least 80% precision. It assesses this
evaluation target only. Compare prompt/threshold changes on a held-out set and
retain adjudication notes. Deployment readiness remains separate acceptance work.

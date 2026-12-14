# Can a RAG cache outlive a permission?

**Alejandro Montejo de Luna** · [Offline CI](https://github.com/alexmontejodeluna/enterprise-sql-rag-integration-api/actions/runs/49320194625) · [Results](results.json) · [Per-request trace](trace.csv) · [Tests](../test_answer_cache.py) · [MIT](LICENSE)

A travel assistant quotes a €30 taxi limit. Finance corrects the same document to €26 and keeps the reference. The citation still exists, the employee still has access, and a cache checking only that reference still returns €30. Filter [the trace](trace.csv) to case `11` at minute `2` to see all four decisions.

**Decision.** Recheck access and resolve the complete set of currently applicable sources before reusing a quote. If the set is empty or ambiguous, request human review. If the current snapshot cannot be read, stop serving cached answers. For a service that only returns a short excerpt, I would skip caching entirely. For a costly downstream generation step I would first run this check in shadow mode and measure end-to-end latency on actual traffic.

**En español.** El sistema compara cada respuesta guardada con la política vigente para esa empresa, rol y fecha de gasto. Intercambiar permisos entre documentos mantiene el total por rol y cambia qué información puede ver cada persona. Hay una segunda comprobación justo antes de aceptar una respuesta tardía.

![Correct and incorrect cached responses over 360 synthetic requests. Expiry alone yielded 190 correct and 49 incorrect hits. Citation checks gave 196 and 18, flushing gave 54 and 0, and verifying current evidence gave 208 and 0.](answer-cache.png)

**[Concurrent updates at handoff](HANDOFF.md)** · [Six policy changes](race.json) · [Receiver](acceptance.py)

The quote can also become invalid between the final check and the write. In a separate test of 161 synthetic handoffs, a conditional insert and one recheck kept all 152 valid quotes and held all 9 obsolete ones. This test ends at a local SQLite receipt.

## What was measured

Every strategy gets the same 360 requests. The [32 Spanish cases](../cases.csv), [8 controls](../controls.csv), [policies](../policies.csv), permissions and update schedule are **synthetic**. Each round submits the same 40 cases once, at 60-second intervals on a simulated clock. There are 242 answerable requests and 118 that require review. The SQL, in-memory cache and audit CLI run locally. This experiment caches exact extracts, with no free-form model generation. It measures reuse and correctness, without estimating latency, cost savings or model accuracy.

| Approach at a 10-minute TTL | All cache hits | Correct hits | Wrong responses | What it missed |
|---|---:|---:|---:|---|
| Expiry only | 239 | 190 | 49 | 13 revoked permissions, 18 withdrawn documents, 14 old texts and 4 conflicts |
| Recheck cited ID, current grant, approval and dates | 214 | 196 | 18 | 14 old texts and 4 conflicts |
| Flush everything after each catalogue change | 54 | 54 | 0 | Discards other tenants’ unaffected answers |
| Recheck current evidence and fingerprint the quote | 208 | 208 | 0 | Requires a fresh SQL read for every valid request |

A hit means a previously stored answer was served. Correctness requires both the reference and the verbatim text to match the fresh result, or a review on both sides. Counts are request events. **Nine distinct cases account for all 49 errors** in the expiry-only run. Repeats are correlated and the workload deliberately concentrates changes. The zeroes apply only to this replay.

**Sensitivity.** With expiry alone, a 5-minute lifetime yielded 20 errors, 2 minutes gave 5, and 1 minute gave none because every entry expired before the next request. The latter also produced zero reuse. [All lifetimes in seconds](results.json).

## Reproduce on a CPU

Use Python 3.12 with SQLite FTS5. Run from `examples/dated_policies`, the parent directory. No packages, network, GPU, external services or model weights are required for these commands.

```sh
python3 -m unittest -v test_answer_cache answer_cache.test_acceptance
python3 -m answer_cache.race --check
python3 -m answer_cache.replay --check
python3 -m answer_cache.replay --out my-new-results
python3 -m answer_cache.audit policies.csv < answer_cache/example.json
```

The check regenerates the JSON and all 1,440 trace rows. The export only writes to a new directory. The dedicated [workflow](../../../.github/workflows/answer-cache.yml) runs the replay and tests. The parent project's separate workflow also runs its own local model comparison. To rebuild the optional graphic on Windows, run `./answer_cache/chart.ps1 -OutputPath ./new-chart.png` in PowerShell with Segoe UI installed.

## How to reproduce the failures

| Minute | Cumulative change | Probe |
|---:|---|---|
| 0 | Warm the caches from the original catalogue | Match all 40 labels |
| 1 | Move the staff grant from the hotel policy to purchasing | 03 loses access and C2 gains it. The totals by tenant and role are unchanged |
| 2 | Change taxi reimbursement from €30 to €26 with the same ID | 11 and 12 catch stale text |
| 3 | Introduce a conflicting meal allowance | 07 and 08 must be held even though their old citation is still valid |
| 4 | Withdraw the current remittance policy | 27 and 28 require review |
| 5 | Retire the old meal policy | 07 and 08 can now quote €42 |
| 6 | Restore the original grants | C2 loses access again |
| 7–8 | No updates | Check reuse when the catalogue is stable |

The [replay](replay.py) checks the fresh SQLite FTS5 lookup against a separate in-memory join on every request. It also checks the initial decisions against the fixture labels. The join is specific to the Spanish vocabulary in these files. All caches use tenant, role, transaction date, exact question and build ID. Only positive answers are cached. Expiry runs from insertion and is never extended by a hit.

## Connect it to an application

- **At lookup**, obtain the tenant and role from a trusted identity provider and the event date from the transaction. An application must supply a current, consistent catalogue snapshot. The build identifier must change with the prompt, retrieval code or model.
- **Before returning a result**, call [`EvidenceCache.lookup`](cache.py). An `Answer` is reusable, `None` requires review, and a `Pending` holds the evidence for a new answer. Call `finish` with a fresh snapshot and refreshed identity after any slow operation. It accepts only the exact citation and quote. Propagate SQL failures to an unavailable or review path.
- **For an existing service**, send one proposed quote in the [example format](example.json) on standard input to [`answer_cache.audit`](audit.py) with a trusted CSV snapshot. Only the decision is printed. Exit 0 means PASS, 2 means REVIEW and 1 means invalid input or unavailable data. Treat any nonzero exit as a stop. The CLI checks a quote, not the identity of the caller.

## Limits before deployment

This is a single-process prototype with a bounded in-memory cache. Each request uses a snapshot. A change after the last check can still race delivery, and multiple replicas need coordinated versioning. The test for a late reply changes snapshots between lookup and completion, without a network race. The global flush baseline assumes perfect change notifications.

Cached quotes remain in process memory until eviction or expiry checks. Digest keys do not anonymise the content or implement erasure. The demo has no individual exceptions within a role, customer-specific answers or chat history. Exclude such requests or bind all relevant identity and conversation state. The cache cannot make stale upstream data fresh. Use only synthetic records in exported traces.

# The permission changed between the check and the write

**Alejandro Montejo de Luna** · [Receiver](acceptance.py) · [Experiment](race.py) · [Results](race.json) · [Tests](test_acceptance.py) · [MIT](LICENSE)

An employee can read a €120 hotel policy when the assistant prepares the answer. A second connection revokes the grant before the receiving application records that answer. Should the application still accept the original quote?

**Resultado en español.** En esta prueba local, comprobar el permiso y registrar la decisión en dos pasos independientes permitió aceptar nueve respuestas obsoletas. Condicionar la escritura a la versión revisada y volver a comprobar una vez conservó las 152 respuestas válidas y retuvo las nueve obsoletas. La prueba termina al registrar la decisión en SQLite. No se envió ninguna respuesta a usuarios reales.

## Forced update experiment

These are **161 synthetic handoffs per strategy**. They are a subset of transitions in the [original cache study](README.md), so do not sum them with the 360 requests in that study. Every trial deliberately schedules a change in the critical interval.

| Strategy | Valid accepted | Obsolete accepted | Valid held | Obsolete held |
|---|---:|---:|---:|---:|
| Check, then write without a revision condition | 152 | 9 | 0 | 0 |
| Require the same revision, stop on any change | 0 | 0 | 152 | 9 |
| Require the same revision, recheck once on change | **152** | **0** | **0** | **9** |

The second strategy blocks every trial by construction. The third lets a taxi policy correction stop the old taxi quote without blocking an unrelated hotel quote. This is a deterministic stress case. It cannot estimate how often races occur in a live system.

| Change committed by the other connection | Initially answerable | Cases that became invalid |
|---|---:|---|
| Swap staff access between hotel and purchasing | 29 | 03, 04 |
| Correct a taxi cap under the same ID | 28 | 11, 12 |
| Add a conflicting meal allowance | 28 | 07, 08 |
| Withdraw the current remittance rule | 26 | 27, 28 |
| Resolve the meal conflict | 24 | None |
| Restore the original grants | 26 | C2 |

For each transition, the replay warms the actual cache with the previous catalogue and keeps only quotes that were answerable then. Each strategy starts from the same prior data. A second thread commits the new snapshot through its own connection to the same temporary SQLite file. The first thread waits for that commit after its successful read and before the insert. No clock delays decide the order. The harness verifies the stored revision numbers and counts the receipts.

A separate in-memory join supplies the expected result. The tests also derive every affected case ID independently from [the earlier trace](trace.csv) using the combination of reference **and text**. Looking at IDs alone would miss both taxi corrections.

## Run locally

From `examples/dated_policies`, using the parent project's Python and SQLite FTS5 environment, run these offline commands.

```sh
python3 -m unittest -v answer_cache.test_acceptance
python3 -m answer_cache.race --check
```

The test suite also synchronizes two worker threads at their first write for each of eight operation IDs. A unique constraint allows exactly one receipt per ID. The second worker sees a duplicate. A different payload under the same operation returns a conflict. An additional test publishes a change on both attempts to confirm that the service stops retrying.

## Integration example

This example uses only synthetic inputs and an in-memory receiver.

```python
from contextlib import closing
from policy import Request, load
from answer_cache.acceptance import SCHEMA, connect, publish, Proposal, Receiver
from answer_cache.cache import Answer

request = Request.from_row(load("cases.csv")[2])
answer = Answer("NORTE-HOT-2", "El máximo reembolsable por noche de hotel es de 120 €.")
item = Proposal("expense-03", request, "quotes-v1", answer)

with closing(connect(":memory:")) as db, closing(Receiver(db)) as receiver:
    db.executescript(SCHEMA)
    publish(db, load("policies.csv"))
    assert receiver.accept(item) == "ACCEPTED"
    assert receiver.accept(item) == "DUPLICATE"
```

In an integration, authenticate the caller before constructing the request. Supply the trusted tenant, role and event date. Use a separate receiver and connection per worker. Only trusted publishers may append complete snapshots. A single SQLite database holds the immutable policy revisions and receipts. Provision the schema once and give each business operation a stable, tenant-scoped key.

- **ACCEPTED** records one local decision at the revision used to verify the quote.
- **REVIEW** means the submitted quote is no longer uniquely supported or no longer permitted.
- **RETRY** means the revision changed again. Defer the job with a bounded policy.
- **DUPLICATE** and **CONFLICT** create no new receipt. A conflict requires operator review.
- On a database or validation exception, stop. A previous receipt never grants permission to show a cached quote.

## Deployment boundary

The conditional insert reads the current revision and writes the receipt in one SQLite statement. Only the decision is atomic. A later network send, an identity change outside the catalogue, a lagging upstream feed or a remote ERP requires its own control. The caller must handle SQLite contention and refresh identity at the receiving boundary. The receiver expects a trusted, complete catalogue and cannot detect missing upstream records.

The receipt contains digests and revision numbers. Digests do not provide anonymity. The full synthetic policy history stays in the test database for the duration of a run. A real service needs an explicit retention policy and access controls. This prototype loads full snapshots and measures correctness only. Benchmark memory, lock contention and latency on representative workloads before choosing it.

[SQLite transaction semantics](https://www.sqlite.org/lang_transaction.html) · [Conditional inserts](https://www.sqlite.org/lang_insert.html) · [SQLite conflict handling](https://www.sqlite.org/lang_upsert.html)

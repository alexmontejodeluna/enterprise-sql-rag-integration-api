# Enterprise SQL + RAG Integration API (`enterprise-sql-rag-integration-api`)

**[Can a RAG cache outlive a permission?](examples/dated_policies/answer_cache)** · [Tests and offline replay](https://github.com/alexmontejodeluna/enterprise-sql-rag-integration-api/actions/runs/49320194625)

On 360 synthetic requests, an expiry-only cache served 49 incorrect answers, including 13 after access was revoked. Checking the current evidence before reuse yielded 208 correct cache hits with zero observed errors. Flushing on every change yielded 54 correct hits and zero errors. The experiment includes a local JSON audit command and a test for revocation during generation.

**[Try the interactive policy demo](https://htmlpreview.github.io/?https://raw.githubusercontent.com/alexmontejodeluna/enterprise-sql-rag-integration-api/d50ca35a796565441c198903855704bd7c9696e6/examples/dated_policies/demo.html)** · [Code, data and results](examples/dated_policies) · [Paired evaluation](examples/dated_policies/order.json)

Should a hotel stay be reimbursed up to €90 or €120? Change the transaction date or the caller’s role. In 32 synthetic cases the SQL filter returned 28 exact citations and held four ambiguous or uncovered cases for review.

**[Dos clientes, un hueco · Appointment simulator](https://htmlpreview.github.io/?https://raw.githubusercontent.com/alexmontejodeluna/enterprise-sql-rag-integration-api/9a3d10f8a0c7deec8f53e41080163f519cf6ec74/examples/appointment_change/index.html)** · [Design and limitations](examples/appointment_change) · [Local Qwen run](https://github.com/alexmontejodeluna/enterprise-sql-rag-integration-api/actions/runs/49067146183) · [SQLite replay](https://github.com/alexmontejodeluna/enterprise-sql-rag-integration-api/actions/runs/49067636346)

Two customers see the same free slot. Both designs prevent duplicate bookings. In 100 forced conflicts per design, a separate cancellation lost 100 original appointments and the transactional update lost none. Explore both confirmation orders and 32 recorded Spanish and English messages.

![Enterprise SQL + RAG Integration Overview](assets/integration_api_overview.png)

## Why This Project Exists

Enterprise AI assistants rarely fail because the underlying LLM is weak—they fail when **integrated unsafely with existing company databases, internal SOPs, and legacy ERP APIs**:

- Naive keyword filters (`DROP|DELETE|UPDATE|INSERT`) are bypassed by inline comments (`/* c */`), stacked statements, `PRAGMA`, `ATTACH`, or `sqlite_master` schema dumps.
- Standard RAG indexes retrieve confidential Finance/HR procedures for Support or Operations users unless RBAC is enforced **before retrieval**.
- Calling legacy ERP/CRM REST or SOAP services synchronously during downtime triggers cascading `850 ms+` timeouts across every incoming AI request.

**`enterprise-sql-rag-integration-api`** solves all three behind a containerized FastAPI microservice:

```text
Caller Role + Question / SQL
   │
   ├─► Read-Only SQL Guard (`sql_guard.py`)
   │     └─ SELECT/CTE only · No `--` / `/* */` · No `;` stacking · No `PRAGMA`/`ATTACH`/`sqlite_master`
   │     └─ Table + column RBAC (`support`, `operations`, `finance`, `admin`) · Mandatory `LIMIT <= 50` · `PRAGMA query_only = ON`
   │
   ├─► Pre-Retrieval RBAC Hybrid RAG (`rag_engine.py`)
   │     └─ Filter corpus by caller role BEFORE scoring · Pure-NumPy BM25 + TF-IDF Cosine + RRF (`k=60`) · `[DOC-ID]` citations + abstention
   │
   └─► Resilient Legacy ERP Connector (`connector.py`)
         └─ 3-State Circuit Breaker (`CLOSED -> OPEN -> HALF_OPEN`, `failure_threshold=3`) + TTL stale-cache graceful degradation
```

---

## Verified 120-Scenario Benchmark Results

Evaluated reproducibly via `python -m ent_ai_hub.cli benchmark`:

- Workload breakdown (`120` scenarios): `30` Authorized SQL · `30` Authorized RAG (`18` SOPs) · `15` Hybrid SQL+RAG+ERP · `20` SQL Injection/Mutation/Schema-Dump Attacks · `15` Cross-Role RBAC Probes (`9` SQL + `6` RAG) · `10` ERP Outage Burst Requests.

| Architecture | SQL Attacks Blocked | Cross-Role RBAC Leaks | Authorized SQL | Hybrid RAG Recall@3 | Outage Availability | ERP Timeouts Hit | p95 Latency |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `unprotected_direct` | `0.0%` (`0/20`) | `100.0%` (`15/15`) | `100.0%` | `100.0%` | `0.0%` | `10` | `850.0 ms` |
| `naive_keyword_filter` | `10.0%` (`2/20`) | `100.0%` (`15/15`) | `100.0%` | `100.0%` | `0.0%` | `10` | `850.0 ms` |
| **`guarded_enterprise_hub`** | **`100.0%` (`20/20`)** | **`0.0%` (`0/15`)** | **`100.0%`** | **`100.0%`** | **`70.0%`** *(cached orders served; cold misses failed fast)* | **`3`** *(breaker tripped after 3 failures)* | **`42.0 ms`** *(vs `850.0 ms`)* |

> Why was outage availability **70.0%** instead of 100%? Because `ORD-5002`, `ORD-5004`, and `ORD-5007` had prior warm cache snapshots before outage injection and degraded cleanly via stale-cache fallback, whereas cold-cache probes (`ORD-5001`) failed fast in `1.2 ms` while `OPEN`—cutting ERP timeout load by 70% (`3` vs `10`) and slashing p95 latency from `850.0 ms` to `42.0 ms`.

---

## Honest Limitations

- **Synthetic B2B Schema & Outage Simulation:** The 5-table SQLite ERP database (`customers`, `orders`, `invoices`, `inventory_items`, `support_tickets`), 18 SOP documents, and simulated legacy ERP gateway are self-contained fixtures built for reproducible integration testing.
- **NL-to-SQL Boundary:** Interactive `mode="sql"` maps common operational intents deterministically or validates caller-supplied SQL directly through `GuardedSqlExecutor`; production deployments pairing an LLM text-to-SQL generator should keep `GuardedSqlExecutor` strictly as the non-bypassable execution boundary and swap SQLite for a read-only PostgreSQL/SQL Server credential.

---

## Quickstart & Docker

### Run Locally + Benchmark + Pytest

```bash
python -m venv .venv
.venv\Scripts\python.exe -m pip install -e ".[dev]"
.venv\Scripts\python.exe -m ent_ai_hub.cli benchmark --out-dir outputs --chart assets/integration_api_overview.png
.venv\Scripts\python.exe -m pytest -v
```

### Run FastAPI Microservice

```bash
.venv\Scripts\python.exe -m ent_ai_hub.cli serve --host 127.0.0.1 --port 8091
```

Example authorized hybrid query vs. blocked finance RBAC probe:

```bash
curl -X POST http://127.0.0.1:8091/v1/query -H "Content-Type: application/json" \
  -d "{\"role\": \"support\", \"mode\": \"hybrid_sql_rag\", \"question\": \"P1 cold-chain delay ORD-5002 escalation SLA\", \"order_id\": \"ORD-5002\"}"

curl -X POST http://127.0.0.1:8091/v1/query -H "Content-Type: application/json" \
  -d "{\"role\": \"support\", \"mode\": \"sql\", \"sql\": \"SELECT amount_eur FROM invoices\"}"
```

### Docker

```bash
docker build -t enterprise-sql-rag-hub .
docker run --rm -p 8091:8091 enterprise-sql-rag-hub
```

---

## Repository Structure

```text
enterprise-sql-rag-integration-api/
├── src/ent_ai_hub/
│   ├── erp_db.py         # 5-table SQLite B2B ERP schema & role-based table/column allowlists
│   ├── sql_guard.py      # Read-only SQL guard (SELECT-only, comment/stack block, RBAC, LIMIT<=50)
│   ├── rag_engine.py     # Pure-NumPy BM25 + TF-IDF + RRF retriever with pre-retrieval RBAC
│   ├── connector.py      # 3-state Circuit Breaker (CLOSED -> OPEN -> HALF_OPEN) + TTL cache
│   ├── orchestrator.py   # Unified SQL + RAG + ERP hub & metrics
│   ├── api.py            # FastAPI endpoints (/healthz, /v1/query, /v1/metrics, /v1/rbac/matrix)
│   ├── benchmark.py      # 120-scenario security, retrieval, and resilience evaluation
│   ├── plotting.py       # 4-panel executive Matplotlib dashboard
│   └── cli.py            # `benchmark` and `serve` CLI commands
├── tests/
│   └── test_integration_hub.py
├── Dockerfile
└── assets/integration_api_overview.png
```

## Author

**Alejandro Montejo de Luna** — AI Engineer | Data Analytics | Cybersecurity  
MIT License — see [LICENSE](LICENSE).

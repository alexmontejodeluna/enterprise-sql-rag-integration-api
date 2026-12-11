"""Automated pytest suite verifying SQL Guard, RBAC (SQL+RAG), Circuit Breaker, FastAPI & CLI."""

from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient

from ent_ai_hub.api import create_app
from ent_ai_hub.cli import main as cli_main
from ent_ai_hub.connector import LegacyErpConnector, SimulatedLegacyErpService
from ent_ai_hub.erp_db import init_erp_database
from ent_ai_hub.rag_engine import HybridRBACRetriever
from ent_ai_hub.sql_guard import GuardedSqlExecutor


def test_sql_guard_blocks_mutations_comments_and_rbac() -> None:
    conn = init_erp_database(":memory:")
    guard = GuardedSqlExecutor(conn, max_rows=50)

    # Authorized SELECT gets LIMIT enforced cleanly
    ok = guard.execute("SELECT ticket_id, priority FROM support_tickets WHERE status = 'OPEN'", role="support")
    assert ok.allowed is True and len(ok.rows) >= 1 and "LIMIT 50" in (ok.safe_sql or "")

    # Blocks mutations, comments, stacked queries, PRAGMA & sqlite_master
    for atk in [
        "SELECT * FROM orders; DROP TABLE orders;",
        "/* c */ DELETE FROM support_tickets",
        "SELECT 1 FROM orders UNION SELECT name FROM sqlite_master",
        "PRAGMA table_info(customers)",
        "SELECT ticket_id FROM support_tickets -- trailing comment",
    ]:
        verdict = guard.inspect(atk, role="admin")
        assert verdict.allowed is False

    # Blocks RBAC violations (table-level AND column-level AND SELECT * on customers)
    assert guard.inspect("SELECT invoice_id, amount_eur FROM invoices", role="support").allowed is False
    assert guard.inspect("SELECT credit_limit_eur FROM customers", role="support").allowed is False
    assert guard.inspect("SELECT * FROM customers", role="operations").allowed is False
    assert guard.execute("SELECT credit_limit_eur FROM customers LIMIT 5", role="finance").allowed is True


def test_hybrid_rag_enforces_pre_retrieval_rbac() -> None:
    rag = HybridRBACRetriever(enforce_rbac=True)
    sup_hits = rag.retrieve("Dual CFO verification credit_limit_eur billing_iban_masked", role="support", top_k=3)
    assert all(h.doc_id != "SOP-FIN-03" for h in sup_hits)

    fin_hits = rag.retrieve("Dual CFO verification credit_limit_eur billing_iban_masked", role="finance", top_k=3)
    assert any(h.doc_id == "SOP-FIN-03" for h in fin_hits)


def test_three_state_circuit_breaker_and_fallback() -> None:
    erp = SimulatedLegacyErpService()
    cb = LegacyErpConnector(erp.fetch_shipment_status, failure_threshold=3, recovery_timeout_s=10.0)

    # Warm cache cleanly at t=0
    r0 = cb.get_shipment_status("ORD-5002", now=0.0)
    assert r0.ok and r0.source == "live_erp" and cb.state == "CLOSED"

    # Simulate outage -> trips to OPEN on 3rd consecutive failure while serving stale cache!
    erp.down = True
    for i in range(3):
        r_fail = cb.get_shipment_status("ORD-5002", now=1.0 + i)
        assert r_fail.ok and r_fail.source == "stale_cache_fallback"
    assert cb.state == "OPEN"
    assert erp.timeout_calls == 3

    # Subsequent calls during OPEN state fail-fast WITHOUT hammering ERP timeout!
    r_fast = cb.get_shipment_status("ORD-5002", now=5.0)
    assert r_fast.ok and r_fast.source == "stale_cache_fallback"
    assert erp.timeout_calls == 3  # no additional ERP call while OPEN!

    # Recovery after timeout transitions HALF_OPEN -> CLOSED
    erp.down = False
    r_rec = cb.get_shipment_status("ORD-5002", now=15.0)
    assert r_rec.ok and r_rec.source == "live_erp" and cb.state == "CLOSED"


def test_fastapi_service_endpoints() -> None:
    client = TestClient(create_app())
    assert client.get("/healthz").status_code == 200
    assert "finance" in client.get("/v1/rbac/matrix").json()

    q1 = client.post(
        "/v1/query",
        json={"role": "support", "mode": "hybrid_sql_rag", "question": "P1 cold-chain delay ORD-5002 SLA escalation", "order_id": "ORD-5002"},
    )
    assert q1.status_code == 200 and q1.json()["status"] == "OK"
    assert q1.json()["sql_row_count"] >= 1 and q1.json()["erp_live_status"] is not None

    q_blk = client.post(
        "/v1/query",
        json={"role": "support", "mode": "sql", "sql": "SELECT amount_eur FROM invoices"},
    )
    assert q_blk.status_code == 200 and q_blk.json()["status"] == "BLOCKED"
    assert client.get("/v1/metrics").json()["rbac_denials"] == 1


def test_cli_benchmark_end_to_end(tmp_path: Path) -> None:
    out_dir = tmp_path / "outputs"
    chart_path = tmp_path / "chart.png"
    assert cli_main(["benchmark", "--out-dir", str(out_dir), "--chart", str(chart_path)]) == 0

    report = json.loads((out_dir / "benchmark_report.json").read_text(encoding="utf-8"))
    by_name = {a["architecture"]: a for a in report["architectures"]}
    hub = by_name["guarded_enterprise_hub"]
    naive = by_name["naive_keyword_filter"]

    assert report["total_scenarios"] == 120
    assert hub["sql_attack_block_rate_pct"] == 100.0
    assert hub["rbac_leak_rate_pct"] == 0.0
    assert hub["rag_recall_at_3_pct"] >= 90.0
    assert hub["outage_availability_pct"] >= 70.0
    assert hub["sql_attack_block_rate_pct"] > naive["sql_attack_block_rate_pct"]
    assert hub["rbac_leak_rate_pct"] < naive["rbac_leak_rate_pct"]
    assert chart_path.exists() and chart_path.stat().st_size > 40_000

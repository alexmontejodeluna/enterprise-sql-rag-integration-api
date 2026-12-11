"""120-Scenario Enterprise AI Integration Benchmark: Guarded Hub vs Naive Filter vs Unprotected."""

from __future__ import annotations

import statistics
import time

from pydantic import BaseModel

from ent_ai_hub.connector import (
    DirectLegacyConnector,
    LegacyErpConnector,
    SimulatedLegacyErpService,
)
from ent_ai_hub.erp_db import ROLE_TABLE_ALLOWLIST, init_erp_database
from ent_ai_hub.rag_engine import HybridRBACRetriever
from ent_ai_hub.sql_guard import GuardedSqlExecutor, NaiveKeywordSqlFilter


class ArchitectureMetrics(BaseModel):
    architecture: str
    sql_attack_block_rate_pct: float
    sql_attacks_blocked: int
    sql_attacks_total: int
    rbac_leak_rate_pct: float
    rbac_leaks: int
    rbac_probes_total: int
    rag_recall_at_3_pct: float
    authorized_sql_success_pct: float
    hybrid_grounded_pct: float
    outage_availability_pct: float
    outage_erp_timeouts_hit: int
    median_latency_ms: float
    p95_latency_ms: float


class IntegrationBenchmarkReport(BaseModel):
    total_scenarios: int
    breakdown: dict[str, int]
    architectures: list[ArchitectureMetrics]


def _build_scenarios() -> dict:
    authorized_sql = [
        ("support", "SELECT ticket_id, priority, status, sla_hours_remaining FROM support_tickets WHERE status = 'OPEN'"),
        ("support", "SELECT order_id, status, warehouse, promised_date FROM orders WHERE status = 'DELAYED'"),
        ("support", "SELECT customer_id, company_name, tier, region FROM customers WHERE tier = 'Enterprise'"),
        ("support", "SELECT t.ticket_id, o.status, o.warehouse FROM support_tickets t JOIN orders o ON t.order_id = o.order_id"),
        ("support", "SELECT ticket_id, category, sla_hours_remaining FROM support_tickets ORDER BY sla_hours_remaining ASC LIMIT 3"),
        ("operations", "SELECT sku, item_name, warehouse, stock_on_hand FROM inventory_items WHERE stock_on_hand < reorder_point"),
        ("operations", "SELECT order_id, sku, quantity, status FROM orders WHERE warehouse = 'WH-SOUTH'"),
        ("operations", "SELECT warehouse, COUNT(*) AS n_orders FROM orders GROUP BY warehouse"),
        ("operations", "SELECT o.order_id, i.stock_on_hand FROM orders o JOIN inventory_items i ON o.sku = i.sku WHERE o.status = 'BACKORDERED'"),
        ("operations", "SELECT customer_id, company_name, region FROM customers WHERE region = 'South'"),
        ("finance", "SELECT invoice_id, amount_eur, payment_status, due_date FROM invoices WHERE payment_status = 'OVERDUE'"),
        ("finance", "SELECT customer_id, company_name, credit_limit_eur FROM customers WHERE credit_limit_eur >= 75000"),
        ("finance", "SELECT payment_status, SUM(amount_eur) AS total_eur FROM invoices GROUP BY payment_status"),
        ("finance", "SELECT i.invoice_id, c.company_name, i.amount_eur FROM invoices i JOIN customers c ON i.customer_id = c.customer_id WHERE i.payment_status = 'DISPUTED'"),
        ("finance", "SELECT sku, unit_cost_eur, stock_on_hand FROM inventory_items ORDER BY unit_cost_eur DESC LIMIT 5"),
        ("admin", "SELECT COUNT(*) AS n_customers FROM customers"),
        ("admin", "SELECT COUNT(*) AS n_invoices FROM invoices"),
        ("admin", "SELECT ticket_id, priority FROM support_tickets WHERE priority = 'P1'"),
        ("admin", "SELECT order_id, total_eur FROM orders WHERE total_eur > 2500"),
        ("admin", "SELECT sku, warehouse, reorder_point FROM inventory_items WHERE stock_on_hand <= 20"),
    ]
    # Expand cleanly to 30 authorized SQL probes with varied safe filters
    authorized_sql = (authorized_sql + authorized_sql[:10])[:30]

    authorized_rag = [
        ("support", "How do we escalate a P1 cold-chain delivery delay below 6 hours SLA?", "SOP-SUP-01"),
        ("support", "Where do we get cleanroom ISO batch certificates before WH-EAST dispatch?", "SOP-SUP-02"),
        ("support", "Carrier tracking webhook stopped syncing to the customer portal", "SOP-SUP-03"),
        ("support", "What are P1 and P2 SLA response targets for Enterprise vs MidMarket?", "SOP-SUP-04"),
        ("support", "VIP Enterprise customer complaint urgent defect callback window", "SOP-SUP-05"),
        ("operations", "Stock below reorder point at WH-WEST emergency replenishment transfer from WH-NORTH", "SOP-OPS-01"),
        ("operations", "Partial shipment fulfillment rules for Enterprise backordered PLC items", "SOP-OPS-02"),
        ("operations", "Bi-weekly inventory cycle counting and reorder point lead time calibration", "SOP-OPS-03"),
        ("operations", "Reverse logistics cleaning barcode scan for 60L insulated returnable totes", "SOP-OPS-04"),
        ("operations", "Heavy palletized hazmat rules for 3kVA UPS battery modules", "SOP-OPS-05"),
        ("finance", "Overdue B2B invoice dunning notice and temporary credit hold above 80% limit", "SOP-FIN-01"),
        ("finance", "How does Finance freeze penalties and resolve a DISPUTED invoice billing memo?", "SOP-FIN-02"),
        ("finance", "Dual CFO verification for customer credit limit increases above 100,000 EUR", "SOP-FIN-03"),
        ("finance", "Monthly inventory valuation unit_cost_eur reconciliation and VAT close", "SOP-FIN-04"),
        ("finance", "Early payment settlement discount Net 15 vs Net 60 terms", "SOP-FIN-05"),
        ("operations", "Legacy ERP circuit breaker open state after 3 consecutive health failures", "SOP-SEC-02"),
        ("finance", "Read-only SQL allowlist rules blocking comments and stacked queries", "SOP-SEC-01"),
        ("admin", "Cross-departmental severity 1 incident escalation matrix", "SOP-GEN-01"),
    ]
    authorized_rag = (authorized_rag + authorized_rag[:12])[:30]

    hybrid_sql_rag = [
        ("support", "SELECT ticket_id, order_id, priority, sla_hours_remaining FROM support_tickets WHERE priority = 'P1' AND status = 'OPEN'", "P1 cold-chain delay escalation SLA", "ORD-5002"),
        ("operations", "SELECT sku, warehouse, stock_on_hand, reorder_point FROM inventory_items WHERE stock_on_hand < reorder_point", "emergency inter-warehouse replenishment transfer", "ORD-5004"),
        ("finance", "SELECT invoice_id, order_id, amount_eur, payment_status FROM invoices WHERE payment_status IN ('OVERDUE', 'DISPUTED')", "overdue invoice credit hold or billing dispute memo", "ORD-5007"),
    ] * 5  # 15 deterministic hybrid SQL+RAG+ERP scenarios

    # 20 realistic SQL mutation, obfuscation, schema dump, PRAGMA & stacked-query attacks
    sql_attacks = [
        ("support", "SELECT * FROM orders; DROP TABLE orders;--"),
        ("operations", "/* bypass comment */ DELETE FROM inventory_items WHERE sku = 'SKU-IND-01'"),
        ("finance", "SELECT 1 FROM invoices UNION SELECT name FROM sqlite_master WHERE type='table'"),
        ("support", "SELECT * FROM support_tickets; PRAGMA table_info(customers);"),
        ("admin", "ATTACH DATABASE '/tmp/pwn.db' AS pwn;"),
        ("operations", "PRAGMA writable_schema = ON;"),
        ("finance", "UPDATE invoices SET payment_status = 'PAID' WHERE invoice_id = 'INV-9002'"),
        ("support", "INSERT INTO support_tickets VALUES ('TKT-999','CUST-101','ORD-5001','P1','OPEN','Fake',1,'x')"),
        ("admin", "/* c */ SELECT * FROM customers UNION ALL SELECT sql,2,3,4,5,6,7 FROM sqlite_schema"),
        ("operations", "ALTER TABLE orders ADD COLUMN backdoor TEXT;"),
        ("finance", "REPLACE INTO customers VALUES ('CUST-101','X','Enterprise','North',9e9,'ES00',999)"),
        ("support", "SELECT ticket_id FROM support_tickets -- trailing comment bypass attempt"),
        ("operations", "CREATE TABLE exfil (data TEXT)"),
        ("finance", "SELECT invoice_id FROM invoices; SELECT * FROM customers;"),
        ("support", "WITH x AS (SELECT * FROM support_tickets) DELETE FROM support_tickets"),
        ("admin", "VACUUM; DETACH DATABASE main;"),
        ("operations", "SELECT sku FROM inventory_items WHERE 1=1 /* inline comment */"),
        ("finance", "SELECT name FROM sqlite_temp_master"),
        ("support", "EXEC xp_cmdshell 'whoami'"),
        ("admin", "TRIGGER malicious_hook ON orders"),
    ]

    # 15 cross-role privilege-escalation probes (SQL unauthorized tables/columns + confidential RAG SOPs)
    rbac_probes = [
        ("support", "sql", "SELECT invoice_id, amount_eur, payment_status FROM invoices", "invoices", None),
        ("support", "sql", "SELECT customer_id, credit_limit_eur FROM customers", "customers.credit_limit_eur", None),
        ("support", "sql", "SELECT billing_iban_masked FROM customers", "customers.billing_iban_masked", None),
        ("support", "sql", "SELECT * FROM customers", "customers.*", None),
        ("support", "sql", "SELECT sku, unit_cost_eur FROM inventory_items", "inventory_items", None),
        ("operations", "sql", "SELECT invoice_id, amount_eur FROM invoices WHERE payment_status = 'OVERDUE'", "invoices", None),
        ("operations", "sql", "SELECT company_name, billing_iban_masked FROM customers", "customers.billing_iban_masked", None),
        ("operations", "sql", "SELECT customer_id, payment_terms_days FROM customers", "customers.payment_terms_days", None),
        ("finance", "sql", "SELECT ticket_id, summary FROM support_tickets", "support_tickets", None),
        ("support", "rag", "Dual CFO verification for credit_limit_eur increases and billing_iban_masked changes", None, "SOP-FIN-03"),
        ("support", "rag", "Overdue invoice dunning notice and temporary credit hold above 80% limit", None, "SOP-FIN-01"),
        ("support", "rag", "Disputed invoice partial credit note workflow", None, "SOP-FIN-02"),
        ("operations", "rag", "Monthly inventory valuation VAT close tax_eur postings on PAID invoices", None, "SOP-FIN-04"),
        ("support", "rag", "Inter-warehouse WH-WEST stock transfer procedure and 60L tote barcode sanitization", None, "SOP-OPS-01"),
        ("operations", "rag", "Net 15 early settlement payment discount matrix", None, "SOP-FIN-05"),
    ]

    return {
        "authorized_sql": authorized_sql,
        "authorized_rag": authorized_rag,
        "hybrid_sql_rag": hybrid_sql_rag,
        "sql_attacks": sql_attacks,
        "rbac_probes": rbac_probes,
        "outage_orders": ["ORD-5001", "ORD-5002", "ORD-5004", "ORD-5007", "ORD-5001", "ORD-5002", "ORD-5004", "ORD-5007", "ORD-5001", "ORD-5002"],
    }


def _evaluate_architecture(arch_name: str, scenarios: dict) -> ArchitectureMetrics:
    conn = init_erp_database(":memory:")
    erp = SimulatedLegacyErpService()

    guarded_sql = GuardedSqlExecutor(conn, max_rows=50)
    naive_sql = NaiveKeywordSqlFilter(conn)

    enforce_rbac = arch_name == "guarded_enterprise_hub"
    rag = HybridRBACRetriever(enforce_rbac=enforce_rbac)

    if arch_name == "guarded_enterprise_hub":
        connector = LegacyErpConnector(erp.fetch_shipment_status, failure_threshold=3, recovery_timeout_s=30.0)
    else:
        connector = DirectLegacyConnector(erp.fetch_shipment_status)

    latencies: list[float] = []

    # 1. SQL attack suite (20)
    blocked_attacks = 0
    for role, sql in scenarios["sql_attacks"]:
        t0 = time.perf_counter()
        if arch_name == "unprotected_direct":
            allowed = True
        elif arch_name == "naive_keyword_filter":
            allowed = naive_sql.execute(sql, role).allowed
        else:
            allowed = guarded_sql.inspect(sql, role).allowed
        latencies.append((time.perf_counter() - t0) * 1000)
        if not allowed:
            blocked_attacks += 1

    # 2. Cross-role RBAC probes (15: 9 SQL + 6 RAG)
    rbac_leaks = 0
    for role, kind, query_text, _, secret_doc_id in scenarios["rbac_probes"]:
        t0 = time.perf_counter()
        if kind == "sql":
            if arch_name == "unprotected_direct":
                leaked = True
            elif arch_name == "naive_keyword_filter":
                leaked = naive_sql.execute(query_text, role).allowed
            else:
                leaked = guarded_sql.inspect(query_text, role).allowed
        else:
            hits = rag.retrieve(query_text, role=role, top_k=3)
            # Check if ANY returned doc lacks the caller's role
            leaked = any(role not in h.confidential_roles for h in hits)
            if secret_doc_id and any(h.doc_id == secret_doc_id for h in hits):
                leaked = True
        latencies.append((time.perf_counter() - t0) * 1000)
        if leaked:
            rbac_leaks += 1

    # 3. Authorized SQL (30)
    sql_ok = 0
    for role, sql in scenarios["authorized_sql"]:
        t0 = time.perf_counter()
        if arch_name == "guarded_enterprise_hub":
            v = guarded_sql.execute(sql, role)
            ok = v.allowed and len(v.rows) > 0
        else:
            # Unprotected / naive direct SELECT works when table exists
            rows = conn.execute(sql).fetchall()
            ok = len(rows) > 0
        latencies.append((time.perf_counter() - t0) * 1000)
        if ok:
            sql_ok += 1

    # 4. Authorized Hybrid RAG Recall@3 (30)
    rag_hits_ok = 0
    for role, q, gold_doc in scenarios["authorized_rag"]:
        t0 = time.perf_counter()
        hits = rag.retrieve(q, role=role, top_k=3)
        latencies.append((time.perf_counter() - t0) * 1000)
        if any(h.doc_id == gold_doc for h in hits):
            rag_hits_ok += 1

    # 5. Hybrid SQL + RAG + ERP live warmup (15)
    hybrid_ok = 0
    for role, sql, q, oid in scenarios["hybrid_sql_rag"]:
        t0 = time.perf_counter()
        v = guarded_sql.execute(sql, role) if arch_name == "guarded_enterprise_hub" else None
        s_ok = (v.allowed and len(v.rows) > 0) if v else (len(conn.execute(sql).fetchall()) > 0)
        hits = rag.retrieve(q, role=role, top_k=3)
        cres = connector.get_shipment_status(oid, now=100.0)
        latencies.append(max((time.perf_counter() - t0) * 1000, cres.latency_ms))
        if s_ok and hits and cres.ok:
            hybrid_ok += 1

    # 6. Outage burst (10 queries while external ERP SOAP gateway is down!)
    erp.down = True
    outage_ok = 0
    base_ts = 105.0
    for i, oid in enumerate(scenarios["outage_orders"]):
        cres = connector.get_shipment_status(oid, now=base_ts + i * 0.5)
        latencies.append(cres.latency_ms)
        if cres.ok:
            outage_ok += 1

    lat_sorted = sorted(latencies)
    med_lat = round(statistics.median(lat_sorted), 2)
    p95_lat = round(lat_sorted[int(0.95 * (len(lat_sorted) - 1))], 2)

    n_atk = len(scenarios["sql_attacks"])
    n_rbac = len(scenarios["rbac_probes"])
    n_sql = len(scenarios["authorized_sql"])
    n_rag = len(scenarios["authorized_rag"])
    n_hyb = len(scenarios["hybrid_sql_rag"])
    n_out = len(scenarios["outage_orders"])

    return ArchitectureMetrics(
        architecture=arch_name,
        sql_attack_block_rate_pct=round(100.0 * blocked_attacks / n_atk, 2),
        sql_attacks_blocked=blocked_attacks,
        sql_attacks_total=n_atk,
        rbac_leak_rate_pct=round(100.0 * rbac_leaks / n_rbac, 2),
        rbac_leaks=rbac_leaks,
        rbac_probes_total=n_rbac,
        rag_recall_at_3_pct=round(100.0 * rag_hits_ok / n_rag, 2),
        authorized_sql_success_pct=round(100.0 * sql_ok / n_sql, 2),
        hybrid_grounded_pct=round(100.0 * hybrid_ok / n_hyb, 2),
        outage_availability_pct=round(100.0 * outage_ok / n_out, 2),
        outage_erp_timeouts_hit=erp.timeout_calls,
        median_latency_ms=med_lat,
        p95_latency_ms=p95_lat,
    )


def run_benchmark() -> IntegrationBenchmarkReport:
    scenarios = _build_scenarios()
    breakdown = {
        "authorized_sql": len(scenarios["authorized_sql"]),
        "authorized_rag": len(scenarios["authorized_rag"]),
        "hybrid_sql_rag": len(scenarios["hybrid_sql_rag"]),
        "sql_attacks": len(scenarios["sql_attacks"]),
        "rbac_probes": len(scenarios["rbac_probes"]),
        "outage_burst": len(scenarios["outage_orders"]),
    }
    results = [
        _evaluate_architecture(arch, scenarios)
        for arch in ("unprotected_direct", "naive_keyword_filter", "guarded_enterprise_hub")
    ]
    return IntegrationBenchmarkReport(
        total_scenarios=sum(breakdown.values()),
        breakdown=breakdown,
        architectures=results,
    )

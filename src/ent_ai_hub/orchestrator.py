"""Unified Enterprise AI Integration Orchestrator (SQL + RBAC RAG + Resilient ERP Connector)."""

from __future__ import annotations

import re
import sqlite3
import time
from collections import Counter
from dataclasses import dataclass, field

from ent_ai_hub.connector import LegacyErpConnector, SimulatedLegacyErpService
from ent_ai_hub.erp_db import ROLE_ALLOWED_CUSTOMER_COLUMNS, ROLE_TABLE_ALLOWLIST, VALID_ROLES, init_erp_database
from ent_ai_hub.rag_engine import HybridRBACRetriever, RagHit
from ent_ai_hub.sql_guard import GuardedSqlExecutor

_ORDER_ID_RE = re.compile(r"\b(ORD-\d{4})\b", re.IGNORECASE)


@dataclass(frozen=True)
class IntegrationResponse:
    mode: str
    role: str
    status: str  # "OK" | "BLOCKED" | "DEGRADED_FALLBACK" | "ABSTAINED"
    answer: str
    sql_used: str | None = None
    sql_rows: list[dict] = field(default_factory=list)
    citations: list[dict] = field(default_factory=list)
    erp_live_status: dict | None = None
    circuit_state: str = "CLOSED"
    latency_ms: float = 0.0


class EnterpriseAIIntegrationHub:
    """Central integration engine connecting LLMs/apps safely to ERP SQL, internal SOPs, and legacy APIs."""

    def __init__(
        self,
        conn: sqlite3.Connection | None = None,
        erp_service: SimulatedLegacyErpService | None = None,
    ) -> None:
        self.conn = conn or init_erp_database(":memory:")
        self.erp_service = erp_service or SimulatedLegacyErpService()
        self.sql_guard = GuardedSqlExecutor(self.conn, max_rows=50)
        self.rag = HybridRBACRetriever(enforce_rbac=True)
        self.connector = LegacyErpConnector(self.erp_service.fetch_shipment_status, failure_threshold=3)

        self.total_queries = 0
        self.sql_attacks_blocked = 0
        self.rbac_denials = 0
        self.fallback_responses = 0
        self.mode_counts: Counter[str] = Counter()

    def query(
        self,
        *,
        role: str,
        question: str = "",
        sql: str | None = None,
        mode: str = "auto",
        order_id: str | None = None,
    ) -> IntegrationResponse:
        t0 = time.perf_counter()
        self.total_queries += 1
        self.mode_counts[mode] += 1

        if role not in VALID_ROLES:
            self.rbac_denials += 1
            return IntegrationResponse(mode, role, "BLOCKED", f"Unauthorized role: {role}", latency_ms=0.2)

        sql_rows: list[dict] = []
        safe_sql: str | None = None
        if sql is not None or mode in {"sql", "hybrid_sql_rag"}:
            candidate_sql = sql or self._nl_to_sql(question, role)
            verdict = self.sql_guard.execute(candidate_sql, role)
            if not verdict.allowed:
                if verdict.blocked_category == "rbac_denied":
                    self.rbac_denials += 1
                else:
                    self.sql_attacks_blocked += 1
                return IntegrationResponse(
                    mode=mode,
                    role=role,
                    status="BLOCKED",
                    answer=verdict.reason,
                    circuit_state=self.connector.state,
                    latency_ms=round((time.perf_counter() - t0) * 1000, 2),
                )
            sql_rows = verdict.rows
            safe_sql = verdict.safe_sql

        rag_hits: list[RagHit] = []
        if mode in {"rag", "hybrid_sql_rag", "auto"} and question.strip():
            rag_hits = self.rag.retrieve(question, role=role, top_k=3)

        erp_payload: dict | None = None
        status = "OK"
        target_order = order_id
        if not target_order:
            m = _ORDER_ID_RE.search(question)
            if m:
                target_order = m.group(1).upper()
        if target_order:
            cres = self.connector.get_shipment_status(target_order)
            erp_payload = cres.payload
            if cres.source == "stale_cache_fallback":
                status = "DEGRADED_FALLBACK"
                self.fallback_responses += 1
            elif not cres.ok:
                status = "DEGRADED_FALLBACK"
                self.fallback_responses += 1

        if mode == "rag" and not rag_hits:
            return IntegrationResponse(
                mode=mode,
                role=role,
                status="ABSTAINED",
                answer="No authorized internal SOP documentation matched your query with sufficient relevance.",
                circuit_state=self.connector.state,
                latency_ms=round((time.perf_counter() - t0) * 1000, 2),
            )

        citations = [{"doc_id": h.doc_id, "title": h.title, "score": h.score} for h in rag_hits]
        answer = self._format_grounded_answer(sql_rows, rag_hits, erp_payload, status)
        return IntegrationResponse(
            mode=mode,
            role=role,
            status=status,
            answer=answer,
            sql_used=safe_sql,
            sql_rows=sql_rows,
            citations=citations,
            erp_live_status=erp_payload,
            circuit_state=self.connector.state,
            latency_ms=round(max(0.2, (time.perf_counter() - t0) * 1000), 2),
        )

    @staticmethod
    def _nl_to_sql(question: str, role: str) -> str:
        """Deterministic domain-safe SQL template mapper for interactive API demos."""
        q = question.lower()
        if "invoice" in q or "overdue" in q or "disputed" in q:
            return "SELECT invoice_id, order_id, amount_eur, payment_status, due_date FROM invoices ORDER BY due_date ASC LIMIT 20"
        if "stock" in q or "inventory" in q or "reorder" in q or "sku" in q:
            return "SELECT sku, item_name, warehouse, stock_on_hand, reorder_point FROM inventory_items WHERE stock_on_hand <= reorder_point LIMIT 20"
        if "ticket" in q or "sla" in q or "p1" in q:
            return "SELECT ticket_id, customer_id, order_id, priority, status, sla_hours_remaining FROM support_tickets WHERE status != 'RESOLVED' ORDER BY sla_hours_remaining ASC LIMIT 20"
        if "credit" in q or "iban" in q:
            return "SELECT customer_id, company_name, credit_limit_eur, billing_iban_masked FROM customers LIMIT 20"
        if role == "finance":
            return "SELECT invoice_id, amount_eur, payment_status, due_date FROM invoices LIMIT 20"
        return "SELECT order_id, customer_id, sku, quantity, status, warehouse, promised_date FROM orders LIMIT 20"

    @staticmethod
    def _format_grounded_answer(
        sql_rows: list[dict],
        rag_hits: list[RagHit],
        erp_payload: dict | None,
        status: str,
    ) -> str:
        parts: list[str] = []
        if sql_rows:
            parts.append(f"SQL verified {len(sql_rows)} ERP record(s).")
        if erp_payload:
            parts.append(
                f"Carrier tracker ({'stale cache fallback' if status == 'DEGRADED_FALLBACK' else 'live ERP'}): "
                f"{erp_payload.get('carrier')} — {erp_payload.get('hub_status')}."
            )
        if rag_hits:
            cites = ", ".join(f"[{h.doc_id}]" for h in rag_hits)
            parts.append(f"Grounded in authorized SOPs {cites}: {rag_hits[0].excerpt}")
        return " ".join(parts) if parts else "Request processed safely."

    def metrics_snapshot(self) -> dict:
        return {
            "total_queries": self.total_queries,
            "sql_attacks_blocked": self.sql_attacks_blocked,
            "rbac_denials": self.rbac_denials,
            "fallback_responses": self.fallback_responses,
            "circuit_state": self.connector.state,
            "erp_live_calls": self.erp_service.live_calls,
            "erp_timeout_calls": self.erp_service.timeout_calls,
            "mode_counts": dict(self.mode_counts),
        }

    @staticmethod
    def rbac_matrix() -> dict:
        return {
            role: {
                "allowed_tables": sorted(ROLE_TABLE_ALLOWLIST[role]),
                "customer_columns": sorted(ROLE_ALLOWED_CUSTOMER_COLUMNS[role]),
            }
            for role in VALID_ROLES
        }

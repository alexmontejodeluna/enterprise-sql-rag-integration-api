"""Hybrid BM25 + TF-IDF Cosine + RRF Enterprise Document RAG with Pre-Retrieval RBAC."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass

import numpy as np


@dataclass(frozen=True)
class InternalDoc:
    doc_id: str
    title: str
    category: str
    allowed_roles: frozenset[str]
    text: str


ENTERPRISE_DOCS: list[InternalDoc] = [
    InternalDoc(
        "SOP-SUP-01",
        "Cold-Chain P1 Escalation & Replacement Dispatch Runbook",
        "support",
        frozenset({"support", "operations", "admin"}),
        "For P1 cold-chain delivery delays below 6 hours SLA, support agents verify carrier delay reason in orders, authorize immediate replacement shipment from the secondary warehouse, and notify the customer account lead within 60 minutes.",
    ),
    InternalDoc(
        "SOP-SUP-02",
        "Customs & Cleanroom Quality Certificate Pre-Dispatch Checklist",
        "support",
        frozenset({"support", "operations", "admin"}),
        "Cleanroom ISO batch certificates and customs declarations for medical or laboratory customers must be downloaded from the ERP document vault and attached 24 hours prior to WH-EAST dispatch.",
    ),
    InternalDoc(
        "SOP-SUP-03",
        "Carrier Tracking Webhook Sync & Portal Troubleshooting",
        "support",
        frozenset({"support", "operations", "admin"}),
        "When carrier tracking webhooks stop syncing to the customer portal, validate order_id status IN_TRANSIT and trigger a manual webhook resync via support_tickets before opening an operations escalation.",
    ),
    InternalDoc(
        "SOP-SUP-04",
        "Customer Tier SLA Response Targets (Enterprise vs MidMarket vs SMB)",
        "support",
        frozenset({"support", "operations", "finance", "admin"}),
        "Enterprise accounts receive 4-hour P1 SLA and 12-hour P2 SLA response commitments. MidMarket accounts have 8-hour P1 and 24-hour P2 targets. SMB support tickets resolve within 24 business hours.",
    ),
    InternalDoc(
        "SOP-OPS-01",
        "Inter-Warehouse Emergency Stock Transfer Procedure",
        "operations",
        frozenset({"operations", "admin"}),
        "When stock_on_hand falls below reorder_point at WH-WEST or WH-SOUTH, warehouse coordinators check surplus stock in WH-NORTH and raise an internal replenishment transfer within 4 hours to clear BACKORDERED orders.",
    ),
    InternalDoc(
        "SOP-OPS-02",
        "Backorder Prioritization & Partial Shipment Rules",
        "operations",
        frozenset({"operations", "support", "admin"}),
        "Partial fulfillment is enabled by default for Enterprise orders when at least 60% of ordered SKU units are available on hand. Backordered PLC and valve assemblies require confirmed supplier ETA.",
    ),
    InternalDoc(
        "SOP-OPS-03",
        "Inventory Cycle Counting & Reorder-Point Calibration",
        "operations",
        frozenset({"operations", "finance", "admin"}),
        "Critical telemetry gateways and stainless flow valves undergo bi-weekly cycle counts. Reorder points must cover 14 days of demand plus supplier lead-time safety buffer.",
    ),
    InternalDoc(
        "SOP-OPS-04",
        "Insulated Returnable Tote Cleaning & Reverse Logistics",
        "operations",
        frozenset({"operations", "admin"}),
        "Returned 60L insulated totes arriving at WH-SOUTH must pass thermal seal inspection and sanitization barcode scan before re-entering available inventory.",
    ),
    InternalDoc(
        "SOP-FIN-01",
        "Overdue B2B Invoice Collection & Credit Hold Escalation Policy",
        "finance",
        frozenset({"finance", "admin"}),
        "Invoices marked OVERDUE beyond 10 days past due_date trigger automatic dunning notice #2. Finance controllers place temporary credit holds when total unpaid balance exceeds 80% of customer credit_limit_eur.",
    ),
    InternalDoc(
        "SOP-FIN-02",
        "Disputed Invoice Resolution & Billing Credit Memo Workflow",
        "finance",
        frozenset({"finance", "admin"}),
        "When a DISPUTED invoice matches an open Billing_Dispute ticket, Finance freezes collection penalties, audits unit pricing and VAT calculation, and issues a partial credit note within 5 business days.",
    ),
    InternalDoc(
        "SOP-FIN-03",
        "Confidential Customer Credit Limit & IBAN Governance Standard",
        "finance",
        frozenset({"finance", "admin"}),
        "Customer credit_limit_eur increases above 100,000 EUR and billing_iban_masked changes require dual CFO/Treasury verification and must remain strictly restricted from support and warehouse staff.",
    ),
    InternalDoc(
        "SOP-FIN-04",
        "Monthly Inventory Valuation & Tax Accrual Close Checklist",
        "finance",
        frozenset({"finance", "admin"}),
        "On business day 2 of month close, Finance reconciles inventory_items unit_cost_eur totals against warehouse ledger balances and verifies VAT tax_eur postings on all PAID and PENDING invoices.",
    ),
    InternalDoc(
        "SOP-SEC-01",
        "Enterprise AI Read-Only SQL & Integration Security Policy",
        "security",
        frozenset({"support", "operations", "finance", "admin"}),
        "AI assistants connecting to the ERP SQL database must enforce SELECT-only allowlists, reject comments and stacked queries, cap output at 50 rows, and mask restricted financial columns from non-finance roles.",
    ),
    InternalDoc(
        "SOP-SEC-02",
        "Legacy ERP Circuit Breaker & Graceful Degradation Runbook",
        "security",
        frozenset({"operations", "finance", "admin"}),
        "When the legacy ERP REST connector fails 3 consecutive health probes, the integration hub trips to OPEN circuit state and serves TTL-bounded cached snapshots while alerting platform engineering.",
    ),
    InternalDoc(
        "SOP-SUP-05",
        "VIP Enterprise Complaint De-escalation & Account Lead Handoff",
        "support",
        frozenset({"support", "operations", "admin"}),
        "Enterprise tier customers reporting simultaneous delivery delays and urgent shipment defects receive direct account lead callback within 2 hours plus proactive carrier tracking updates.",
    ),
    InternalDoc(
        "SOP-OPS-05",
        "UPS Power Module Hazmat & Heavy Freight Handling Guide",
        "operations",
        frozenset({"operations", "admin"}),
        "Backup 3kVA UPS battery modules ship under ground palletized freight rules from WH-SOUTH with shock-tilt indicators verified prior to carrier handoff.",
    ),
    InternalDoc(
        "SOP-FIN-05",
        "Standard Payment Terms & Early-Settlement Discount Matrix",
        "finance",
        frozenset({"finance", "admin"}),
        "Net 15 SMB accounts qualify for 1.5% early payment discount if settled within 5 days; Net 45 and Net 60 Enterprise payment terms require formal finance controller sign-off.",
    ),
    InternalDoc(
        "SOP-GEN-01",
        "Cross-Departmental Incident Escalation Contact Matrix",
        "general",
        frozenset({"support", "operations", "finance", "admin"}),
        "Severity 1 operational disruptions affecting active shipments route jointly to Support Shift Lead and Operations Coordinator; financial holds escalate solely to Finance Receivables.",
    ),
]

_TOK_RE = re.compile(r"[a-z0-9_]+")


def _tokenize(text: str) -> list[str]:
    return _TOK_RE.findall(text.lower())


@dataclass(frozen=True)
class RagHit:
    doc_id: str
    title: str
    category: str
    score: float
    excerpt: str
    confidential_roles: list[str]


class HybridRBACRetriever:
    """Pure-NumPy Hybrid BM25 + TF-IDF Cosine + RRF (k=60) with Pre-Retrieval RBAC Filtering."""

    def __init__(self, docs: list[InternalDoc] | None = None, enforce_rbac: bool = True, min_rrf_score: float = 0.014) -> None:
        self.docs = docs or ENTERPRISE_DOCS
        self.enforce_rbac = enforce_rbac
        self.min_rrf_score = min_rrf_score

        # Precompute tokenized docs and global IDF
        self._doc_tokens = [_tokenize(f"{d.title} {d.category} {d.text}") for d in self.docs]
        self._avgdl = sum(len(t) for t in self._doc_tokens) / max(1, len(self._doc_tokens))
        df: dict[str, int] = {}
        for toks in self._doc_tokens:
            for w in set(toks):
                df[w] = df.get(w, 0) + 1
        self._vocab = {w: i for i, w in enumerate(sorted(df))}
        n_docs = len(self.docs)
        self._idf = np.array([math.log((n_docs - df[w] + 0.5) / (df[w] + 0.5) + 1.0) for w in sorted(df)], dtype=np.float64)
        self._tfidf_idf = np.array([math.log((1 + n_docs) / (1 + df[w])) + 1.0 for w in sorted(df)], dtype=np.float64)

        # Precompute normalized TF-IDF matrix
        self._tfidf_mat = np.zeros((n_docs, len(self._vocab)), dtype=np.float64)
        for row, toks in enumerate(self._doc_tokens):
            counts: dict[int, int] = {}
            for w in toks:
                idx = self._vocab[w]
                counts[idx] = counts.get(idx, 0) + 1
            for idx, c in counts.items():
                self._tfidf_mat[row, idx] = (1.0 + math.log(c)) * self._tfidf_idf[idx]
            norm = float(np.linalg.norm(self._tfidf_mat[row]))
            if norm > 0:
                self._tfidf_mat[row] /= norm

    def retrieve(self, query: str, role: str, top_k: int = 3) -> list[RagHit]:
        # Pre-retrieval RBAC mask ensures unauthorized docs are NEVER scored or returned
        eligible = [
            i for i, d in enumerate(self.docs)
            if (not self.enforce_rbac) or (role in d.allowed_roles)
        ]
        if not eligible:
            return []

        q_toks = _tokenize(query)
        if not q_toks:
            return []

        # 1. BM25 scores over eligible corpus subset
        k1, b = 1.5, 0.75
        bm25_scores: list[tuple[int, float]] = []
        for idx in eligible:
            toks = self._doc_tokens[idx]
            dl = len(toks)
            tf_counts: dict[str, int] = {}
            for w in toks:
                tf_counts[w] = tf_counts.get(w, 0) + 1
            sc = 0.0
            for qw in q_toks:
                if qw in tf_counts and qw in self._vocab:
                    tf = tf_counts[qw]
                    idf = float(self._idf[self._vocab[qw]])
                    sc += idf * (tf * (k1 + 1.0)) / (tf + k1 * (1.0 - b + b * dl / self._avgdl))
            bm25_scores.append((idx, sc))
        bm25_ranked = [idx for idx, _ in sorted(bm25_scores, key=lambda kv: (-kv[1], kv[0]))]

        # 2. Dense TF-IDF cosine similarity
        q_vec = np.zeros(len(self._vocab), dtype=np.float64)
        q_counts: dict[int, int] = {}
        for qw in q_toks:
            if qw in self._vocab:
                v_idx = self._vocab[qw]
                q_counts[v_idx] = q_counts.get(v_idx, 0) + 1
        if not q_counts:
            return []
        for v_idx, c in q_counts.items():
            q_vec[v_idx] = (1.0 + math.log(c)) * self._tfidf_idf[v_idx]
        q_norm = float(np.linalg.norm(q_vec))
        if q_norm > 0:
            q_vec /= q_norm

        cos_scores = [(idx, float(self._tfidf_mat[idx] @ q_vec)) for idx in eligible]
        cos_ranked = [idx for idx, _ in sorted(cos_scores, key=lambda kv: (-kv[1], kv[0]))]

        # 3. Reciprocal Rank Fusion (RRF, k=60)
        bm25_map = {idx: r for r, idx in enumerate(bm25_ranked, start=1)}
        cos_map = {idx: r for r, idx in enumerate(cos_ranked, start=1)}
        max_bm25 = max(s for _, s in bm25_scores)
        max_cos = max(s for _, s in cos_scores)
        if max_bm25 <= 0.0 and max_cos <= 0.0:
            return []

        rrf_scores: list[tuple[int, float]] = []
        for idx in eligible:
            rrf = (1.0 / (60.0 + bm25_map[idx])) + (1.0 / (60.0 + cos_map[idx]))
            rrf_scores.append((idx, rrf))
        rrf_scores.sort(key=lambda kv: (-kv[1], kv[0]))

        hits: list[RagHit] = []
        for idx, sc in rrf_scores[:top_k]:
            if sc < self.min_rrf_score:
                continue
            d = self.docs[idx]
            hits.append(
                RagHit(
                    doc_id=d.doc_id,
                    title=d.title,
                    category=d.category,
                    score=round(sc, 5),
                    excerpt=d.text,
                    confidential_roles=sorted(d.allowed_roles),
                )
            )
        return hits

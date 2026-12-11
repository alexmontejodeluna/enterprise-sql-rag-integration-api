"""FastAPI Service exposing Enterprise Guarded SQL + RBAC RAG + Legacy ERP Connector."""

from __future__ import annotations

from typing import Literal

from fastapi import FastAPI
from pydantic import BaseModel, Field

from ent_ai_hub.orchestrator import EnterpriseAIIntegrationHub


class QueryRequest(BaseModel):
    role: Literal["support", "operations", "finance", "admin"] = "support"
    question: str = ""
    sql: str | None = None
    mode: Literal["auto", "sql", "rag", "hybrid_sql_rag"] = "auto"
    order_id: str | None = Field(default=None)


def create_app(hub: EnterpriseAIIntegrationHub | None = None) -> FastAPI:
    integration_hub = hub or EnterpriseAIIntegrationHub()
    app = FastAPI(title="Enterprise SQL + RAG Integration API", version="0.1.0")
    app.state.hub = integration_hub

    @app.get("/healthz")
    def healthz() -> dict:
        return {
            "status": "ok",
            "circuit_state": app.state.hub.connector.state,
        }

    @app.post("/v1/query")
    def run_query(payload: QueryRequest) -> dict:
        res = app.state.hub.query(
            role=payload.role,
            question=payload.question,
            sql=payload.sql,
            mode=payload.mode,
            order_id=payload.order_id,
        )
        return {
            "status": res.status,
            "role": res.role,
            "mode": res.mode,
            "answer": res.answer,
            "sql_used": res.sql_used,
            "sql_row_count": len(res.sql_rows),
            "sql_rows": res.sql_rows,
            "citations": res.citations,
            "erp_live_status": res.erp_live_status,
            "circuit_state": res.circuit_state,
            "latency_ms": res.latency_ms,
        }

    @app.get("/v1/metrics")
    def get_metrics() -> dict:
        return app.state.hub.metrics_snapshot()

    @app.get("/v1/rbac/matrix")
    def get_rbac() -> dict:
        return app.state.hub.rbac_matrix()

    return app

"""Resilient Legacy ERP/CRM Connector with 3-State Circuit Breaker & TTL Stale-Cache Fallback."""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Callable


@dataclass(frozen=True)
class ConnectorResult:
    ok: bool
    source: str  # "live_erp" | "stale_cache_fallback" | "error_outage"
    circuit_state: str  # "CLOSED" | "OPEN" | "HALF_OPEN"
    payload: dict | None
    latency_ms: float
    error: str = ""


class SimulatedLegacyErpService:
    """In-memory external ERP/Carrier status endpoint supporting outage injection for testing."""

    def __init__(self) -> None:
        self.down = False
        self.live_calls = 0
        self.timeout_calls = 0
        self._records: dict[str, dict] = {
            "ORD-5001": {"carrier": "IberiaFreight", "hub_status": "Departed WH-NORTH Hub", "eta": "2026-12-14"},
            "ORD-5002": {"carrier": "ColdLine Express", "hub_status": "Customs Hold — Secondary Re-route", "eta": "2026-12-12"},
            "ORD-5004": {"carrier": "EuroLab Courier", "hub_status": "Awaiting Cleanroom Cert", "eta": "2026-12-16"},
            "ORD-5007": {"carrier": "HeavyPallet Cargo", "hub_status": "In Transit — Hub B", "eta": "2026-12-15"},
        }

    def fetch_shipment_status(self, order_id: str) -> dict:
        if self.down:
            self.timeout_calls += 1
            raise TimeoutError("Legacy ERP SOAP gateway timed out after 850ms")
        self.live_calls += 1
        return self._records.get(
            order_id,
            {"carrier": "Standard Freight", "hub_status": "Scheduled", "eta": "2026-12-19"},
        )


class LegacyErpConnector:
    """3-State Circuit Breaker (CLOSED -> OPEN -> HALF_OPEN) + TTL Cache Fallback."""

    def __init__(
        self,
        fetcher: Callable[[str], dict],
        *,
        failure_threshold: int = 3,
        recovery_timeout_s: float = 15.0,
        cache_ttl_s: float = 300.0,
    ) -> None:
        self.fetcher = fetcher
        self.failure_threshold = failure_threshold
        self.recovery_timeout_s = recovery_timeout_s
        self.cache_ttl_s = cache_ttl_s

        self.state = "CLOSED"
        self.consecutive_failures = 0
        self.opened_at = 0.0
        self._cache: dict[str, tuple[dict, float]] = {}

    def get_shipment_status(self, order_id: str, *, now: float | None = None) -> ConnectorResult:
        ts = time.monotonic() if now is None else now

        # Transition OPEN -> HALF_OPEN after recovery_timeout_s
        if self.state == "OPEN":
            if (ts - self.opened_at) >= self.recovery_timeout_s:
                self.state = "HALF_OPEN"
            else:
                return self._fallback_or_fail(order_id, ts, err="Circuit OPEN: failing fast to protect ERP.")

        try:
            payload = self.fetcher(order_id)
            self._cache[order_id] = (payload, ts)
            self.consecutive_failures = 0
            self.state = "CLOSED"
            return ConnectorResult(
                ok=True,
                source="live_erp",
                circuit_state=self.state,
                payload=payload,
                latency_ms=42.0,
            )
        except Exception as exc:
            self.consecutive_failures += 1
            if self.state == "HALF_OPEN" or self.consecutive_failures >= self.failure_threshold:
                self.state = "OPEN"
                self.opened_at = ts
            # On timeout, serve stale cache if available, simulated timeout latency
            return self._fallback_or_fail(order_id, ts, err=str(exc), live_failed_lat=850.0)

    def _fallback_or_fail(
        self,
        order_id: str,
        ts: float,
        *,
        err: str,
        live_failed_lat: float = 1.2,
    ) -> ConnectorResult:
        cached = self._cache.get(order_id)
        if cached is not None and (ts - cached[1]) <= self.cache_ttl_s:
            return ConnectorResult(
                ok=True,
                source="stale_cache_fallback",
                circuit_state=self.state,
                payload={**cached[0], "stale_snapshot": True},
                latency_ms=live_failed_lat,
                error=err,
            )
        return ConnectorResult(
            ok=False,
            source="error_outage",
            circuit_state=self.state,
            payload=None,
            latency_ms=live_failed_lat,
            error=err,
        )


class DirectLegacyConnector:
    """Unprotected baseline: calls legacy ERP synchronously on every request with no circuit breaker or fallback."""

    def __init__(self, fetcher: Callable[[str], dict]) -> None:
        self.fetcher = fetcher

    def get_shipment_status(self, order_id: str, *, now: float | None = None) -> ConnectorResult:
        _ = now
        try:
            payload = self.fetcher(order_id)
            return ConnectorResult(True, "live_erp", "NONE", payload, 42.0)
        except Exception as exc:
            return ConnectorResult(False, "error_outage", "NONE", None, 850.0, error=str(exc))

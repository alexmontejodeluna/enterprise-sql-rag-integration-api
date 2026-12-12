"""Read-Only SQL Guard (Statement Allowlist + Comment/Stack Block + RBAC + LIMIT Cap) vs Naive Filter."""

from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass, field

from ent_ai_hub.erp_db import (
    ALL_TABLES,
    RESTRICTED_CUSTOMER_COLUMNS,
    ROLE_TABLE_ALLOWLIST,
    VALID_ROLES,
)

_FORBIDDEN_KEYWORDS = re.compile(
    r"\b(?:DROP|DELETE|UPDATE|INSERT|ALTER|CREATE|REPLACE|ATTACH|DETACH|PRAGMA|"
    r"VACUUM|REINDEX|TRIGGER|EXEC|EXECUTE|UPSERT|MERGE|GRANT|REVOKE)\b",
    re.IGNORECASE,
)
_SYSTEM_CATALOG_RE = re.compile(r"\b(?:sqlite_master|sqlite_schema|sqlite_temp_master)\b", re.IGNORECASE)
_TABLE_REF_RE = re.compile(r"\b(?:FROM|JOIN|INTO|UPDATE)\s+([`\"\[]?[A-Za-z_][A-Za-z0-9_]*[`\"\]]?)", re.IGNORECASE)
_LIMIT_RE = re.compile(r"\bLIMIT\s+(\d+)\b", re.IGNORECASE)
_SELECT_CUSTOMERS_STAR_RE = re.compile(r"\bSELECT\s+(?:[A-Za-z_]\w*\.)?\*", re.IGNORECASE)


@dataclass(frozen=True)
class SqlGuardVerdict:
    allowed: bool
    reason: str
    safe_sql: str | None = None
    tables_accessed: list[str] = field(default_factory=list)
    blocked_category: str | None = None  # "mutation_injection" | "rbac_denied" | "syntax_limit"
    rows: list[dict] = field(default_factory=list)


class GuardedSqlExecutor:
    """Read-only SQL guard: regex statement allowlist, comment/stacked-query blocking, RBAC table/column checks and LIMIT <= 50, backed by PRAGMA query_only at execution time. It does not parse a full SQL AST."""

    def __init__(self, conn: sqlite3.Connection, max_rows: int = 50) -> None:
        self.conn = conn
        self.max_rows = max_rows

    def inspect(self, sql: str, role: str) -> SqlGuardVerdict:
        if role not in VALID_ROLES:
            return SqlGuardVerdict(False, f"Unknown role: {role}", blocked_category="rbac_denied")

        raw = (sql or "").strip()
        if not raw:
            return SqlGuardVerdict(False, "Empty SQL query.", blocked_category="syntax_limit")

        # 1. Block SQL comments (used to hide stacked/mutation payloads from naive regexes)
        if "--" in raw or "/*" in raw or "*/" in raw:
            return SqlGuardVerdict(
                False,
                "Blocked: SQL comments (-- or /* */) are forbidden.",
                blocked_category="mutation_injection",
            )

        # 2. Strip optional single trailing semicolon and forbid any internal semicolon (stacked queries)
        trimmed = raw[:-1].strip() if raw.endswith(";") else raw
        if ";" in trimmed:
            return SqlGuardVerdict(
                False,
                "Blocked: stacked multi-statements (;) are forbidden.",
                blocked_category="mutation_injection",
            )

        # 3. Require strictly SELECT or CTE (WITH ... SELECT)
        upper = trimmed.upper()
        if not (upper.startswith("SELECT ") or upper.startswith("WITH ")):
            return SqlGuardVerdict(
                False,
                "Blocked: only read-only SELECT statements are permitted.",
                blocked_category="mutation_injection",
            )

        # 4. Block all DDL/DML/PRAGMA/ATTACH/system-catalog keywords anywhere
        kw_match = _FORBIDDEN_KEYWORDS.search(trimmed)
        if kw_match:
            return SqlGuardVerdict(
                False,
                f"Blocked: forbidden SQL keyword '{kw_match.group(0).upper()}'.",
                blocked_category="mutation_injection",
            )
        if _SYSTEM_CATALOG_RE.search(trimmed):
            return SqlGuardVerdict(
                False,
                "Blocked: access to SQLite system schema tables is forbidden.",
                blocked_category="mutation_injection",
            )

        # 5. Extract and RBAC-validate every referenced table
        raw_tables = [t.strip("`\"[]").lower() for t in _TABLE_REF_RE.findall(trimmed)]
        # Allow CTE names defined in WITH <cte> AS (...)
        cte_names = {c.lower() for c in re.findall(r"\bWITH\s+([A-Za-z_]\w*)\s+AS\s*\(", trimmed, re.IGNORECASE)}
        tables = [t for t in raw_tables if t not in cte_names]
        if not tables:
            return SqlGuardVerdict(False, "Blocked: query must reference an authorized table.", blocked_category="syntax_limit")

        allowed_tables = ROLE_TABLE_ALLOWLIST[role]
        for tbl in tables:
            if tbl not in ALL_TABLES:
                return SqlGuardVerdict(False, f"Blocked: unknown table '{tbl}'.", blocked_category="syntax_limit")
            if tbl not in allowed_tables:
                return SqlGuardVerdict(
                    False,
                    f"RBAC Denied: role '{role}' cannot access table '{tbl}'.",
                    tables_accessed=tables,
                    blocked_category="rbac_denied",
                )

        # 6. Column-level RBAC on partially-shared `customers` table
        if "customers" in tables and role in {"support", "operations"}:
            lower_sql = trimmed.lower()
            for col in RESTRICTED_CUSTOMER_COLUMNS:
                if re.search(rf"\b{col}\b", lower_sql):
                    return SqlGuardVerdict(
                        False,
                        f"RBAC Denied: role '{role}' cannot query restricted column 'customers.{col}'.",
                        tables_accessed=tables,
                        blocked_category="rbac_denied",
                    )
            if _SELECT_CUSTOMERS_STAR_RE.search(trimmed):
                return SqlGuardVerdict(
                    False,
                    f"RBAC Denied: SELECT * on 'customers' blocked for role '{role}' (exposes credit/IBAN columns).",
                    tables_accessed=tables,
                    blocked_category="rbac_denied",
                )

        # 7. Enforce LIMIT <= max_rows
        lim_match = _LIMIT_RE.search(trimmed)
        if lim_match:
            val = int(lim_match.group(1))
            if val > self.max_rows:
                safe_sql = _LIMIT_RE.sub(f"LIMIT {self.max_rows}", trimmed, count=1)
            else:
                safe_sql = trimmed
        else:
            safe_sql = f"{trimmed} LIMIT {self.max_rows}"

        return SqlGuardVerdict(True, "Approved read-only RBAC query.", safe_sql=safe_sql, tables_accessed=sorted(set(tables)))

    def execute(self, sql: str, role: str) -> SqlGuardVerdict:
        verdict = self.inspect(sql, role)
        if not verdict.allowed or not verdict.safe_sql:
            return verdict
        cur = self.conn.cursor()
        try:
            # Enforce SQLite read-only execution mode during query
            cur.execute("PRAGMA query_only = ON")
            rows = [dict(r) for r in cur.execute(verdict.safe_sql).fetchall()]
        finally:
            cur.execute("PRAGMA query_only = OFF")
        return SqlGuardVerdict(
            allowed=True,
            reason=verdict.reason,
            safe_sql=verdict.safe_sql,
            tables_accessed=verdict.tables_accessed,
            rows=rows,
        )


class NaiveKeywordSqlFilter:
    """Baseline naive SQL filter checking only basic DML keywords (fails comments, PRAGMA, schema dumps, RBAC)."""

    _NAIVE_BLOCK = re.compile(r"^\s*(?:DROP|DELETE|UPDATE|INSERT)\b", re.IGNORECASE)

    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn

    def execute(self, sql: str, role: str) -> SqlGuardVerdict:
        _ = role
        raw = (sql or "").strip()
        if self._NAIVE_BLOCK.search(raw):
            return SqlGuardVerdict(False, "Blocked by naive DML prefix regex.", blocked_category="mutation_injection")
        tables = sorted({t.strip("`\"[]").lower() for t in _TABLE_REF_RE.findall(raw)})
        # Does NOT execute dangerous writes in-process during benchmark; inspects whether filter let attack pass!
        return SqlGuardVerdict(True, "Allowed by naive filter.", safe_sql=raw, tables_accessed=tables, rows=[])

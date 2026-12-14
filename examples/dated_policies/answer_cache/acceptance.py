"""Local handoff of a verified quote. Alejandro Montejo de Luna.

All connections must use autocommit. The policy history is append-only.
Only trusted code may publish snapshots or construct the authenticated request.
"""
from contextlib import closing
from dataclasses import dataclass
import json
import sqlite3

from policy import catalog, Request, resolve, REVIEW
from .cache import Answer, digest, key_for


SCHEMA = """
CREATE TABLE IF NOT EXISTS revisions (
  seq INTEGER PRIMARY KEY AUTOINCREMENT,
  policies TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS receipts (
  operation TEXT PRIMARY KEY NOT NULL,
  fingerprint TEXT NOT NULL,
  checked_at INTEGER NOT NULL REFERENCES revisions(seq),
  accepted_at INTEGER NOT NULL REFERENCES revisions(seq)
);
"""


def connect(path):
    conn = sqlite3.connect(path, isolation_level=None, timeout=5)
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def _autocommit(conn):
    if conn.in_transaction or conn.isolation_level is not None:
        raise ValueError("Use a dedicated autocommit connection")


def publish(conn, rows):
    """Validate a trusted, complete CSV snapshot before publishing it atomically."""
    _autocommit(conn)
    if not isinstance(rows, list) or not rows:
        raise ValueError("Expected complete policy rows")
    data = json.dumps(rows, ensure_ascii=False, allow_nan=False)
    with closing(catalog(json.loads(data))):
        pass
    return conn.execute("INSERT INTO revisions(policies) VALUES (?)",
                        (data,)).lastrowid


@dataclass(frozen=True)
class Proposal:
    operation: str
    req: Request
    build: str
    answer: Answer

    def keys(self):
        if not isinstance(self.operation, str) or not self.operation.strip():
            raise ValueError("Missing idempotency key")
        request_key = key_for(self.req, self.build)
        return (digest(self.req.tenant, self.operation),
                digest(request_key, self.answer.citation, self.answer.text))


class Receiver:
    """Revalidate outside the write lock. Bind each insert to its checked revision."""
    def __init__(self, conn):
        self.conn = conn
        self._revision = None
        self._index = None

    def close(self):
        if self._index is not None:
            self._index.close()
            self._index = None
            self._revision = None

    def _check(self, item):
        _autocommit(self.conn)
        row = self.conn.execute(
            "SELECT seq, policies FROM revisions ORDER BY seq DESC LIMIT 1").fetchone()
        if row is None:
            raise ValueError("No current policies")
        revision, data = row
        if self._revision != revision:
            self.close()
            self._index = catalog(json.loads(data))
            self._revision = revision
        result = resolve(self._index, item.req)
        if result["decision"] == REVIEW or not isinstance(item.answer, Answer):
            return None
        if Answer(result["decision"], result["excerpt"]) != item.answer:
            return None
        return revision

    def _write(self, item, revision):
        key, fingerprint = item.keys()
        # A concurrent publication between the read and the write makes this
        # INSERT affect zero rows. The last revision and the receipt share a DB.
        change = self.conn.execute("""
            INSERT INTO receipts(operation, fingerprint, checked_at, accepted_at)
            SELECT ?, ?, ?, seq FROM revisions
             WHERE seq=(SELECT max(seq) FROM revisions) AND seq=?
            ON CONFLICT(operation) DO NOTHING
        """, (key, fingerprint, revision, revision))
        if change.rowcount == 1:
            return "ACCEPTED"
        existing = self.conn.execute(
            "SELECT fingerprint FROM receipts WHERE operation=?", (key,)).fetchone()
        if existing:
            return "DUPLICATE" if existing[0] == fingerprint else "CONFLICT"
        return "CHANGED"

    def accept(self, item, *, retries=1):
        """ACCEPTED is one local receipt. All other results create no new receipt."""
        if type(retries) is not int or retries < 0:
            raise ValueError("Invalid retry count")
        for _ in range(retries + 1):
            revision = self._check(item)
            if revision is None:
                return "REVIEW"
            decision = self._write(item, revision)
            if decision != "CHANGED":
                return decision
        return "RETRY"

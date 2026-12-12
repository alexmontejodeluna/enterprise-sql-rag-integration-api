"""Resolve Spanish procedures against a trusted transaction date and user scope."""
import csv
from dataclasses import dataclass
from datetime import date
from pathlib import Path
import re
import sqlite3

HERE = Path(__file__).resolve().parent
REVIEW = "REVIEW"


def load(name):
    with (HERE / name).open(encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream))


def day(value):
    if not value:
        raise ValueError("A business date is required")
    parsed = date.fromisoformat(value)
    if parsed.isoformat() != value:
        raise ValueError("Use YYYY-MM-DD")
    return value


@dataclass(frozen=True)
class Request:
    tenant: str
    role: str
    event_date: str
    question: str

    @classmethod
    def from_row(cls, row):
        # Keep test IDs and answer labels outside retrieval and model inputs.
        return cls(*(row[k] for k in ("tenant", "role", "event_date", "question")))


@dataclass(frozen=True)
class Version:
    ref: str
    published: str
    start: str
    end: str | None
    excerpt: str


def catalog(rows=None):
    """Build the public example catalogue. All access grants are synthetic."""
    db = sqlite3.connect(":memory:")
    db.executescript("""
        CREATE TABLE versions (
            ref TEXT PRIMARY KEY, tenant TEXT NOT NULL, family TEXT NOT NULL,
            status TEXT NOT NULL CHECK(status IN ('approved','draft')),
            published TEXT NOT NULL, start TEXT NOT NULL, stop TEXT, excerpt TEXT NOT NULL,
            CHECK(stop IS NULL OR start < stop));
        CREATE TABLE grants (ref TEXT NOT NULL, role TEXT NOT NULL, PRIMARY KEY(ref, role));
        CREATE INDEX scope ON versions(tenant, family, status, start);
        CREATE VIRTUAL TABLE topics USING fts5(
            tenant UNINDEXED, role UNINDEXED, family UNINDEXED, terms,
            tokenize='unicode61 remove_diacritics 2');
    """)
    scopes = {}
    for item in load("policies.csv") if rows is None else rows:
        ref = "{tenant}-{family}-{version}".format(**item)
        db.execute("INSERT INTO versions VALUES (?,?,?,?,?,?,?,?)", (
            ref, item["tenant"], item["family"], item["status"], day(item["published"]),
            day(item["valid_from"]), day(item["valid_until"]) if item["valid_until"] else None,
            item["excerpt"]))
        for role in item["roles"].split("|"):
            db.execute("INSERT INTO grants VALUES (?,?)", (ref, role))
            if item["status"] == "approved":
                key = item["tenant"], role, item["family"]
                scopes.setdefault(key, set()).update(item["terms"].split())
    db.executemany("INSERT INTO topics VALUES (?,?,?,?)",
                   [(*k, " ".join(sorted(val))) for k, val in scopes.items()])
    db.commit()
    db.execute("PRAGMA query_only=ON")
    return db


def find_topic(db, request):
    """Closed vocabulary, one visible family at most. Reject ambiguous matches."""
    try:
        day(request.event_date)
    except (TypeError, ValueError):
        return None
    if not isinstance(request.question, str) or len(request.question) > 400:
        return None
    tokens = sorted(set(re.findall(r"[^\W_]+", request.question.casefold())))
    if not tokens:
        return None
    phrase = " OR ".join(f'"{token}"' for token in tokens)
    rows = db.execute("""SELECT family FROM topics
        WHERE tenant=? AND role=? AND topics MATCH ? LIMIT 2""",
        (request.tenant, request.role, phrase)).fetchall()
    return rows[0][0] if len(rows) == 1 else None


def evidence(db, request, *, temporal=True):
    family = find_topic(db, request)
    if not family:
        return []
    query = """SELECT v.ref,v.published,v.start,v.stop,v.excerpt
        FROM versions v JOIN grants g ON v.ref=g.ref
        WHERE v.tenant=? AND g.role=? AND v.family=? AND v.status='approved'"""
    args = [request.tenant, request.role, family]
    if temporal:
        query += " AND v.start <= ? AND (v.stop IS NULL OR ? < v.stop)"
        args.extend([request.event_date, request.event_date])
    # Published order is a comparison baseline, never a tie-break for conflicting validity.
    query += " ORDER BY v.published DESC, v.ref"
    return [Version(*row) for row in db.execute(query, args)]


def resolve(db, request):
    """Fail closed. Only one applicable version may enter a downstream prompt."""
    versions = evidence(db, request)
    if len(versions) != 1:
        return {"decision": REVIEW}
    doc = versions[0]
    return {"decision": doc.ref, "excerpt": doc.excerpt,
            "valid_from": doc.start, "valid_until_exclusive": doc.end}

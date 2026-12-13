"""One service desk, one day. Times are local. Only confirmed commands can write."""
from contextlib import closing
from dataclasses import dataclass
import sqlite3

from intent import SLOTS

SCHEMA = """
CREATE TABLE appointments (
    ref TEXT PRIMARY KEY NOT NULL,
    owner TEXT NOT NULL,
    slot TEXT UNIQUE NOT NULL,
    revision INTEGER NOT NULL
);
CREATE TABLE changes (
    request_id TEXT PRIMARY KEY NOT NULL,
    owner TEXT NOT NULL, ref TEXT NOT NULL, old_slot TEXT NOT NULL,
    old_revision INTEGER NOT NULL, target TEXT NOT NULL, outcome TEXT NOT NULL
);
INSERT INTO appointments VALUES ('A','desk-a','09:00',1), ('B','desk-b','11:00',1);
"""


@dataclass(frozen=True)
class Proposal:
    ref: str
    original: str
    revision: int
    target: str


def connect(path):
    return sqlite3.connect(path, timeout=10, isolation_level=None)


def setup(path):
    with closing(connect(path)) as db:
        db.executescript(SCHEMA)


def suggest(db, owner, ref, choice):
    """Owner and reference come from the application, not the language model."""
    if choice not in SLOTS:
        return None
    row = db.execute("SELECT slot, revision FROM appointments WHERE owner=? AND ref=?",
                     (owner, ref)).fetchone()
    if not row or db.execute("SELECT 1 FROM appointments WHERE slot=?", (choice,)).fetchone():
        return None
    return Proposal(ref, *row, choice)


def confirm(db, owner, proposal, approved_time, request_id):
    """Caller supplies authenticated owner and a server-held proposal after explicit approval."""
    if (proposal is None or proposal.target not in SLOTS or not request_id
            or approved_time != proposal.target or proposal.original == proposal.target):
        return "REVIEW"
    p = proposal
    args = (owner, p.ref, p.original, p.revision, p.target)
    db.execute("BEGIN IMMEDIATE")
    try:
        prior = db.execute(
            "SELECT owner,ref,old_slot,old_revision,target,outcome FROM changes WHERE request_id=?",
            (request_id,)).fetchone()
        if prior:
            db.rollback()
            return prior[-1] if prior[:-1] == args else "KEY_CONFLICT"
        row = db.execute("SELECT slot,revision FROM appointments WHERE owner=? AND ref=?",
                         (owner, p.ref)).fetchone()
        if row != (p.original, p.revision):
            outcome = "STALE"
        else:
            changed = db.execute("""
                UPDATE appointments SET slot=?, revision=revision+1
                 WHERE owner=? AND ref=? AND slot=? AND revision=?
                   AND NOT EXISTS (SELECT 1 FROM appointments WHERE slot=?)
            """, (p.target, *args))
            outcome = "MOVED" if changed.rowcount == 1 else "TAKEN"
        db.execute("INSERT INTO changes VALUES (?,?,?,?,?,?,?)", (request_id, *args, outcome))
        db.commit()
        return outcome
    except Exception:
        db.rollback()
        raise

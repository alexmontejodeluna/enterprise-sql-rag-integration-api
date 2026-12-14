"""Cache an extractive answer only while its full evidence still matches.

The caller supplies the authenticated scope and the current SQLite snapshot.
Only EvidenceCache is intended for integration. See replay.py for baselines.
"""
from collections import OrderedDict
from dataclasses import dataclass
from hashlib import sha256
import json
import math
from threading import RLock
import time

from policy import Request, Version, evidence


@dataclass(frozen=True)
class Answer:
    citation: str
    text: str


@dataclass(frozen=True)
class Pending:
    key: str
    source: Version


def digest(*parts):
    encoded = json.dumps(parts, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    return sha256(encoded.encode()).hexdigest()


def key_for(req, build):
    if not isinstance(req, Request) or not all(isinstance(s, str) and s.strip()
            for s in (req.tenant, req.role, req.event_date, req.question, build)):
        raise ValueError("Missing authenticated scope, event date, input or build")
    return digest(req.tenant, req.role, req.event_date, req.question, build)


class Store:
    """Fixed expiry from insertion. A cache hit never extends the lifetime."""
    def __init__(self, *, ttl=600, capacity=256, clock=time.monotonic):
        if not (math.isfinite(ttl) and ttl > 0 and type(capacity) is int and capacity > 0):
            raise ValueError("Invalid cache bounds")
        self.ttl, self.capacity, self.clock = ttl, capacity, clock
        self.entries = OrderedDict()
        self.lock = RLock()

    def get(self, key):
        with self.lock:
            item = self.entries.get(key)
            if item is None:
                return None
            if self.clock() >= item[0]:
                self.entries.pop(key)
                return None
            self.entries.move_to_end(key)
            return item[1]

    def put(self, key, answer):
        with self.lock:
            self.entries[key] = (self.clock() + self.ttl, answer)
            self.entries.move_to_end(key)
            while len(self.entries) > self.capacity:
                self.entries.popitem(last=False)


class EvidenceCache:
    """Keep SQL and access checks on the read path. Cache only the final answer."""
    def __init__(self, **options):
        self.store = Store(**options)

    @staticmethod
    def _plan(db, req, build):
        base = key_for(req, build)
        docs = evidence(db, req)
        if len(docs) != 1:
            return None
        doc = docs[0]
        return Pending(digest(base, doc.ref, doc.published, doc.start, doc.end, doc.excerpt), doc)

    def lookup(self, db, req, build):
        """Return Answer on hit, Pending on miss or None for manual review."""
        plan = self._plan(db, req, build)
        if plan is None:
            return None
        return self.store.get(plan.key) or plan

    def finish(self, db, req, build, plan, answer):
        """Recheck against *current* scope and source after a slow model call."""
        if not isinstance(plan, Pending) or self._plan(db, req, build) != plan:
            return None
        if not isinstance(answer, Answer) or answer != Answer(plan.source.ref, plan.source.excerpt):
            return None
        self.store.put(plan.key, answer)
        return answer

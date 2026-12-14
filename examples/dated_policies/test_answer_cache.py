"""Independent checks for the RAG cache replay. Alejandro Montejo de Luna."""
from collections import Counter
import csv
from dataclasses import replace
from io import StringIO
import sqlite3
import unittest

from policy import Request, catalog, load
from answer_cache import audit, replay
from answer_cache.cache import Answer, EvidenceCache, Pending, Store, key_for


class CacheTests(unittest.TestCase):
    def setUp(self):
        self.snap = list(replay.snapshots())
        self.base = self.db(0)
        self.req = Request.from_row(load("cases.csv")[2])
        self.cache = EvidenceCache()

    def db(self, step):
        db = catalog(self.snap[step][1])
        self.addCleanup(db.close)
        return db

    def warm(self, req=None):
        req = req or self.req
        plan = self.cache.lookup(self.base, req, "v1")
        self.assertIsInstance(plan, Pending)
        value = Answer(plan.source.ref, plan.source.excerpt)
        self.assertEqual(value, self.cache.finish(self.base, req, "v1", plan, value))
        return value

    def test_scoped_key_separates_same_words(self):
        original = self.warm()
        for change in (dict(tenant="SUR"), dict(role="finance"),
                       dict(event_date="2026-09-30"), dict(question="hotel")):
            other = replace(self.req, **change)
            self.assertIsInstance(self.cache.lookup(self.base, other, "v1"), Pending)
        self.assertIsInstance(self.cache.lookup(self.base, self.req, "v2"), Pending)
        self.assertEqual(self.cache.lookup(self.base, self.req, "v1"), original)
        with self.assertRaises(ValueError):
            key_for(replace(self.req, role=""), "v1")

    def test_joint_permissions_change_with_equal_marginals(self):
        def links(rows):
            return [(d["tenant"], d["family"], d["version"], role) for d in rows
                    if d["status"] == "approved" for role in d["roles"].split("|")]
        before, after = [links(item[1]) for item in self.snap[:2]]
        for col in (0, 3):
            self.assertEqual(Counter(x[col] for x in before), Counter(x[col] for x in after))
        self.assertNotEqual(set(before), set(after))
        self.warm()
        changed = self.db(1)
        self.assertIsNone(self.cache.lookup(changed, self.req, "v1"))
        buy = Request.from_row(load("controls.csv")[1])
        self.assertIsNone(self.cache.lookup(self.base, buy, "v1"))
        self.assertEqual(self.cache.lookup(changed, buy, "v1").source.ref, "NORTE-BUY-2")

    def test_slow_completion_after_revocation(self):
        plan = self.cache.lookup(self.base, self.req, "v1")
        reply = Answer(plan.source.ref, plan.source.excerpt)
        self.assertIsNone(self.cache.finish(self.db(1), self.req, "v1", plan, reply))
        self.assertIsNone(self.cache.finish(self.base, self.req, "v2", plan, reply))
        self.assertIsNone(self.cache.finish(self.base, self.req, "v1", plan, Answer(reply.citation, "155 €")))
        self.assertFalse(self.cache.store.entries)

    def test_same_id_new_text_and_new_conflicting_document(self):
        taxi = Request.from_row(load("cases.csv")[10])
        old = self.warm(taxi)
        new = self.cache.lookup(self.db(2), taxi, "v1")
        self.assertEqual(new.source.ref, old.citation)
        self.assertIn("30 €", old.text)
        self.assertIn("26 €", new.source.excerpt)
        meal = Request.from_row(load("cases.csv")[6])
        self.warm(meal)
        self.assertIsNone(self.cache.lookup(self.db(3), meal, "v1"))
        self.assertEqual(self.cache.lookup(self.db(5), meal, "v1").source.ref, "NORTE-MEAL-3")

    def test_no_fallback_on_database_error(self):
        self.warm()
        broken = self.db(0)
        broken.close()
        with self.assertRaises(sqlite3.Error):
            self.cache.lookup(broken, self.req, "v1")

    def test_expiry_and_eviction(self):
        now = 0
        store = Store(ttl=10, capacity=2, clock=lambda: now)
        store.put("a", 1)
        store.put("b", 2)
        now = 9
        self.assertEqual(store.get("a"), 1)
        store.put("c", 3)
        self.assertIsNone(store.get("b"))
        now = 10
        self.assertIsNone(store.get("a"))
        self.assertEqual(store.get("c"), 3)
        with self.assertRaises(ValueError):
            Store(ttl=float("nan"))

    def test_audit_contract(self):
        raw = (replay.HERE / "example.json").read_text(encoding="utf-8")
        path = replay.HERE.parent / "policies.csv"
        self.assertEqual(audit.run(path, StringIO(raw)), ("PASS", 0))
        self.assertEqual(audit.run(path, StringIO(raw.replace("120", "155"))), ("REVIEW", 2))
        self.assertEqual(audit.run(path, StringIO(raw.replace("staff", "visitor"))), ("REVIEW", 2))
        for bad in ("{}", "null", "x"*65537, raw.replace("10-01", "02-30"),
                    raw.replace('{"tenant"', '{"role":"staff","tenant"')):
            self.assertEqual(audit.run(path, StringIO(bad)), ("INVALID", 1))

    def test_reproduce_all_outputs(self):
        for name, output in replay.files().items():
            self.assertEqual((replay.HERE / name).read_text(encoding="utf-8"), output)
        with (replay.HERE / "trace.csv").open(encoding="utf-8", newline="") as stream:
            rows = list(csv.DictReader(stream))
        self.assertEqual(len({(r["case"], r["minute"], r["mode"]) for r in rows}), 40*9*4)
        self.assertEqual(len(rows), 40*9*4)
        self.assertTrue(all(r["hit"] == "1" for r in rows if r["status"] != "ok"))
        for mode, correct, errors in [("ttl",190,49), ("citation",196,18),
                                       ("flush",54,0), ("evidence",208,0)]:
            records = [r for r in rows if r["mode"] == mode]
            self.assertEqual(sum(r["status"] != "ok" for r in records), errors)
            self.assertEqual(sum(r["hit"] == "1" and r["status"] == "ok" for r in records), correct)
            self.assertEqual(sum(r["expected"] != "REVIEW" for r in records), 242)

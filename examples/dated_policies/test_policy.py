from collections import Counter
import json
import sqlite3
import unittest
from unittest.mock import patch

from evaluate import MODEL, choose, evaluate
from policy import REVIEW, Request, catalog, evidence, load, resolve


class DateTests(unittest.TestCase):
    def setUp(self):
        self.db = catalog()
        self.addCleanup(self.db.close)

    def ask(self, when, question="¿Cuál es el límite del hotel?", tenant="NORTE", role="staff"):
        return resolve(self.db, Request(tenant, role, when, question))

    def test_change_boundary(self):
        self.assertIn("90 €", self.ask("2026-09-30")["excerpt"])
        self.assertIn("120 €", self.ask("2026-10-01")["excerpt"])

    def test_end_exclusive(self):
        self.assertEqual(self.ask("2026-07-01", "parking"), {"decision": REVIEW})
        self.assertEqual(self.ask("2026-07-10", "parking")["decision"], "NORTE-PARK-2")

    def test_overlap_returns_no_excerpt(self):
        self.assertEqual(self.ask("2026-09-08", "Coche de alquiler"), {"decision": REVIEW})

    def test_scope_and_draft(self):
        req = Request("NORTE", "staff", "2026-12-01", "alojamiento")
        refs = {v.ref for v in evidence(self.db, req, temporal=False)}
        self.assertEqual(refs, {"NORTE-HOT-1", "NORTE-HOT-2"})
        self.assertIn("75 €", self.ask("2026-12-01", tenant="SUR")["excerpt"])

    def test_missing_bad_and_noncanonical_dates(self):
        for date in ("", "30/09/2026", "2026-02-29", "20260930", None):
            self.assertEqual(self.ask(date), {"decision": REVIEW})

    def test_unmatched_and_multiple_topics(self):
        for question in ("", "???", "tren", "taxi y hotel", "x"*401):
            self.assertEqual(self.ask("2026-09-30", question), {"decision": REVIEW})

    def test_unauthorized_no_evidence(self):
        req = Request("NORTE", "staff", "2026-05-01", "anticipos")
        self.assertEqual(evidence(self.db, req, temporal=False), [])
        self.assertEqual(resolve(self.db, req), {"decision": REVIEW})

    def test_date_order_checked_on_import(self):
        row = dict(load("policies.csv")[0], valid_until="2025-12-01")
        with self.assertRaises(sqlite3.IntegrityError):
            catalog([row])

    def test_fixed_fixtures(self):
        cases = load("cases.csv")
        self.assertEqual(len({case["id"] for case in cases}), 32)
        self.assertEqual(Counter(c["expected"] for c in cases)[REVIEW], 4)
        self.assertEqual(len(load("controls.csv")), 8)
        for c in cases + load("controls.csv"):
            self.assertEqual(resolve(self.db, Request.from_row(c))["decision"], c["expected"], c["id"])

    def test_baseline_has_no_simulated_llm(self):
        data = evaluate(self.db)
        self.assertNotIn("qwen", data["metrics"])
        self.assertEqual(data["metrics"]["latest"]["correct"], 14)

    def test_incomplete_record_fails(self):
        with self.assertRaises(ValueError):
            evaluate(self.db, replay={})

    @patch("evaluate.api")
    def test_generation_contract(self, api):
        req = Request.from_row(load("cases.csv")[0])
        docs = evidence(self.db, req, temporal=False)
        api.return_value = {"model": MODEL, "done": True, "eval_count": 8,
                            "message": {"content": '{"ref":"NORTE-HOT-1"}'}}
        self.assertEqual(choose(req, docs), "NORTE-HOT-1")
        payload = api.call_args.args[2]
        context = json.loads(payload["messages"][1]["content"])
        self.assertEqual(set(context), {"fecha", "pregunta", "versiones"})
        self.assertNotIn("155 €", str(context))
        self.assertNotIn("75 €", str(context))
        api.return_value["message"]["content"] = '{"ref":"UNKNOWN"}'
        with self.assertRaises(ValueError):
            choose(req, docs)

    @patch("evaluate.api")
    def test_only_context_order_changes(self, api):
        req = Request.from_row(load("cases.csv")[1])
        docs = evidence(self.db, req, temporal=False)
        api.return_value = {"model": MODEL, "done": True, "eval_count": 8,
                            "message": {"content": '{"ref":"REVIEW"}'}}
        choose(req, docs)
        choose(req, docs, reverse_context=True)
        a, b = [call.args[2] for call in api.call_args_list]
        context = json.loads(a["messages"][1]["content"])
        context["versiones"].reverse()
        a["messages"][1]["content"] = json.dumps(context, ensure_ascii=False)
        self.assertEqual(a, b)
        self.assertEqual(a["format"]["properties"]["ref"]["enum"], [d.ref for d in docs]+[REVIEW])

    @patch("evaluate.api")
    def test_no_model_on_empty_evidence(self, api):
        self.assertEqual(choose(Request("NORTE", "staff", "2026-02-01", "tren"), []), REVIEW)
        api.assert_not_called()


if __name__ == "__main__":
    unittest.main()

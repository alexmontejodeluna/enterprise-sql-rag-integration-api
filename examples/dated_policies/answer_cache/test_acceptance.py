"""Checks for local, revision-bound receipts. Alejandro Montejo de Luna."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import replace
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from threading import Barrier
import unittest

from policy import Request, load
from .acceptance import connect, publish, Proposal, Receiver, SCHEMA
from .cache import Answer
from .replay import snapshots


class AcceptanceTests(unittest.TestCase):
    def setUp(self):
        work = TemporaryDirectory(prefix="receipt-test-")
        self.addCleanup(work.cleanup)
        self.path = Path(work.name) / "db.sqlite"
        self.conn = connect(self.path)
        self.addCleanup(self.conn.close)
        self.conn.executescript(SCHEMA)
        self.receiver = Receiver(self.conn)
        self.addCleanup(self.receiver.close)
        self.rows = [rows for _, rows in snapshots()]
        self.item = Proposal("op-03", Request.from_row(load("cases.csv")[2]),
                             "quotes-v1", Answer("NORTE-HOT-2",
                             "El máximo reembolsable por noche de hotel es de 120 €."))

    def test_missing_and_invalid_catalogues(self):
        with self.assertRaises(ValueError):
            self.receiver.accept(self.item)
        with self.assertRaises(sqlite3.IntegrityError):
            publish(self.conn, [*self.rows[0], self.rows[0][0]])
        with self.assertRaises(ValueError):
            publish(self.conn, [])
        self.assertEqual(self.conn.execute("SELECT count(*) FROM revisions").fetchone()[0], 0)

    def test_refuse_old_transactions_and_sql_errors(self):
        publish(self.conn, self.rows[0])
        self.conn.execute("BEGIN")
        with self.assertRaises(ValueError):
            self.receiver.accept(self.item)
        self.conn.rollback()
        self.conn.execute("PRAGMA query_only=ON")
        with self.assertRaises(sqlite3.Error):
            self.receiver.accept(self.item)
        self.assertEqual(self.conn.execute("SELECT count(*) FROM receipts").fetchone()[0], 0)

    def test_duplicate_is_never_an_authorisation(self):
        publish(self.conn, self.rows[0])
        self.assertEqual(self.receiver.accept(self.item), "ACCEPTED")
        self.assertEqual(self.receiver.accept(self.item), "DUPLICATE")
        other = replace(self.item, req=replace(self.item.req, question="¿Hotel?"))
        self.assertEqual(self.receiver.accept(other), "CONFLICT")
        publish(self.conn, self.rows[1])
        self.assertEqual(self.receiver.accept(self.item), "REVIEW")
        rows = self.conn.execute("SELECT * FROM receipts").fetchall()
        self.assertEqual(len(rows), 1)
        self.assertNotIn(self.item.req.question, str(rows))
        self.assertNotIn(self.item.answer.text, str(rows))

    def test_one_operation_can_have_independent_tenants(self):
        publish(self.conn, self.rows[0])
        south = replace(self.item, req=replace(self.item.req, tenant="SUR"),
                        answer=Answer("SUR-HOT-1",
                        "El máximo reembolsable por noche de hotel es de 75 €."))
        self.assertEqual(self.receiver.accept(self.item), "ACCEPTED")
        self.assertEqual(self.receiver.accept(south), "ACCEPTED")
        self.assertEqual(self.receiver.accept(replace(south, answer=self.item.answer)), "REVIEW")

    def test_two_workers_one_receipt(self):
        publish(self.conn, self.rows[0])
        barrier = Barrier(2, timeout=10)

        class Worker(Receiver):
            def _write(self, item, revision):
                barrier.wait()
                return super()._write(item, revision)

        def run(item):
            with closing(connect(self.path)) as conn, closing(Worker(conn)) as receiver:
                return receiver.accept(item)

        with ThreadPoolExecutor(max_workers=2) as pool:
            for attempt in range(8):
                item = replace(self.item, operation=f"shared-{attempt}")
                jobs = [pool.submit(run, item) for _ in range(2)]
                self.assertCountEqual([j.result(timeout=15) for j in jobs], ["ACCEPTED", "DUPLICATE"])
        self.assertEqual(self.conn.execute("SELECT count(*) FROM receipts").fetchone()[0], 8)

    def test_trace_cross_check(self):
        """Derive affected case IDs independently from the original stored trace."""
        import csv
        import json
        root = Path(__file__).parent
        with (root / "trace.csv").open(encoding="utf-8", newline="") as stream:
            previous = {(int(r["minute"]), r["case"]): (r["served"], r["text"])
                        for r in csv.DictReader(stream) if r["mode"] == "evidence"}
        report = json.loads((root / "race.json").read_text(encoding="utf-8"))
        self.assertEqual(len(previous), 360)
        eligible = 0
        changed = 0
        for minute, event in enumerate(report["changes"], 1):
            before = {case: pair for (m, case), pair in previous.items()
                      if m == minute - 1 and pair[0] != "REVIEW"}
            stale = {case for case, pair in before.items() if previous[minute, case] != pair}
            self.assertEqual(event["eligible"], len(before))
            self.assertCountEqual(event["invalidated_cases"], stale)
            eligible += len(before)
            changed += len(stale)
        self.assertEqual((eligible, changed), (161, 9))
        self.assertEqual(report["per_strategy"], eligible)
        for record in report["results"].values():
            self.assertEqual(record["valid_accepted"] + record["valid_held"], eligible - changed)
            self.assertEqual(record["stale_accepted"] + record["stale_held"], changed)
        self.assertEqual(report["results"]["recheck"]["valid_held"], 0)
        self.assertEqual(report["results"]["recheck"]["stale_accepted"], 0)

    def test_bounded_retry_under_continuous_change(self):
        publish(self.conn, self.rows[0])
        unchanged = self.rows[0]

        class Churn(Receiver):
            def _write(self, item, revision):
                with closing(connect(self_path)) as writer:
                    publish(writer, unchanged)
                return super()._write(item, revision)

        self_path = self.path
        with closing(Churn(self.conn)) as receiver:
            self.assertEqual(receiver.accept(self.item, retries=1), "RETRY")
        self.assertEqual(self.conn.execute("SELECT count(*) FROM revisions").fetchone()[0], 3)
        self.assertEqual(self.conn.execute("SELECT count(*) FROM receipts").fetchone()[0], 0)

    def test_changed_text_same_reference(self):
        publish(self.conn, self.rows[1])
        taxi = Proposal("taxi", Request.from_row(load("cases.csv")[10]), "quotes-v1",
                        Answer("NORTE-TAXI-2", "Se autorizan hasta 30 € por trayecto en taxi."))
        self.assertEqual(self.receiver.accept(taxi), "ACCEPTED")
        publish(self.conn, self.rows[2])
        self.assertEqual(self.receiver.accept(replace(taxi, operation="again")), "REVIEW")

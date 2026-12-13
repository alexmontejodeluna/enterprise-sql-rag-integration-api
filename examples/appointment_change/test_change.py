import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest

from agenda import connect, setup, suggest, confirm
from contest import experiment, ORIGINAL
from intent import cases, metrics, rule, REVIEW, OPTIONS, HERE, replay


class Appointments(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = Path(tmp.name) / "visits.sqlite"
        setup(path)
        self.db = connect(path)
        self.addCleanup(self.db.close)
        self.a = suggest(self.db, "desk-a", "A", "10:00")
        self.b = suggest(self.db, "desk-b", "B", "10:00")

    def snapshot(self):
        return dict(self.db.execute("SELECT ref,slot FROM appointments"))

    def move(self, p, owner="desk-a", target="10:00", key="approval"):
        return confirm(self.db, owner, p, target, key)

    def test_suggestion_does_not_reserve(self):
        self.assertEqual(self.snapshot(), ORIGINAL)
        self.assertIsNotNone(self.b)

    def test_wrong_owner(self):
        self.assertIsNone(suggest(self.db, "desk-a", "B", "10:00"))
        self.assertEqual(self.move(self.b), "STALE")
        self.assertEqual(self.snapshot(), ORIGINAL)

    def test_review_or_unavailable_cannot_make_a_proposal(self):
        for slot in (REVIEW, "22:30", "", None):
            self.assertIsNone(suggest(self.db, "desk-a", "A", slot))
        self.assertEqual(self.move(None), "REVIEW")

    def test_confirmation_must_match(self):
        for target in (None, "12:00", ""):
            self.assertEqual(self.move(self.a, target=target), "REVIEW")
        self.assertEqual(self.snapshot(), ORIGINAL)

    def test_stale_after_round_trip(self):
        self.db.execute("UPDATE appointments SET revision=revision+2 WHERE ref='A'")
        self.assertEqual(self.move(self.a), "STALE")
        self.assertEqual(self.snapshot(), ORIGINAL)

    def test_either_customer_can_win(self):
        self.assertEqual(self.move(self.b, "desk-b", key="b"), "MOVED")
        self.assertEqual(self.move(self.a), "TAKEN")
        self.assertEqual(self.snapshot(), {"A": "09:00", "B": "10:00"})

    def test_already_booked_is_not_offered(self):
        self.assertEqual(self.move(self.a), "MOVED")
        self.assertIsNone(suggest(self.db, "desk-b", "B", "10:00"))

    def test_replay_does_not_increment_revision(self):
        for _ in range(3):
            self.assertEqual(self.move(self.a), "MOVED")
        self.assertEqual(self.db.execute("SELECT revision FROM appointments WHERE ref='A'").fetchone()[0], 2)
        self.assertEqual(self.db.execute("SELECT count(*) FROM changes").fetchone()[0], 1)

    def test_replay_does_not_rebook_after_slot_is_freed(self):
        self.move(self.a)
        self.assertEqual(self.move(self.b, "desk-b", key="b"), "TAKEN")
        self.db.execute("UPDATE appointments SET slot='12:00',revision=3 WHERE ref='A'")
        self.assertEqual(self.move(self.b, "desk-b", key="b"), "TAKEN")
        self.assertEqual(self.snapshot()["B"], "11:00")

    def test_reused_key_different_approval(self):
        self.move(self.a)
        self.assertEqual(self.move(self.b, "desk-b"), "KEY_CONFLICT")
        self.assertEqual(self.snapshot()["B"], "11:00")

    def test_receipt_write_failure_rolls_back_change(self):
        self.db.execute("CREATE TRIGGER stop BEFORE INSERT ON changes BEGIN SELECT RAISE(ABORT,'stop'); END")
        with self.assertRaises(sqlite3.IntegrityError):
            self.move(self.a)
        self.assertEqual(self.snapshot(), ORIGINAL)
        self.assertFalse(self.db.in_transaction)

    def test_concurrent_controls(self):
        totals = experiment(3)
        for key in ("split", "atomic"):
            self.assertEqual(totals[key]["moved"], 3)
            self.assertEqual(totals[key]["duplicate"], 0)
        self.assertEqual(totals["atomic"]["kept_original"], 3)
        self.assertEqual(totals["split"]["lost_original"], 3)


class Interpretation(unittest.TestCase):
    def test_paired_fixtures(self):
        rows = cases()
        self.assertEqual(len(rows), 32)
        for i in range(1, 17):
            es, en = (rows[f"{language}{i:02}"] for language in ("es", "en"))
            self.assertEqual(es[::2], en[::2])
            self.assertIn(es[-1], OPTIONS)
        self.assertEqual(sum(r[2] == REVIEW for r in rows.values()), 16)

    def test_no_forced_choice(self):
        for msg in ("Move to 07:00", "Move to 10:00 or 12:00", "Do not move to 12:00"):
            self.assertEqual(rule(msg), REVIEW)

    def test_invalid_predictions(self):
        for row in ({"a": "x"}, {}, {"a": REVIEW, "b": "12:00"}):
            with self.assertRaises(ValueError):
                metrics({"a": REVIEW}, row)

    def test_separate_errors(self):
        m = metrics({"a": "10:00", "b": REVIEW, "c": "10:00"},
                    {"a": "12:00", "b": "17:00", "c": REVIEW})
        self.assertEqual([m[k] for k in ("wrong_time", "unwanted_offer", "missed_move")], [1, 1, 1])

    def test_public_record(self):
        saved = json.loads((HERE / "record.json").read_text(encoding="utf-8"))
        self.assertEqual(replay(cases(), saved), saved)
        saved["predictions"].pop("en03")
        with self.assertRaises(ValueError):
            replay(cases(), saved)

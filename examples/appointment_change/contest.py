"""Controlled competition for a slot. The split design belongs only in this test."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from threading import Barrier

from agenda import connect, setup, suggest, confirm
from intent import HERE, cases, replay

ORIGINAL = {"A": "09:00", "B": "11:00"}
TARGET = "10:00"
ROUNDS = 100


def release_then_claim(db, owner, p):
    # Negative control: these are two separate autocommit statements.
    deleted = db.execute("DELETE FROM appointments WHERE owner=? AND ref=? AND slot=? AND revision=?",
                         (owner, p.ref, p.original, p.revision))
    if deleted.rowcount != 1:
        return "STALE"
    try:
        db.execute("INSERT INTO appointments VALUES (?,?,?,?)", (p.ref, owner, p.target, p.revision+1))
        return "MOVED"
    except sqlite3.IntegrityError as exc:
        if exc.sqlite_errorname != "SQLITE_CONSTRAINT_UNIQUE":
            raise
        return "TAKEN"


def one_round(pool, path, design):
    setup(path)
    ready = Barrier(2, timeout=12)

    def customer(ref):
        owner = "desk-" + ref.lower()
        with closing(connect(path)) as db:
            p = suggest(db, owner, ref, TARGET)
            if p is None or p.original != ORIGINAL[ref]:
                raise RuntimeError("Both must see the free slot before either writes")
            ready.wait()
            if design == "split":
                return release_then_claim(db, owner, p)
            if design != "atomic":
                raise ValueError("Unknown design")
            response = confirm(db, owner, p, TARGET, "approval-" + ref)
            if confirm(db, owner, p, TARGET, "approval-" + ref) != response:
                raise RuntimeError("Replay changed the result")
            return response

    outcomes = dict(zip(ORIGINAL, pool.map(customer, ORIGINAL), strict=True))
    with closing(connect(path)) as db:
        end = dict(db.execute("SELECT ref,slot FROM appointments"))
        receipts = db.execute("SELECT count(*) FROM changes").fetchone()[0]
    if sorted(outcomes.values()) != ["MOVED", "TAKEN"]:
        raise RuntimeError(outcomes)
    if any(end.get(k) != TARGET for k, v in outcomes.items() if v == "MOVED"):
        raise RuntimeError("False success")
    lost = sum(v == "TAKEN" and end.get(k) != ORIGINAL[k] for k, v in outcomes.items())
    return dict(moved=len([r for r in end.values() if r == TARGET]),
                duplicate=int(len(end) != len(set(end.values()))),
                lost_original=lost, kept_original=1-lost, receipts=receipts)


def experiment(n=ROUNDS):
    totals = {"split": {}, "atomic": {}}
    with TemporaryDirectory() as folder, ThreadPoolExecutor(max_workers=2) as pool:
        for i in range(n):
            for design in (("atomic", "split") if i % 2 else ("split", "atomic")):
                measures = one_round(pool, Path(folder) / f"{design}-{i}.sqlite", design)
                for key, value in measures.items():
                    totals[design][key] = totals[design].get(key, 0) + value
    return {"rounds_per_design": n, "target": TARGET, "original": ORIGINAL, **totals}


def handoff(record):
    """Replay two specific recorded messages, not hand-picked successes."""
    outputs = replay(cases(), record)["predictions"]
    with TemporaryDirectory() as folder:
        path = Path(folder) / "handoff.sqlite"
        setup(path)
        with closing(connect(path)) as db:
            proposals = [suggest(db, "desk-" + ref.lower(), ref, outputs[key])
                         for ref, key in (("A", "es01"), ("B", "es02"))]
            # Simulated users only confirm 10:00. Other suggestions cannot go through.
            decisions = [confirm(db, "desk-" + ref.lower(), p, TARGET, ref)
                         for ref, p in zip(ORIGINAL, proposals, strict=True)]
            final = dict(db.execute("SELECT ref,slot FROM appointments ORDER BY ref"))
            return dict(example_ids=["es01", "es02"], decisions=decisions, final=final)


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("--save", action="store_true")
    args = cli.parse_args()
    output = experiment()
    output["handoff"] = handoff(json.loads((HERE / "record.json").read_text(encoding="utf-8")))
    path = HERE / "results.json"
    if args.save:
        path.write_text(json.dumps(output, indent=2) + "\n", encoding="utf-8")
    elif output != json.loads(path.read_text(encoding="utf-8")):
        raise SystemExit("Results differ")
    print("APPOINTMENTS", json.dumps(output, separators=(",", ":")))

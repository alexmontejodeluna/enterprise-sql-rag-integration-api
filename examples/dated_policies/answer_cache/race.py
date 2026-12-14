"""Force a catalogue change in the gap between a successful check and its write.

Run from examples/dated_policies. Uses independent SQLite connections and a
publisher thread. All business records are synthetic. Alejandro Montejo de Luna.
"""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from policy import Request, load, catalog
from .acceptance import connect, publish, Proposal, Receiver, SCHEMA
from .cache import EvidenceCache, Answer, Pending
from .replay import oracle, snapshots

HERE = Path(__file__).parent
STRATEGIES = ("split", "reject_change", "recheck")


def concurrent_publish(path, rows):
    with closing(connect(path)) as writer:
        return publish(writer, rows)


class ScheduledReceiver(Receiver):
    """Test harness. Only the split baseline deliberately omits the condition."""
    def _write(self, item, revision):
        if self.update is not None:
            # Join the writer before trying the first insert. Its commit must
            # land AFTER the successful check. No sleeps or timing guesses.
            self.new_seq = self.update()
            self.update = None
        if self.strategy == "split":
            self.conn.execute("""
                INSERT INTO receipts(operation, fingerprint, checked_at, accepted_at)
                SELECT ?, ?, ?, max(seq) FROM revisions
            """, (*item.keys(), revision))
            return "ACCEPTED"
        return super()._write(item, revision)


def warm(db, req):
    cache = EvidenceCache()
    start = cache.lookup(db, req, "quotes-v1")
    if start is None:
        return None
    if not isinstance(start, Pending):
        raise AssertionError("Expected a cold lookup")
    reply = Answer(start.source.ref, start.source.excerpt)
    cache.finish(db, req, "quotes-v1", start, reply)
    return cache.lookup(db, req, "quotes-v1")


def trial(path, pool, receiver, before, after, item, mode, valid):
    conn = receiver.conn
    seq = publish(conn, before)
    receiver.strategy = mode
    receiver.new_seq = None
    receiver.update = lambda: pool.submit(concurrent_publish, path, after).result(timeout=15)
    status = receiver.accept(item, retries=int(mode == "recheck"))
    receipt = conn.execute("SELECT checked_at, accepted_at FROM receipts WHERE operation=?",
                           (item.keys()[0],)).fetchone()
    if receiver.new_seq != seq + 1 or (receipt is not None) != (status == "ACCEPTED"):
        raise AssertionError("Change or receipt not observed")
    if receipt is not None:
        checked, accepted = receipt
        if checked != (seq if mode == "split" else seq + 1) or accepted != seq + 1:
            raise AssertionError("Wrong transaction order")
    if status not in {"ACCEPTED", "REVIEW", "RETRY"}:
        raise AssertionError(status)
    if status == "ACCEPTED":
        return "valid_accepted" if valid else "stale_accepted"
    return "valid_held" if valid else "stale_held"


def simulate(path):
    cases = load("cases.csv") + load("controls.csv")
    sequence = list(snapshots())
    totals = {m: Counter() for m in STRATEGIES}
    details = []
    with closing(connect(path)) as db, ThreadPoolExecutor(max_workers=1) as pool:
        db.executescript(SCHEMA)
        db.execute("PRAGMA journal_mode=WAL")
        with closing(ScheduledReceiver(db)) as receiver:
            for (_, before), (event, after) in zip(sequence, sequence[1:]):
                if before == after:
                    continue
                group = {"event": event, "eligible": 0, "invalidated_cases": []}
                with closing(catalog(before)) as initial:
                    for case in cases:
                        req = Request.from_row(case)
                        answer = warm(initial, req) if req.event_date else None
                        if answer != oracle(before, req):
                            raise AssertionError("Initial quote disagrees with labels")
                        if answer is None:
                            continue
                        group["eligible"] += 1
                        valid = answer == oracle(after, req)
                        if not valid:
                            group["invalidated_cases"].append(case["id"])
                        for mode in STRATEGIES:
                            op = f"{event}/{case['id']}/{mode}"
                            item = Proposal(op, req, "quotes-v1", answer)
                            outcome = trial(path, pool, receiver, before, after, item, mode, valid)
                            totals[mode][outcome] += 1
                details.append(group)
        count = db.execute("SELECT count(*) FROM receipts").fetchone()[0]
        if count != sum(s["valid_accepted"] + s["stale_accepted"] for s in totals.values()):
            raise AssertionError("Receipt count disagrees with decisions")
    fields = ("valid_accepted", "stale_accepted", "valid_held", "stale_held")
    return {"changes": details, "per_strategy": sum(g["eligible"] for g in details),
            "results": {m: {k: totals[m][k] for k in fields} for m in STRATEGIES}}


def run():
    with TemporaryDirectory(prefix="rag-acceptance-") as work:
        return simulate(Path(work) / "trial.sqlite")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    result = run()
    print(json.dumps(result, indent=2))
    if args.check and json.loads((HERE / "race.json").read_text(encoding="utf-8")) != result:
        raise SystemExit("Race replay differs from saved results")


if __name__ == "__main__":
    main()

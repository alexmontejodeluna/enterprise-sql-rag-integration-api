"""Run from examples/dated_policies with python -m answer_cache.replay."""
import argparse
from collections import Counter
import csv
from io import StringIO
import json
from pathlib import Path
import re
import unicodedata

from policy import Request, catalog, load, resolve, REVIEW
from .cache import Answer, EvidenceCache, Pending, Store, key_for

HERE = Path(__file__).parent
BUILD = "extractive-es-v1"
MODES = ("ttl", "citation", "flush", "evidence")


def snapshots():
    """Simulated minutes. Yield independent snapshots. No fixture is overwritten."""
    rows = {"{tenant}-{family}-{version}".format(**d): d for d in load("policies.csv")}

    def change(ref, **patch):
        rows[ref] = dict(rows[ref], **patch)

    yield "warm", list(rows.values())
    change("NORTE-HOT-2", roles="finance")
    change("NORTE-BUY-2", roles="staff|finance")
    yield "swap_grants", list(rows.values())
    change("NORTE-TAXI-2", excerpt="Se autorizan hasta 26 € por trayecto en taxi.")
    yield "edit_in_place", list(rows.values())
    rows["NORTE-MEAL-3"] = dict(rows["NORTE-MEAL-2"], version="3",
        published="2026-04-28", excerpt="La dieta diaria de manutención es de 42 €.")
    yield "overlap", list(rows.values())
    change("NORTE-PAY-2", status="draft")
    yield "withdraw", list(rows.values())
    change("NORTE-MEAL-2", status="draft")
    yield "resolve_overlap", list(rows.values())
    change("NORTE-HOT-2", roles="staff|finance")
    change("NORTE-BUY-2", roles="finance")
    yield "restore_grants", list(rows.values())
    yield "steady_1", list(rows.values())
    yield "steady_2", list(rows.values())


def words(text):
    text = unicodedata.normalize("NFD", text.casefold())
    return set(re.findall("[a-z0-9]+", "".join(c for c in text if not unicodedata.combining(c))))


def oracle(rows, req):
    """Independent, in-memory join for this fixed Spanish vocabulary and ISO dates."""
    eligible = [r for r in rows if r["tenant"] == req.tenant and r["status"] == "approved"
                and req.role in r["roles"].split("|")]
    families = {r["family"] for r in eligible if words(req.question) & words(r["terms"])}
    valid = [r for r in eligible if r["family"] in families
             and r["valid_from"] <= req.event_date < (r["valid_until"] or "9999-12-31")]
    if len(families) != 1 or len(valid) != 1:
        return None
    d = valid[0]
    return Answer("{tenant}-{family}-{version}".format(**d), d["excerpt"])


def quote(db, req):
    result = resolve(db, req)
    if result["decision"] == REVIEW:
        return None
    return Answer(result["decision"], result["excerpt"])


def still_visible(db, req, ref):
    return db.execute("""SELECT 1 FROM versions v JOIN grants g ON v.ref=g.ref
        WHERE v.ref=? AND v.tenant=? AND g.role=? AND v.status='approved'
          AND v.start<=? AND (v.stop IS NULL OR ?<v.stop)""",
        (ref, req.tenant, req.role, req.event_date, req.event_date)).fetchone() is not None


def lookup(mode, cache, db, req):
    if not req.event_date:
        return None, False
    if mode == "evidence":
        plan = cache.lookup(db, req, BUILD)
        if isinstance(plan, Pending):
            reply = Answer(plan.source.ref, plan.source.excerpt)
            return cache.finish(db, req, BUILD, plan, reply), False
        return plan, plan is not None
    key = key_for(req, BUILD)
    old = cache.get(key)
    if old and (mode != "citation" or still_visible(db, req, old.citation)):
        return old, True
    new = quote(db, req)
    if new:
        cache.put(key, new)
    return new, False


def classify(db, req, observed, expected):
    if observed == expected:
        return "ok"
    if observed is None:
        return "missed_answer"
    if not still_visible(db, req, observed.citation):
        role = db.execute("SELECT 1 FROM grants WHERE ref=? AND role=?",
                          (observed.citation, req.role)).fetchone()
        return "revoked" if not role else "withdrawn"
    return "ambiguous" if expected is None else "wrong_text"


def replay(ttl=600):
    cases = load("cases.csv") + load("controls.csv")
    if len(set(r["id"] for r in cases)) != len(cases):
        raise ValueError("Duplicate case")
    now = 0
    options = dict(ttl=ttl, clock=lambda: now)
    caches = {m: Store(**options) for m in MODES}
    caches["evidence"] = EvidenceCache(**options)
    previous = None
    trace = []
    for minute, (event, rows) in enumerate(snapshots()):
        now = minute * 60
        if rows != previous:
            caches["flush"] = Store(**options)
        previous = rows
        db = catalog(rows)
        try:
            for case in cases:
                req = Request.from_row(case)
                expected = oracle(rows, req)
                if expected != quote(db, req):
                    raise ValueError(f"Uncached SQL disagrees with oracle at {event}/{case['id']}")
                if not minute and (expected.citation if expected else REVIEW) != case["expected"]:
                    raise ValueError("Initial labels disagree")
                for mode in MODES:
                    got, hit = lookup(mode, caches[mode], db, req)
                    status = classify(db, req, got, expected)
                    trace.append(dict(minute=minute, event=event, case=case["id"], mode=mode,
                        hit=int(hit), status=status, expected=expected.citation if expected else REVIEW,
                        served=got.citation if got else REVIEW, text=got.text if got else ""))
        finally:
            db.close()
    return trace


def summary(trace):
    result = {}
    for mode in MODES:
        items = [r for r in trace if r["mode"] == mode]
        errors = Counter(r["status"] for r in items if r["status"] != "ok")
        result[mode] = dict(requests=len(items), answerable=sum(r["expected"] != REVIEW for r in items),
            hits=sum(r["hit"] for r in items),
            correct_hits=sum(r["hit"] for r in items if r["status"] == "ok"),
            errors=sum(errors.values()), breakdown=dict(sorted(errors.items())))
    return result


def files():
    trace = replay()
    writer = StringIO()
    table = csv.DictWriter(writer, fieldnames=list(trace[0]), lineterminator="\n")
    table.writeheader()
    table.writerows(trace)
    results = {str(t): summary(trace if t == 600 else replay(t)) for t in (60, 120, 300, 600)}
    return {"trace.csv": writer.getvalue(), "results.json": json.dumps(results, indent=2) + "\n"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, help="Write only to a new directory")
    parser.add_argument("--check", action="store_true", help="Compare against checked-in output")
    args = parser.parse_args()
    outputs = files()
    if args.check:
        for name, body in outputs.items():
            if (HERE / name).read_text(encoding="utf-8") != body:
                raise SystemExit(f"Reproduction failed: {name}")
    if args.out:
        args.out.mkdir()
        for name, body in outputs.items():
            (args.out / name).write_text(body, encoding="utf-8", newline="")
    print(json.dumps(json.loads(outputs["results.json"])["600"], indent=2))


if __name__ == "__main__":
    main()

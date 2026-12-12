"""Exploratory paired ablation. Swap document positions, keep JSON enum order fixed."""
import argparse
from contextlib import closing
import json
import random

from evaluate import MODEL, api, choose, evaluate
from policy import HERE, REVIEW, Request, catalog, evidence, load


def compare(db, *, live=False):
    first = json.loads((HERE / "record.json").read_text(encoding="utf-8"))
    recorded = {c["id"]: c["qwen"] for c in first["cases"]}
    if evaluate(db, replay=recorded)["cases"] != first["cases"]:
        raise ValueError("The original workload changed")
    if live:
        digest = next(m["digest"] for m in api("GET", "/api/tags")["models"] if m["name"] == MODEL)
        version = api("GET", "/api/version")["version"]
        if digest != first["model_digest"] or version != first["ollama_version"]:
            raise ValueError("The inference engine or model changed")
        print("MODEL_DIGEST", digest)
        print("OLLAMA_VERSION", version)
    else:
        saved = json.loads((HERE / "order.json").read_text(encoding="utf-8"))
    cases = {c["id"]: c for c in load("cases.csv")}
    # Counterbalance which presentation is requested first on the same runner.
    schedule = [True, False] * (len(cases) // 2)
    random.Random(2027).shuffle(schedule)
    pairs = {}
    for c, flipped_first in zip(first["cases"], schedule, strict=True):
        key = c["id"]
        request = Request.from_row(cases[key])
        docs = {d.ref: d for d in evidence(db, request, temporal=False)}
        ordered = [docs[k] for k in c["order"]]
        if live:
            predictions = {}
            for reverse in (flipped_first, not flipped_first):
                predictions[reverse] = choose(request, ordered, reverse_context=reverse)
            pair = [predictions[False], predictions[True]]
            print("PAIR", key, *pair, flush=True)
        else:
            pair = saved["pairs"][key]
        if len(pair) != 2 or not all(item in [*docs, REVIEW] for item in pair):
            raise ValueError("Invalid pair")
        pairs[key] = pair
    stats = {
        "changed": sum(a != b for a, b in pairs.values()),
        "same_as_initial_run": sum(a == recorded[k] for k, (a, b) in pairs.items()),
        "original_correct": sum(a == cases[k]["expected"] for k, (a, b) in pairs.items()),
        "reversed_correct": sum(b == cases[k]["expected"] for k, (a, b) in pairs.items()),
        "correct_both": sum(a == b == cases[k]["expected"] for k, (a, b) in pairs.items()),
        "second_in_both": sum(pairs[c["id"]] == list(reversed(c["order"])) for c in first["cases"]),
    }
    if not live and stats != saved["metrics"]:
        raise ValueError("Replayed scores differ")
    return stats


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--live", action="store_true")
    args = parser.parse_args()
    with closing(catalog()) as conn:
        print("PAIRED_RESULT", json.dumps(compare(conn, live=args.live), sort_keys=True))

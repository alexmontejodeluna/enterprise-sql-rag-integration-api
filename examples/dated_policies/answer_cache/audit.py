"""Check one proposed cached quote against a trusted policy CSV. No payload logs."""
import argparse
import csv
from contextlib import closing
import json
import sqlite3
import sys

from policy import Request, catalog, day
from .cache import Answer, key_for
from .replay import quote


def unique(pairs):
    data = dict(pairs)
    if len(data) != len(pairs):
        raise ValueError("Duplicate field")
    return data


def check(rows, raw):
    event = json.loads(raw, object_pairs_hook=unique)
    fields = {"tenant", "role", "event_date", "question", "citation", "text"}
    if not isinstance(event, dict) or set(event) != fields:
        raise ValueError("Invalid event shape")
    if any(not isinstance(v, str) or not v.strip() for v in event.values()):
        raise ValueError("Empty fields")
    req = Request.from_row(event)
    day(req.event_date)
    key_for(req, "audit")
    if len(req.question) > 400:
        raise ValueError("Question too long")
    with closing(catalog(rows)) as db:
        return quote(db, req) == Answer(event["citation"], event["text"])


def run(path, stream):
    try:
        raw = stream.read(65537)
        if len(raw) > 65536:
            raise ValueError("Event too large")
        with open(path, newline="", encoding="utf-8") as f:
            accepted = check(list(csv.DictReader(f, strict=True)), raw)
        return ("PASS", 0) if accepted else ("REVIEW", 2)
    except (ValueError, KeyError, TypeError, AttributeError, OSError, csv.Error,
            sqlite3.Error, RecursionError, OverflowError):
        return "INVALID", 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("policies", help="Current trusted CSV in the parent directory's format")
    status, code = run(parser.parse_args().policies, sys.stdin)
    print(json.dumps({"decision": status}))
    sys.exit(code)

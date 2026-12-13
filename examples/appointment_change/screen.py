"""Exploratory follow-up. Screen intent first, without asking for a time choice."""
import argparse
import json
import random

from intent import HERE, MODEL, DIGEST, REVIEW, SLOTS, api, cases, replay, metrics

GO = "PROPOSE"
PROMPT = (
    "Classify the message in English or Spanish. Does it instruct the service team "
    "to move an existing appointment to ONE unambiguous time, unconditionally, now? "
    "PROPOSE for an explicit, unconditional instruction with one clear final time on the available list. "
    "REVIEW for inquiries, conditional changes, cancellations, no-change requests, "
    "pending confirmation, multiple unresolved times, a time outside the list or anything unclear. "
    "Return only the JSON field intent. Do not select or suggest a time."
)


def screen(before, text, reverse):
    payload = {"current": before, "available": SLOTS, "message": text}
    labels = [GO, REVIEW]
    if reverse:
        labels.reverse()
    schema = {"type": "object", "required": ["intent"], "additionalProperties": False,
              "properties": {"intent": {"type": "string", "enum": labels}}}
    response = api("POST", "/api/chat", {
        "model": MODEL, "stream": False, "format": schema,
        "messages": [{"role": "system", "content": PROMPT},
                     {"role": "user", "content": json.dumps(payload, ensure_ascii=False)}],
        "options": {"seed": 2026, "temperature": 0, "num_ctx": 2048, "num_predict": 40},
    })
    value = json.loads(response["message"]["content"])
    if (response.get("done") is not True or response.get("model") != MODEL
            or response.get("eval_count", 0) <= 0 or set(value) != {"intent"}
            or value["intent"] not in labels):
        raise ValueError("Invalid intent")
    return value["intent"]


def analyse(data, choices, gates):
    if (gates.keys() != data.keys()
            or any(len(pair) != 2 or not set(pair) <= {GO, REVIEW} for pair in gates.values())):
        raise ValueError("Incomplete or unexpected gate predictions")
    truth = {k: v[2] for k, v in data.items()}
    out = {}
    for i, label in enumerate(("propose_first", "review_first")):
        selected = {k: choices[k] if gates[k][i] == GO else REVIEW for k in data}
        out[label] = metrics(truth, selected)
    out["order_disagreements"] = sum(a != b for a, b in gates.values())
    return out


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("--live", action="store_true")
    args = cli.parse_args()
    data = cases()
    base = replay(data, json.loads((HERE / "record.json").read_text(encoding="utf-8")))
    if args.live:
        digest = next(m["digest"] for m in api("GET", "/api/tags")["models"] if m["name"] == MODEL)
        if digest != DIGEST or api("GET", "/api/version")["version"] != base["ollama"]:
            raise RuntimeError("Unexpected model or runner version")
        schedule = [True, False] * (len(data) // 2)
        random.Random(901).shuffle(schedule)
        gates = {}
        for (key, (before, text, _)), rev in zip(data.items(), schedule, strict=True):
            pair = {r: screen(before, text, r) for r in (rev, not rev)}
            gates[key] = [pair[False], pair[True]]
            print("GATE", key, *gates[key], flush=True)
    else:
        saved = json.loads((HERE / "screen.json").read_text(encoding="utf-8"))
        gates = saved["gates"]
    result = analyse(data, base["predictions"], gates)
    if not args.live and result != saved["metrics"]:
        raise ValueError("Screening replay failed")
    print("GATE_RESULT", json.dumps(dict(gates=gates, metrics=result), separators=(",", ":")))

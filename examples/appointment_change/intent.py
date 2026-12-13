"""Bilingual proposal evaluation. Never connects to the calendar."""
import argparse
import csv
import hashlib
import http.client
import json
import re
import unicodedata
from pathlib import Path

HERE = Path(__file__).resolve().parent
MODEL = "qwen2.5:1.5b"
DIGEST = "65ec06548149b04c096a120e4a6da9d4017ea809c91734ea5631e89f96ddc57b"
SLOTS = ("10:00", "12:00", "16:00", "17:00")
REVIEW = "REVIEW"
OPTIONS = (*SLOTS, REVIEW)
PROMPT = (
    "You interpret Spanish or English service appointment messages for today. "
    "Propose a new time only for a clear, unconditional request to move the appointment "
    "to one specific offered slot. Never choose the old time or a rejected alternative. "
    "An explicit correction with one final choice is valid. For questions about availability "
    "or procedure, negations of the move, cancellations, conditional requests, unresolved "
    "alternatives or unavailable times, return REVIEW. A suggestion never books anything. "
    "Return just the JSON field slot, in 24-hour HH:MM format or REVIEW."
)


def cases():
    with (HERE / "cases.csv").open(encoding="utf-8", newline="") as src:
        return {lang + r["case"]: (r["source"], r[lang], r["expected"])
                for r in csv.DictReader(src) for lang in ("es", "en")}


def rule(message):
    """High-precision baseline with literal times, move verbs and veto terms."""
    folded = unicodedata.normalize("NFD", message.casefold())
    text = "".join(c for c in folded if not unicodedata.combining(c))
    times = re.findall(r"\b\d{1,2}:\d{2}\b", text)
    action = re.search(r"\b(?:cambia\w*|pasa\w*|reprograma\w*|move|reschedule|change)\b", text)
    stop = re.search(r"[?¿]|\b(?:no|not|cancel\w*|anula\w*|si|if|unless|wait|espera|or|o)\b", text)
    return times[0] if action and not stop and len(times) == 1 and times[0] in SLOTS else REVIEW


def api(method, path, body=None):
    conn = http.client.HTTPConnection("127.0.0.1", 11434, timeout=100)
    try:
        payload = None if body is None else json.dumps(body).encode()
        conn.request(method, path, payload, {"Content-Type": "application/json"})
        reply = conn.getresponse()
        if reply.status != 200:
            raise RuntimeError(f"Ollama status {reply.status}")
        return json.loads(reply.read(131072))
    finally:
        conn.close()


def predict(before, message):
    payload = {"current": before, "available": SLOTS, "message": message}
    schema = {"type": "object", "required": ["slot"], "additionalProperties": False,
              "properties": {"slot": {"type": "string", "enum": OPTIONS}}}
    response = api("POST", "/api/chat", {
        "model": MODEL, "stream": False, "format": schema,
        "messages": [{"role": "system", "content": PROMPT},
                     {"role": "user", "content": json.dumps(payload, ensure_ascii=False)}],
        "options": {"seed": 2026, "temperature": 0, "num_ctx": 2048, "num_predict": 40},
    })
    value = json.loads(response["message"]["content"])
    if (response.get("done") is not True or response.get("model") != MODEL
            or response.get("eval_count", 0) <= 0 or set(value) != {"slot"}
            or value["slot"] not in OPTIONS):
        raise ValueError("Invalid prediction")
    return value["slot"]


def metrics(truth, predicted):
    if truth.keys() != predicted.keys() or any(y not in OPTIONS for y in predicted.values()):
        raise ValueError("Predictions must cover every case with a valid option")
    return {
        "correct_move": sum(t != REVIEW and predicted[k] == t for k, t in truth.items()),
        "wrong_time": sum(t != REVIEW and predicted[k] not in (t, REVIEW) for k, t in truth.items()),
        "missed_move": sum(t != REVIEW and predicted[k] == REVIEW for k, t in truth.items()),
        "unwanted_offer": sum(t == REVIEW and predicted[k] != REVIEW for k, t in truth.items()),
        "correct_review": sum(t == REVIEW and predicted[k] == REVIEW for k, t in truth.items()),
    }


def score(data, predictions):
    truth = {key: v[2] for key, v in data.items()}
    direct = {key: rule(v[1]) for key, v in data.items()}
    model = metrics(truth, predictions)
    both = {key: val if predictions[key] == val else REVIEW for key, val in direct.items()}
    return {"rule": metrics(truth, direct), "qwen": model, "agreement": metrics(truth, both)}


def run_live(data):
    digest = next(m["digest"] for m in api("GET", "/api/tags")["models"] if m["name"] == MODEL)
    version = api("GET", "/api/version")["version"]
    if digest != DIGEST or version != "0.6.8":
        raise RuntimeError("Unexpected model or runner version")
    output = {}
    for key, (before, text, _) in data.items():
        output[key] = predict(before, text)
        print("PREDICTION", key, output[key], flush=True)
    return dict(model=MODEL, digest=digest, ollama=version, predictions=output,
                metrics=score(data, output), cases_sha256=fingerprint())


def fingerprint():
    raw = (HERE / "cases.csv").read_text(encoding="utf-8")
    return hashlib.sha256(raw.encode()).hexdigest()


def replay(data, saved):
    if (saved["cases_sha256"] != fingerprint() or saved["model"] != MODEL
            or saved["digest"] != DIGEST or saved["ollama"] != "0.6.8"
            or saved["metrics"] != score(data, saved["predictions"])):
        raise ValueError("Recorded cases, model or scores changed")
    return saved


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("--live", action="store_true")
    args = cli.parse_args()
    data = cases()
    if args.live:
        record = run_live(data)
    else:
        record = replay(data, json.loads((HERE / "record.json").read_text(encoding="utf-8")))
    print("REPORT", json.dumps(record, separators=(",", ":")))

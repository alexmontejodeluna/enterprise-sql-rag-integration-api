"""Compare latest-publication selection, date filtering and optional local inference."""
import argparse
from contextlib import closing
import http.client
import json
import random

from policy import HERE, REVIEW, Request, catalog, evidence, load, resolve

MODEL = "qwen2.5:1.5b"
PROMPT = (
    "Selecciona la única norma aplicable en la fecha del gasto o de la operación. "
    "Incluye el día de inicio y excluye el día de fin. Un fin nulo indica que sigue vigente. "
    "Si ninguna versión es válida o coinciden varias, selecciona REVIEW. "
    "Devuelve solo el identificador de la versión elegida en el campo ref del JSON."
)


def api(method, path, body=None):
    client = http.client.HTTPConnection("127.0.0.1", 11434, timeout=90)
    try:
        payload = None if body is None else json.dumps(body).encode()
        client.request(method, path, payload, {"Content-Type": "application/json"})
        response = client.getresponse()
        if response.status != 200:
            raise RuntimeError(f"Ollama returned {response.status}")
        return json.loads(response.read(131072))
    finally:
        client.close()


def choose(request, versions, *, reverse_context=False):
    """Comparison arm only. The controlled SQL pipeline never delegates validity."""
    if not versions:
        return REVIEW
    labels = [v.ref for v in versions] + [REVIEW]
    # Keep enum order constant for the paired order experiment.
    if reverse_context:
        versions = list(reversed(versions))
    schema = {"type": "object", "required": ["ref"], "additionalProperties": False,
              "properties": {"ref": {"type": "string", "enum": labels}}}
    context = {"pregunta": request.question, "fecha": request.event_date,
               "versiones": [{"ref": v.ref, "inicio": v.start, "fin_exclusivo": v.end,
                              "texto": v.excerpt} for v in versions]}
    answer = api("POST", "/api/chat", {
        "model": MODEL, "stream": False, "format": schema,
        "messages": [{"role": "system", "content": PROMPT},
                     {"role": "user", "content": json.dumps(context, ensure_ascii=False)}],
        "options": {"seed": 2026, "temperature": 0, "num_ctx": 2048, "num_predict": 64},
    })
    parsed = json.loads(answer["message"]["content"])
    if (answer.get("done") is not True or answer.get("model") != MODEL
            or answer.get("eval_count", 0) <= 0 or set(parsed) != {"ref"}
            or parsed["ref"] not in labels):
        raise ValueError("No valid structured generation")
    return parsed["ref"]


def score(rows, name):
    return dict(correct=sum(r[name] == r["expected"] for r in rows),
                wrong_version=sum(r[name] != r["expected"] and REVIEW not in (r["expected"],r[name])
                                  for r in rows),
                answered_when_review_required=sum(r[name] != REVIEW and r["expected"] == REVIEW for r in rows),
                unnecessary_review=sum(r[name] == REVIEW and r["expected"] != REVIEW for r in rows))


def evaluate(db, *, live=False, replay=None):
    cases = load("cases.csv")
    if replay is not None and set(replay) != {r["id"] for r in cases}:
        raise ValueError("Incomplete record")
    rng = random.Random(2026)
    results = []
    for c in cases:
        req = Request.from_row(c)
        docs = evidence(db, req, temporal=False)
        if len(docs) != 2:
            raise ValueError(f"Expected two approved versions in case {c['id']}")
        result = dict(id=c["id"], expected=c["expected"], latest=docs[0].ref,
                      sql=resolve(db, req)["decision"])
        rng.shuffle(docs)
        result["order"] = [d.ref for d in docs]
        if live:
            result["qwen"] = choose(req, docs)
            print("OBSERVATION", c["id"], result["qwen"], flush=True)
        elif replay is not None:
            result["qwen"] = replay[c["id"]]
            if result["qwen"] not in [*result["order"], REVIEW]:
                raise ValueError("Invalid recorded prediction")
        results.append(result)
    arms = ["latest", "sql"] + (["qwen"] if live or replay is not None else [])
    metrics = {arm: score(results, arm) for arm in arms}
    controls = load("controls.csv")
    passed = sum(resolve(db, Request.from_row(c))["decision"] == c["expected"] for c in controls)
    return dict(metrics=metrics, controls_passed=passed, cases=results)


def main():
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--live", action="store_true")
    mode.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    saved = None
    if args.live:
        digest = next(m["digest"] for m in api("GET", "/api/tags")["models"] if m["name"] == MODEL)
        print("MODEL_DIGEST", digest)
        print("OLLAMA_VERSION", api("GET", "/api/version")["version"])
    if args.replay:
        saved = json.loads((HERE / "record.json").read_text(encoding="utf-8"))
    with closing(catalog()) as db:
        data = evaluate(db, live=args.live,
                        replay={r["id"]:r["qwen"] for r in saved["cases"]} if saved else None)
    if saved and any(saved[key] != value for key, value in data.items()):
        raise SystemExit("Record mismatch")
    if data["controls_passed"] != len(load("controls.csv")):
        raise SystemExit("Control failure")
    print("SCORES", json.dumps(data["metrics"], sort_keys=True))
    print("CONTROLS", data["controls_passed"])


if __name__ == "__main__":
    main()

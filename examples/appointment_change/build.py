"""Generate the self-contained demo from the two recorded model runs and SQLite replay."""
from pathlib import Path
import json

from intent import cases, replay, rule, HERE, REVIEW
from screen import analyse


def payload():
    read = lambda name: json.loads((HERE / name).read_text(encoding="utf-8"))
    data = cases()
    base = replay(data, read("record.json"))
    other = read("screen.json")
    if analyse(data, base["predictions"], other["gates"]) != other["metrics"]:
        raise ValueError("Invalid screening record")
    items = {}
    for key, (current, message, expected) in data.items():
        prediction = base["predictions"][key]
        label = other["gates"][key][0]
        items[key] = dict(current=current, text=message, expected=expected,
                          rule=rule(message), direct=prediction,
                          screened=prediction if label == "PROPOSE" else REVIEW)
    return dict(items=items, totals=read("results.json"))


def render():
    template = (HERE / "demo.template.html").read_text(encoding="utf-8")
    encoded = json.dumps(payload(), ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
    return template.replace("__DATA__", encoded)


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    file = HERE / "index.html"
    if parser.parse_args().check:
        if render() != file.read_text(encoding="utf-8"):
            raise SystemExit("Run python build.py to refresh the demo")
        print("VERIFIED all embedded model decisions and SQLite metrics")
    else:
        file.write_text(render(), encoding="utf-8")

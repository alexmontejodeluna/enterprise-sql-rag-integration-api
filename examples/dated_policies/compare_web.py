"""Verify the standalone browser rule against the SQL result. Node 18+."""
from contextlib import closing
from datetime import date, timedelta
import itertools
import json
import subprocess
from policy import HERE, Request, catalog, load, resolve


def main():
    html = (HERE / "demo.html").read_text(encoding="utf-8")
    script = html.split("<script>", 1)[1].split("</script>", 1)[0]
    items = load("policies.csv")
    families = {r["family"]: r["terms"].split()[0] for r in items}
    dates = set()
    for r in items:
        for boundary in (r["valid_from"], r["valid_until"]):
            if boundary:
                for offset in (-1, 0, 1):
                    dates.add((date.fromisoformat(boundary) + timedelta(days=offset)).isoformat())
    cases = list(itertools.product(families, sorted(dates), ("NORTE", "SUR"), ("staff", "finance")))
    runner = """
    const inputs=JSON.parse(require('node:fs').readFileSync(0,'utf8'));
    if(JSON.stringify(inputs.catalog)!==JSON.stringify(policies)) throw Error('Catalogue changed');
    console.log(JSON.stringify(inputs.cases.map(c=>{
      const r=decide(...c);
      return r.chosen?{decision:r.decision,excerpt:r.chosen.excerpt,
        valid_from:r.chosen.valid_from,valid_until_exclusive:r.chosen.valid_until||null}
        :{decision:r.decision};
    })))
    """
    raw = subprocess.check_output(["node", "-e", script + runner],
                                  input=json.dumps({"cases": cases, "catalog": items}).encode())
    actual = json.loads(raw)
    with closing(catalog()) as db:
        for args, decision in zip(cases, actual, strict=True):
            family, day, tenant, role = args
            expected = resolve(db, Request(tenant, role, day, families[family]))
            if decision != expected:
                raise AssertionError((args, decision, expected))
    print(len(cases), "browser/SQL comparisons passed")


if __name__ == "__main__":
    main()

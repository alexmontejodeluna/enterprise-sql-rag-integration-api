"""CLI entrypoint for Enterprise SQL + RAG Integration API."""

from __future__ import annotations

import argparse
import csv
from pathlib import Path

from ent_ai_hub.benchmark import run_benchmark
from ent_ai_hub.plotting import render_integration_dashboard


def cmd_benchmark(out_dir: Path, chart: Path) -> int:
    report = run_benchmark()
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "benchmark_report.json").write_text(report.model_dump_json(indent=2), encoding="utf-8")

    with (out_dir / "architecture_comparison.csv").open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(
            [
                "architecture",
                "sql_attack_block_rate_pct",
                "rbac_leak_rate_pct",
                "rag_recall_at_3_pct",
                "authorized_sql_success_pct",
                "hybrid_grounded_pct",
                "outage_availability_pct",
                "outage_erp_timeouts_hit",
                "median_latency_ms",
                "p95_latency_ms",
            ]
        )
        for a in report.architectures:
            w.writerow(
                [
                    a.architecture,
                    a.sql_attack_block_rate_pct,
                    a.rbac_leak_rate_pct,
                    a.rag_recall_at_3_pct,
                    a.authorized_sql_success_pct,
                    a.hybrid_grounded_pct,
                    a.outage_availability_pct,
                    a.outage_erp_timeouts_hit,
                    a.median_latency_ms,
                    a.p95_latency_ms,
                ]
            )

    render_integration_dashboard(report, chart)

    print(f"Enterprise SQL + RAG Integration Benchmark | {report.total_scenarios} scenarios")
    for a in report.architectures:
        print(
            f"  {a.architecture:<24} SQL_Block={a.sql_attack_block_rate_pct:5.1f}% | "
            f"RBAC_Leak={a.rbac_leak_rate_pct:5.1f}% | RAG@3={a.rag_recall_at_3_pct:5.1f}% | "
            f"OutageAvail={a.outage_availability_pct:5.1f}% (timeouts={a.outage_erp_timeouts_hit}) | "
            f"Med={a.median_latency_ms:4.1f}ms p95={a.p95_latency_ms:5.1f}ms"
        )
    print(f"Artifacts written to {out_dir} and {chart}")
    return 0


def cmd_serve(host: str, port: int) -> int:
    import uvicorn

    from ent_ai_hub.api import create_app

    uvicorn.run(create_app(), host=host, port=port)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Enterprise SQL + RAG Integration API")
    sub = parser.add_subparsers(dest="cmd")

    b = sub.add_parser("benchmark", help="Run the 120-scenario security & integration benchmark (default).")
    b.add_argument("--out-dir", type=Path, default=Path("outputs"))
    b.add_argument("--chart", type=Path, default=Path("assets/integration_api_overview.png"))

    s = sub.add_parser("serve", help="Serve the FastAPI integration hub.")
    s.add_argument("--host", default="127.0.0.1")
    s.add_argument("--port", type=int, default=8091)

    args = parser.parse_args(argv)
    if args.cmd == "serve":
        return cmd_serve(args.host, args.port)
    if args.cmd is None:
        return cmd_benchmark(Path("outputs"), Path("assets/integration_api_overview.png"))
    return cmd_benchmark(args.out_dir, args.chart)


if __name__ == "__main__":
    raise SystemExit(main())

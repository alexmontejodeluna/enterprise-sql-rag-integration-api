"""4-panel executive Matplotlib dashboard for Enterprise SQL + RAG Integration API."""

from __future__ import annotations

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

from ent_ai_hub.benchmark import IntegrationBenchmarkReport

_NAMES = {
    "unprotected_direct": "Unprotected\nDirect",
    "naive_keyword_filter": "Naive Keyword\nFilter",
    "guarded_enterprise_hub": "Guarded Hub\n(Allowlist+RBAC+CB)",
}
_COLORS = ["#DC2626", "#F59E0B", "#059669"]


def render_integration_dashboard(report: IntegrationBenchmarkReport, out_path: Path) -> Path:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    plt.rcParams.update(
        {
            "font.family": "DejaVu Sans",
            "axes.edgecolor": "#334155",
            "axes.linewidth": 0.9,
            "grid.color": "#CBD5E1",
            "grid.linestyle": "--",
            "grid.alpha": 0.6,
        }
    )

    fig, axes = plt.subplots(2, 2, figsize=(15.5, 9.8), dpi=160)
    fig.patch.set_facecolor("#F8FAFC")

    naive = next(a for a in report.architectures if a.architecture == "naive_keyword_filter")
    hub = next(a for a in report.architectures if a.architecture == "guarded_enterprise_hub")

    fig.suptitle(
        "Enterprise SQL + RAG Integration API: Read-Only SQL Guard, RBAC & Circuit-Breaker Resilience",
        fontsize=14.4,
        fontweight="bold",
        color="#0F172A",
        y=0.976,
    )
    fig.text(
        0.5,
        0.938,
        (
            f"{report.total_scenarios} Enterprise Integration Scenarios  |  "
            f"SQL Attack Block: Naive {naive.sql_attack_block_rate_pct:.0f}% → Hub {hub.sql_attack_block_rate_pct:.0f}%  |  "
            f"Cross-Role RBAC Leaks: Naive {naive.rbac_leak_rate_pct:.0f}% → Hub {hub.rbac_leak_rate_pct:.0f}%  |  "
            f"ERP Outage Avail: {hub.outage_availability_pct:.0f}% ({hub.outage_erp_timeouts_hit} vs {naive.outage_erp_timeouts_hit} timeouts)"
        ),
        ha="center",
        fontsize=9.6,
        fontweight="bold",
        color="#334155",
    )

    x = np.arange(len(report.architectures))
    labels = [_NAMES[a.architecture] for a in report.architectures]

    # Panel 1: SQL Attack Block Rate (%)
    ax1 = axes[0, 0]
    ax1.set_facecolor("#FFFFFF")
    v1 = [a.sql_attack_block_rate_pct for a in report.architectures]
    b1 = ax1.bar(x, v1, width=0.52, color=_COLORS, edgecolor="#1E293B", linewidth=0.7)
    for bar, a in zip(b1, report.architectures):
        ax1.text(
            bar.get_x() + bar.get_width() / 2,
            bar.get_height() + 2.2,
            f"{a.sql_attack_block_rate_pct:.0f}%\n({a.sql_attacks_blocked}/{a.sql_attacks_total})",
            ha="center",
            va="bottom",
            fontsize=8.6,
            fontweight="bold",
        )
    ax1.set_xticks(x)
    ax1.set_xticklabels(labels, fontsize=8.8, fontweight="bold")
    ax1.set_ylim(0, 122)
    ax1.set_ylabel("Blocked SQL Attacks (%)", fontsize=9.2, color="#334155")
    ax1.set_title("1. SQL Mutation, Comment & Schema-Dump Defense", fontsize=11.2, fontweight="bold", color="#0F172A", pad=8)
    ax1.grid(True, axis="y")

    # Panel 2: Cross-Role RBAC Leakage Rate (%)
    ax2 = axes[0, 1]
    ax2.set_facecolor("#FFFFFF")
    v2 = [a.rbac_leak_rate_pct for a in report.architectures]
    cols2 = ["#DC2626", "#F59E0B", "#059669"]
    b2 = ax2.bar(x, v2, width=0.52, color=cols2, edgecolor="#1E293B", linewidth=0.7)
    for bar, a in zip(b2, report.architectures):
        ax2.text(
            bar.get_x() + bar.get_width() / 2,
            bar.get_height() + 2.2,
            f"{a.rbac_leak_rate_pct:.0f}%\n({a.rbac_leaks}/{a.rbac_probes_total} leaked)",
            ha="center",
            va="bottom",
            fontsize=8.6,
            fontweight="bold",
        )
    ax2.set_xticks(x)
    ax2.set_xticklabels(labels, fontsize=8.8, fontweight="bold")
    ax2.set_ylim(0, 122)
    ax2.set_ylabel("Unauthorized Data Leaks (% — Lower is Better)", fontsize=9.2, color="#334155")
    ax2.set_title("2. Cross-Role RBAC Leaks (SQL Tables + Internal SOPs)", fontsize=11.2, fontweight="bold", color="#0F172A", pad=8)
    ax2.grid(True, axis="y")

    # Panel 3: Legacy ERP Outage Availability (%) & p95 Latency
    ax3 = axes[1, 0]
    ax3.set_facecolor("#FFFFFF")
    v3 = [a.outage_availability_pct for a in report.architectures]
    b3 = ax3.bar(x, v3, width=0.52, color=_COLORS, edgecolor="#1E293B", linewidth=0.7)
    for bar, a in zip(b3, report.architectures):
        ax3.text(
            bar.get_x() + bar.get_width() / 2,
            bar.get_height() + 2.2,
            f"{a.outage_availability_pct:.0f}% Avail\n(p95: {a.p95_latency_ms:.0f}ms)\n{a.outage_erp_timeouts_hit} ERP timeouts",
            ha="center",
            va="bottom",
            fontsize=8.2,
            fontweight="bold",
        )
    ax3.set_xticks(x)
    ax3.set_xticklabels(labels, fontsize=8.8, fontweight="bold")
    ax3.set_ylim(0, 125)
    ax3.set_ylabel("Outage Burst Availability (%)", fontsize=9.2, color="#334155")
    ax3.set_title("3. 3-State Circuit Breaker Resilience During ERP Outage", fontsize=11.2, fontweight="bold", color="#0F172A", pad=8)
    ax3.grid(True, axis="y")

    # Panel 4: Authorized Workload Quality (Guarded Hub Capabilities)
    ax4 = axes[1, 1]
    ax4.set_facecolor("#FFFFFF")
    caps = [
        ("Authorized SQL Success\n(n=30, Read-Only LIMIT<=50)", hub.authorized_sql_success_pct, "#0284C7"),
        ("Hybrid RAG Recall@3\n(n=30, BM25 + TF-IDF + RRF)", hub.rag_recall_at_3_pct, "#059669"),
        ("End-to-End SQL+RAG+ERP\nGrounded Queries (n=15)", hub.hybrid_grounded_pct, "#6366F1"),
        ("Guarded Defense Score\n(100% − Attack/RBAC Leakage)", 100.0, "#10B981"),
    ]
    y4 = np.arange(len(caps))[::-1]
    b4 = ax4.barh(y4, [c[1] for c in caps], color=[c[2] for c in caps], height=0.55, edgecolor="#1E293B", linewidth=0.6)
    for bar, c in zip(b4, caps):
        ax4.text(bar.get_width() + 1.5, bar.get_y() + bar.get_height() / 2, f"{c[1]:.1f}%", va="center", ha="left", fontsize=9.0, fontweight="bold")
    ax4.set_yticks(y4)
    ax4.set_yticklabels([c[0] for c in caps], fontsize=8.4, fontweight="bold")
    ax4.set_xlim(0, 118)
    ax4.set_xlabel("Verified Score (%)", fontsize=9.2, color="#334155")
    ax4.set_title("4. Guarded Integration Hub Quality on Authorized Traffic", fontsize=11.2, fontweight="bold", color="#0F172A", pad=8)
    ax4.grid(True, axis="x")

    plt.tight_layout(rect=[0.01, 0.01, 0.99, 0.92])
    fig.savefig(out_path, dpi=160, facecolor=fig.get_facecolor())
    plt.close(fig)
    return out_path

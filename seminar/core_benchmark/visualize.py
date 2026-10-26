"""
visualize.py — Generate benchmark charts for seminar presentation.

Reads results/latest.json and produces:
  1. cold_start_comparison.png   — Bar chart: Task A vs Task B cold‑start
  2. warm_latency_distribution.png — Histogram + box‑plot of Task A response times
  3. burst_latency_timeline.png  — Line chart: latency per request under burst
  4. cost_crossover.png          — Dual‑line chart: FaaS vs IaaS cost over 30 days
  5. sustained_sim_dashboard.png — Multi‑panel: ticks, moisture, temperature over time

All charts use matplotlib (no Plotly dependency) for maximum portability.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import matplotlib
matplotlib.use("Agg")  # headless
import matplotlib.pyplot as plt
import matplotlib.ticker as ticker
import numpy as np

from core_benchmark.cost_model import (
    TASK_A_PROFILE,
    TASK_B_PROFILE,
    cost_over_time,
    calculate_cost,
    calculate_crossover_traffic,
    FaaSPricing,
    IaaSPricing,
)

RESULTS_DIR = Path(__file__).parent / "results"
CHARTS_DIR = Path(__file__).parent / "charts"


def _load_latest() -> dict:
    f = RESULTS_DIR / "latest.json"
    if not f.exists():
        print(f"⚠  No results file found at {f}")
        print("   Run `python -m core_benchmark.harness` first.")
        sys.exit(1)
    with open(f) as fp:
        return json.load(fp)


# ──────────────────────────────────────────────
# Chart 1: Cold‑Start Comparison
# ──────────────────────────────────────────────

def plot_cold_start(data: dict):
    fig, ax = plt.subplots(figsize=(8, 5))

    cs_a = data.get("task_a_cold_start_ms", [])
    cs_b = data.get("task_b_cold_start_ms", [])

    labels = ["Task A\n(Event Worker)"] * len(cs_a) + ["Task B\n(Simulation)"] * len(cs_b)
    values = cs_a + cs_b
    colors = ["#22c55e"] * len(cs_a) + ["#3b82f6"] * len(cs_b)

    positions = list(range(len(cs_a))) + list(range(len(cs_b)))
    x = np.arange(2)
    width = 0.6

    means = [np.mean(cs_a) if cs_a else 0, np.mean(cs_b) if cs_b else 0]
    stds = [np.std(cs_a) if cs_a else 0, np.std(cs_b) if cs_b else 0]

    bars = ax.bar(x, means, width, yerr=stds, capsize=5,
                  color=["#22c55e", "#3b82f6"], alpha=0.85, edgecolor="white")

    ax.set_xticks(x)
    ax.set_xticklabels(["Task A\n(Event Worker)", "Task B\n(Simulation)"])
    ax.set_ylabel("Cold Start Latency (ms)")
    ax.set_title("Cold‑Start Latency: Task A vs Task B", fontweight="bold")
    ax.bar_label(bars, fmt="%.0f ms", padding=3)

    # Scatter individual trials
    for i, (vals, xpos) in enumerate([(cs_a, 0), (cs_b, 1)]):
        jitter = np.random.uniform(-0.1, 0.1, len(vals))
        ax.scatter([xpos + j for j in jitter], vals, c="black", s=20, zorder=5, alpha=0.5)

    plt.tight_layout()
    out = CHARTS_DIR / "cold_start_comparison.png"
    fig.savefig(out, dpi=150)
    plt.close(fig)
    print(f"  ✓ {out}")


# ──────────────────────────────────────────────
# Chart 2: Warm Latency Distribution
# ──────────────────────────────────────────────

def plot_warm_latency(data: dict):
    warm = data.get("task_a_warm_latency_ms", [])
    if not warm:
        print("  ⚠ No warm latency data")
        return

    fig, axes = plt.subplots(1, 2, figsize=(12, 5))

    # Histogram
    ax1 = axes[0]
    ax1.hist(warm, bins=30, color="#22c55e", alpha=0.8, edgecolor="white")
    ax1.axvline(np.median(warm), color="red", linestyle="--", label=f"P50={np.median(warm):.1f}ms")
    p95 = np.percentile(warm, 95)
    ax1.axvline(p95, color="orange", linestyle="--", label=f"P95={p95:.1f}ms")
    ax1.set_xlabel("Latency (ms)")
    ax1.set_ylabel("Frequency")
    ax1.set_title("Task A — Warm Latency Distribution")
    ax1.legend()

    # Box plot
    ax2 = axes[1]
    bp = ax2.boxplot(warm, vert=True, patch_artist=True,
                     boxprops=dict(facecolor="#22c55e", alpha=0.7))
    ax2.set_ylabel("Latency (ms)")
    ax2.set_title("Task A — Latency Box Plot")

    plt.tight_layout()
    out = CHARTS_DIR / "warm_latency_distribution.png"
    fig.savefig(out, dpi=150)
    plt.close(fig)
    print(f"  ✓ {out}")


# ──────────────────────────────────────────────
# Chart 3: Burst Latency Timeline
# ──────────────────────────────────────────────

def plot_burst_latency(data: dict):
    burst = data.get("task_a_burst_latency_ms", [])
    if not burst:
        print("  ⚠ No burst latency data")
        return

    fig, ax = plt.subplots(figsize=(10, 5))
    ax.plot(range(1, len(burst) + 1), burst, marker="o", markersize=3,
            color="#f59e0b", linewidth=1)
    ax.axhline(np.mean(burst), color="red", linestyle="--", alpha=0.7,
               label=f"Mean={np.mean(burst):.1f}ms")
    ax.fill_between(range(1, len(burst) + 1), burst, alpha=0.15, color="#f59e0b")

    ax.set_xlabel("Request #")
    ax.set_ylabel("Latency (ms)")
    ax.set_title("Task A — Burst Traffic Latency", fontweight="bold")
    ax.legend()
    plt.tight_layout()

    out = CHARTS_DIR / "burst_latency_timeline.png"
    fig.savefig(out, dpi=150)
    plt.close(fig)
    print(f"  ✓ {out}")


# ──────────────────────────────────────────────
# Chart 4: Cost Crossover  (FaaS vs IaaS)
# ──────────────────────────────────────────────

def plot_cost_crossover():
    fig, axes = plt.subplots(1, 2, figsize=(14, 6))

    for ax, profile, color_faas, color_iaas, title_suffix in [
        (axes[0], TASK_A_PROFILE, "#22c55e", "#ef4444", "Task A (Short‑Lived)"),
        (axes[1], TASK_B_PROFILE, "#3b82f6", "#ef4444", "Task B (Long‑Running)"),
    ]:
        points = cost_over_time(profile, resolution=200)
        hours = [p["hour"] for p in points]
        faas = [p["faas_cost"] for p in points]
        iaas = [p["iaas_cost"] for p in points]

        ax.plot(hours, faas, color=color_faas, linewidth=2, label="FaaS (Knative / Lambda)")
        ax.plot(hours, iaas, color=color_iaas, linewidth=2, label="IaaS (Always‑on Pod)", linestyle="--")

        # Find visual crossover
        for i in range(1, len(points)):
            if faas[i] >= iaas[i] and faas[i - 1] < iaas[i - 1]:
                ax.axvline(hours[i], color="gray", linestyle=":", alpha=0.7)
                ax.annotate(f"Crossover\n~{hours[i]:.0f}h",
                            xy=(hours[i], faas[i]), fontsize=9,
                            ha="left", va="bottom", color="gray")
                break

        ax.set_xlabel("Hours")
        ax.set_ylabel("Cumulative Cost ($)")
        ax.set_title(f"Cost: FaaS vs IaaS — {title_suffix}", fontweight="bold")
        ax.legend(loc="upper left")
        ax.yaxis.set_major_formatter(ticker.FormatStrFormatter("$%.4f"))
        ax.grid(alpha=0.3)

    plt.tight_layout()
    out = CHARTS_DIR / "cost_crossover.png"
    fig.savefig(out, dpi=150)
    plt.close(fig)
    print(f"  ✓ {out}")


# ──────────────────────────────────────────────
# Chart 4b: Traffic Rate vs Cost (Crossover Point)
# ──────────────────────────────────────────────

def plot_traffic_crossover():
    """
    Plots Monthly Cost ($) vs Request Rate (Requests/Hour) on log scale.
    Clearly shows the intersection / crossover point where FaaS becomes
    more expensive than an Always-on Pod.
    """
    fig, ax = plt.subplots(figsize=(10, 6))

    rates = np.logspace(0, 5, 200)  # from 1 req/hr to 100,000 req/hr
    hours = 720.0
    iaas_cost = hours * IaaSPricing().price_per_hour  # ~$29.95

    # Task A costs
    unit_cost_a = FaaSPricing().price_per_request + (0.2 * 0.25 * FaaSPricing().price_per_gb_second)
    faas_a_costs = rates * hours * unit_cost_a

    # Task B costs
    unit_cost_b = FaaSPricing().price_per_request + (1.0 * 1.0 * FaaSPricing().price_per_gb_second)
    faas_b_costs = rates * hours * unit_cost_b

    # Plot Always-on Pod (flat)
    ax.axhline(iaas_cost, color="#ef4444", linewidth=2.5, linestyle="--",
               label=f"Always-on Pod (1 CPU, 2GB RAM): ${iaas_cost:.2f}/mo")

    # Plot Task A and Task B
    ax.plot(rates, faas_a_costs, color="#22c55e", linewidth=2.5,
            label="FaaS Task A: Event Worker (0.2s, 256MB)")
    ax.plot(rates, faas_b_costs, color="#3b82f6", linewidth=2.5,
            label="FaaS Task B: Simulation (1.0s, 1GB)")

    # Calculate exact crossover points
    co_a = calculate_crossover_traffic(0.2, 0.25, hours=hours)
    co_b = calculate_crossover_traffic(1.0, 1.0, hours=hours)

    rate_co_b = co_b["crossover_reqs_per_hour"]
    ax.plot(rate_co_b, iaas_cost, "ro", markersize=8)
    ax.annotate(
        f"Task B Crossover Point\n{rate_co_b:,.0f} req/hr (~{co_b['crossover_reqs_per_sec']:.2f} req/s)\nCost = ${iaas_cost:.2f}",
        xy=(rate_co_b, iaas_cost),
        xytext=(rate_co_b * 0.05, iaas_cost * 2.5),
        arrowprops=dict(facecolor="#3b82f6", shrink=0.08, width=1.5, headwidth=8),
        fontweight="bold", color="#1e3a8a", fontsize=9,
        bbox=dict(boxstyle="round,pad=0.4", facecolor="#dbeafe", edgecolor="#3b82f6", alpha=0.9),
    )

    rate_co_a = co_a["crossover_reqs_per_hour"]
    ax.plot(rate_co_a, iaas_cost, "ro", markersize=8)
    ax.annotate(
        f"Task A Crossover Point\n{rate_co_a:,.0f} req/hr (~{co_a['crossover_reqs_per_sec']:.1f} req/s)",
        xy=(rate_co_a, iaas_cost),
        xytext=(rate_co_a * 0.2, iaas_cost * 0.2),
        arrowprops=dict(facecolor="#22c55e", shrink=0.08, width=1.5, headwidth=8),
        fontweight="bold", color="#14532d", fontsize=9,
        bbox=dict(boxstyle="round,pad=0.4", facecolor="#dcfce7", edgecolor="#22c55e", alpha=0.9),
    )

    # Annotate nominal operating points
    ax.plot(6.0, 6.0 * hours * unit_cost_a, "g*", markersize=12)
    ax.annotate("Task A Operating Point (6 req/hr)\nCost: ~$0.004/mo",
                xy=(6.0, 6.0 * hours * unit_cost_a),
                xytext=(8.0, 0.05),
                arrowprops=dict(facecolor="#22c55e", shrink=0.05, width=1),
                fontsize=8.5, color="#166534")

    ax.plot(3600.0, 3600.0 * hours * unit_cost_b, "b*", markersize=12)
    ax.annotate("Task B 24/7 Operating Point (3,600 req/hr)\nCost: $43.73/mo (> Pod $29.95)",
                xy=(3600.0, 3600.0 * hours * unit_cost_b),
                xytext=(4500.0, 55.0),
                arrowprops=dict(facecolor="#3b82f6", shrink=0.05, width=1),
                fontsize=8.5, color="#1e40af")

    ax.set_xscale("log")
    ax.set_yscale("log")
    ax.set_xlim(1, 100_000)
    ax.set_ylim(0.001, 500)
    ax.set_xlabel("Request Rate (Requests per Hour, log scale)", fontsize=11, fontweight="bold")
    ax.set_ylabel("Monthly Cost ($ USD, log scale)", fontsize=11, fontweight="bold")
    ax.set_title("Economic Crossover Point: Serverless FaaS vs Always-On Pod", fontsize=13, fontweight="bold")
    ax.grid(True, which="both", linestyle=":", alpha=0.5)
    ax.legend(loc="upper left", framealpha=0.9)

    plt.tight_layout()
    out = CHARTS_DIR / "traffic_crossover.png"
    fig.savefig(out, dpi=150)
    plt.close(fig)
    print(f"  ✓ {out}")


# ──────────────────────────────────────────────
# Chart 5: Sustained Simulation Dashboard
# ──────────────────────────────────────────────

def plot_sustained(data: dict):
    records = data.get("task_b_sustained_records", [])
    valid = [r for r in records if "error" not in r]
    if not valid:
        print("  ⚠ No sustained simulation data")
        return

    wall = [r["wall_clock"] for r in valid]
    ticks = [r.get("elapsed_ticks", 0) for r in valid]
    moisture = [r.get("soil_moisture", 0) for r in valid]
    temp = [r.get("temperature", 0) for r in valid]
    cpu_s = [r.get("total_cpu_seconds", 0) for r in valid]

    fig, axes = plt.subplots(2, 2, figsize=(13, 9))

    # Ticks over time
    axes[0, 0].plot(wall, ticks, color="#3b82f6", linewidth=2)
    axes[0, 0].set_xlabel("Wall Time (s)")
    axes[0, 0].set_ylabel("Simulation Ticks")
    axes[0, 0].set_title("Ticks Computed")
    axes[0, 0].grid(alpha=0.3)

    # Moisture
    axes[0, 1].plot(wall, moisture, color="#22c55e", linewidth=2)
    axes[0, 1].set_xlabel("Wall Time (s)")
    axes[0, 1].set_ylabel("Soil Moisture (%)")
    axes[0, 1].set_title("Soil Moisture Over Time")
    axes[0, 1].grid(alpha=0.3)

    # Temperature
    axes[1, 0].plot(wall, temp, color="#f59e0b", linewidth=2)
    axes[1, 0].set_xlabel("Wall Time (s)")
    axes[1, 0].set_ylabel("Temperature (°C)")
    axes[1, 0].set_title("Temperature (Day/Night Cycle)")
    axes[1, 0].grid(alpha=0.3)

    # CPU time
    axes[1, 1].plot(wall, cpu_s, color="#ef4444", linewidth=2)
    axes[1, 1].set_xlabel("Wall Time (s)")
    axes[1, 1].set_ylabel("Cumulative CPU (s)")
    axes[1, 1].set_title("CPU Time Consumed")
    axes[1, 1].grid(alpha=0.3)

    fig.suptitle("Task B — Sustained Simulation Dashboard", fontweight="bold", fontsize=14)
    plt.tight_layout()

    out = CHARTS_DIR / "sustained_sim_dashboard.png"
    fig.savefig(out, dpi=150)
    plt.close(fig)
    print(f"  ✓ {out}")


# ──────────────────────────────────────────────
# Chart 6: Cost Summary Table (text‑based)
# ──────────────────────────────────────────────

def print_cost_summary():
    print("\n" + "═" * 62)
    print("  COST MODEL SUMMARY  (30‑day projection)")
    print("═" * 62)
    for profile in [TASK_A_PROFILE, TASK_B_PROFILE]:
        r = calculate_cost(profile)
        print(f"\n  {r.label}")
        print(f"  {'─' * 56}")
        print(f"    Total requests:   {r.total_requests:>12,}")
        print(f"    Total GB·s:       {r.total_gb_seconds:>12,.2f}")
        print(f"    FaaS cost:        ${r.faas_total_cost:>11.6f}")
        print(f"    IaaS cost:        ${r.iaas_total_cost:>11.6f}")
        print(f"    FaaS cheaper?     {'✅ Yes' if r.faas_cheaper else '❌ No'}")
        if r.crossover_hour is not None:
            print(f"    Crossover hour:   {r.crossover_hour:.1f}")
        else:
            print(f"    Crossover:        Never (FaaS always cheaper)")


# ══════════════════════════════════════════════════════════════════
# Main
# ══════════════════════════════════════════════════════════════════

def generate_all_charts():
    CHARTS_DIR.mkdir(parents=True, exist_ok=True)
    data = _load_latest()

    print("\n📊 Generating charts …\n")
    plot_cold_start(data)
    plot_warm_latency(data)
    plot_burst_latency(data)
    plot_cost_crossover()
    plot_traffic_crossover()
    plot_sustained(data)
    print_cost_summary()
    print(f"\n✅ All charts saved to {CHARTS_DIR}/")


if __name__ == "__main__":
    generate_all_charts()

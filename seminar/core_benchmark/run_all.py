"""
run_all.py — One‑click entry point to run the full benchmark + generate charts.

Usage:
    cd /home/pam/Documents/school/261/cloud/BTL
    python -m core_benchmark.run_all           # full benchmark + charts
    python -m core_benchmark.run_all --quick   # reduced trials for fast demo
    python -m core_benchmark.run_all --charts  # only regenerate charts from latest data
    python -m core_benchmark.run_all --cost    # only print cost model summary
"""

from __future__ import annotations

import sys

from core_benchmark.harness import run_full_benchmark, BenchmarkConfig
from core_benchmark.visualize import generate_all_charts, print_cost_summary


def main():
    args = set(sys.argv[1:])

    if "--charts" in args:
        generate_all_charts()
        return

    if "--cost" in args:
        print_cost_summary()
        return

    # Configure
    if "--quick" in args:
        cfg = BenchmarkConfig(
            cold_start_trials=2,
            warm_up_requests=3,
            warm_measure_requests=20,
            burst_requests=15,
            sustained_duration_seconds=10.0,
        )
    else:
        cfg = BenchmarkConfig()

    # Run benchmark
    results = run_full_benchmark(cfg)

    # Generate charts
    generate_all_charts()

    print("\n🎉 Benchmark complete!")


if __name__ == "__main__":
    main()

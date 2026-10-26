"""
cost_model.py — Cloud Pricing Calculator (FaaS vs Always‑On)

Based on the pricing formulas from Ch7 FaaS lecture slides & AWS Lambda docs:
  • FaaS cost   = N_requests × $0.0000002 + Total_GB_seconds × $0.00001667
  • IaaS cost   = Total_hours × hourly_rate

This module:
  1. Takes raw benchmark measurements (request count, durations, RAM).
  2. Produces cost projections for both models over configurable time horizons.
  3. Finds the *crossover point* — where FaaS becomes more expensive.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field, asdict
from typing import Optional


# ══════════════════════════════════════════════════════════════════
# Pricing constants  (defaults = AWS Lambda US‑East, Oct 2024)
# ══════════════════════════════════════════════════════════════════

@dataclass
class FaaSPricing:
    """Per‑invocation + per‑GB‑second pricing."""
    price_per_request: float = 0.0000002        # $0.20 per 1 M requests
    price_per_gb_second: float = 0.00001667      # ~$0.0600/hr per GB
    free_requests: int = 1_000_000               # monthly free tier
    free_gb_seconds: float = 400_000.0           # monthly free tier
    include_free_tier: bool = False               # disable by default for fair comparison


@dataclass
class IaaSPricing:
    """Flat hourly rate for a ~1 vCPU / 2 GB VM / Pod."""
    price_per_hour: float = 0.0416               # ~$30 / month


# ══════════════════════════════════════════════════════════════════
# Measurement input
# ══════════════════════════════════════════════════════════════════

@dataclass
class WorkloadProfile:
    """Describes a workload from benchmark measurements."""
    # --- Common ---
    label: str = "unnamed"
    ram_gb: float = 0.25                          # allocated memory

    # --- FaaS view ---
    avg_execution_seconds: float = 0.2            # mean function execution time
    requests_per_hour: float = 6.0                # average request rate

    # --- IaaS view ---
    always_on_hours_per_day: float = 24.0         # how many hours the Pod runs

    # --- Duration of projection ---
    projection_hours: float = 720.0               # default = 30 days


# ══════════════════════════════════════════════════════════════════
# Cost calculation
# ══════════════════════════════════════════════════════════════════

@dataclass
class CostResult:
    label: str
    projection_hours: float

    faas_total_cost: float
    iaas_total_cost: float

    faas_request_cost: float
    faas_compute_cost: float
    iaas_fixed_cost: float

    total_requests: int
    total_gb_seconds: float
    total_iaas_hours: float

    crossover_hour: Optional[float]   # hour at which FaaS > IaaS (None if never)
    faas_cheaper: bool

    def to_dict(self) -> dict:
        return asdict(self)


def calculate_cost(
    profile: WorkloadProfile,
    faas_pricing: FaaSPricing | None = None,
    iaas_pricing: IaaSPricing | None = None,
) -> CostResult:
    """
    Calculate projected costs for both models over *profile.projection_hours*.
    """
    fp = faas_pricing or FaaSPricing()
    ip = iaas_pricing or IaaSPricing()

    total_requests = int(profile.requests_per_hour * profile.projection_hours)
    total_gb_seconds = total_requests * profile.avg_execution_seconds * profile.ram_gb

    # ── FaaS cost ────────────────────────────────────────────────
    billable_requests = total_requests
    billable_gb_seconds = total_gb_seconds

    if fp.include_free_tier:
        billable_requests = max(0, billable_requests - fp.free_requests)
        billable_gb_seconds = max(0.0, billable_gb_seconds - fp.free_gb_seconds)

    faas_request_cost = billable_requests * fp.price_per_request
    faas_compute_cost = billable_gb_seconds * fp.price_per_gb_second
    faas_total = faas_request_cost + faas_compute_cost

    # ── IaaS cost ────────────────────────────────────────────────
    total_iaas_hours = profile.always_on_hours_per_day / 24.0 * profile.projection_hours
    iaas_total = total_iaas_hours * ip.price_per_hour

    # ── Crossover point ──────────────────────────────────────────
    # Find hour H where cumulative FaaS cost = cumulative IaaS cost.
    # FaaS(H)  = rph * H * price_req + rph * H * exec_s * ram * price_gb_s
    # IaaS(H)  = (aoh/24) * H * price_hr
    #
    # FaaS(H) = H * (rph * price_req + rph * exec_s * ram * price_gb_s)
    # IaaS(H) = H * (aoh/24 * price_hr)
    #
    # They are both linear in H → crossover only if FaaS slope > IaaS slope
    faas_rate_per_hour = (
        profile.requests_per_hour * fp.price_per_request
        + profile.requests_per_hour * profile.avg_execution_seconds
          * profile.ram_gb * fp.price_per_gb_second
    )
    iaas_rate_per_hour = (profile.always_on_hours_per_day / 24.0) * ip.price_per_hour

    crossover_hour: Optional[float] = None
    if faas_rate_per_hour > iaas_rate_per_hour:
        # FaaS is always more expensive (per hour) than IaaS
        crossover_hour = 0.0
    elif faas_rate_per_hour < iaas_rate_per_hour:
        # FaaS is always cheaper — no crossover within any finite horizon
        crossover_hour = None
    else:
        crossover_hour = None  # exactly equal rates

    return CostResult(
        label=profile.label,
        projection_hours=profile.projection_hours,
        faas_total_cost=round(faas_total, 8),
        iaas_total_cost=round(iaas_total, 8),
        faas_request_cost=round(faas_request_cost, 8),
        faas_compute_cost=round(faas_compute_cost, 8),
        iaas_fixed_cost=round(iaas_total, 8),
        total_requests=total_requests,
        total_gb_seconds=round(total_gb_seconds, 4),
        total_iaas_hours=round(total_iaas_hours, 4),
        crossover_hour=crossover_hour,
        faas_cheaper=faas_total < iaas_total,
    )


# ══════════════════════════════════════════════════════════════════
# Time‑series projection  (for plotting cost curves)
# ══════════════════════════════════════════════════════════════════

def cost_over_time(
    profile: WorkloadProfile,
    faas_pricing: FaaSPricing | None = None,
    iaas_pricing: IaaSPricing | None = None,
    resolution: int = 100,
) -> list[dict]:
    """
    Returns a list of dicts with keys: hour, faas_cost, iaas_cost, delta.
    Used for plotting the crossover chart.
    """
    fp = faas_pricing or FaaSPricing()
    ip = iaas_pricing or IaaSPricing()

    faas_rate = (
        profile.requests_per_hour * fp.price_per_request
        + profile.requests_per_hour * profile.avg_execution_seconds
          * profile.ram_gb * fp.price_per_gb_second
    )
    iaas_rate = (profile.always_on_hours_per_day / 24.0) * ip.price_per_hour

    step_h = profile.projection_hours / resolution
    points: list[dict] = []
    for i in range(resolution + 1):
        h = i * step_h
        fc = faas_rate * h
        ic = iaas_rate * h
        points.append({
            "hour": round(h, 2),
            "faas_cost": round(fc, 8),
            "iaas_cost": round(ic, 8),
            "delta": round(fc - ic, 8),
        })
    return points


def calculate_crossover_traffic(
    avg_execution_seconds: float,
    ram_gb: float,
    faas_pricing: FaaSPricing | None = None,
    iaas_pricing: IaaSPricing | None = None,
    hours: float = 720.0,
) -> dict:
    """
    Calculates the crossover point in terms of traffic volume:
    The exact number of requests (and req/sec, req/hour) where FaaS cost equals IaaS cost.
    Below this traffic volume -> FaaS is cheaper.
    Above this traffic volume -> IaaS / Always-on Pod is cheaper.
    """
    fp = faas_pricing or FaaSPricing()
    ip = iaas_pricing or IaaSPricing()

    unit_cost_per_req = fp.price_per_request + (avg_execution_seconds * ram_gb * fp.price_per_gb_second)
    iaas_total_cost = hours * ip.price_per_hour

    if unit_cost_per_req <= 0:
        crossover_reqs = float("inf")
    else:
        crossover_reqs = iaas_total_cost / unit_cost_per_req

    reqs_per_hour = crossover_reqs / hours
    reqs_per_sec = reqs_per_hour / 3600.0

    return {
        "crossover_total_requests": round(crossover_reqs, 2),
        "crossover_reqs_per_hour": round(reqs_per_hour, 2),
        "crossover_reqs_per_sec": round(reqs_per_sec, 4),
        "unit_cost_per_req": round(unit_cost_per_req, 8),
        "iaas_total_cost": round(iaas_total_cost, 4),
    }


# ══════════════════════════════════════════════════════════════════
# Pre‑configured profiles for Task A & Task B
# ══════════════════════════════════════════════════════════════════

TASK_A_PROFILE = WorkloadProfile(
    label="Task A — Short‑Lived Event (6 req/hr)",
    ram_gb=0.25,
    avg_execution_seconds=0.2,
    requests_per_hour=6.0,            # ~10 min apart (sporadic event)
    always_on_hours_per_day=24.0,
    projection_hours=720.0,           # 30 days
)

# Task B: Continuous simulation. Allocates 1.0 GB RAM (or 2.0 GB matching a standard VM/Pod).
# Running 1 tick/sec (3600 req/hr) 24/7 on FaaS.
TASK_B_PROFILE = WorkloadProfile(
    label="Task B — Long‑Running Simulation (3600 req/hr, 24/7)",
    ram_gb=1.0,
    avg_execution_seconds=1.0,        # each tick takes ~1.0s or kept continuously alive
    requests_per_hour=3600.0,         # 1 tick/sec
    always_on_hours_per_day=24.0,
    projection_hours=720.0,           # 30 days
)


# ══════════════════════════════════════════════════════════════════
# CLI quick demo
# ══════════════════════════════════════════════════════════════════

if __name__ == "__main__":
    for profile in [TASK_A_PROFILE, TASK_B_PROFILE]:
        result = calculate_cost(profile)
        print(f"\n{'═' * 60}")
        print(f"  {result.label}")
        print(f"{'═' * 60}")
        print(f"  Projection:       {result.projection_hours} hours")
        print(f"  Total requests:   {result.total_requests:,}")
        print(f"  Total GB·s:       {result.total_gb_seconds:,.2f}")
        print(f"  ── FaaS cost ──")
        print(f"    Request cost:   ${result.faas_request_cost:.6f}")
        print(f"    Compute cost:   ${result.faas_compute_cost:.6f}")
        print(f"    TOTAL:          ${result.faas_total_cost:.6f}")
        print(f"  ── IaaS cost ──")
        print(f"    Fixed cost:     ${result.iaas_fixed_cost:.6f}")
        print(f"  ── Verdict ──")
        print(f"    FaaS cheaper?   {result.faas_cheaper}")
        if result.crossover_hour is not None:
            print(f"    Crossover at:   hour {result.crossover_hour:.2f}")
        else:
            print(f"    Crossover:      never (FaaS always cheaper)")

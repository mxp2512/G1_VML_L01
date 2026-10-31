from __future__ import annotations
from collections.abc import Iterable
import math
from typing import List, Dict, Any


def average(values: Iterable[float]) -> float:
    values_list = list(values)
    return sum(values_list) / len(values_list) if values_list else 0.0


def compute_series_stats(values: Iterable[float]) -> Dict[str, float]:
    vals = [float(v) for v in values if v is not None]
    if not vals:
        return {"count": 0, "min": 0.0, "max": 0.0, "mean": 0.0, "std": 0.0}
    mean_v = sum(vals) / len(vals)
    var_v = sum((x - mean_v) ** 2 for x in vals) / max(len(vals), 1)
    return {
        "count": len(vals),
        "min": round(min(vals), 3),
        "max": round(max(vals), 3),
        "mean": round(mean_v, 3),
        "std": round(math.sqrt(var_v), 3),
    }


def compute_adaptive_sampling_economics(
    num_zones: int = 9,
    morning_interval_min: int = 10,
    evening_interval_min: int = 30,
    night_interval_min: int = 60,
    morning_hours: float = 12.0,
    evening_hours: float = 4.0,
    night_hours: float = 8.0,
    function_exec_sec: float = 0.18,
    function_ram_gb: float = 0.25,
    iaas_hourly_usd: float = 0.0416,
    days: int = 30,
) -> Dict[str, Any]:
    morning_samples_per_day = (morning_hours * 60.0) / max(morning_interval_min, 1)
    evening_samples_per_day = (evening_hours * 60.0) / max(evening_interval_min, 1)
    night_samples_per_day = (night_hours * 60.0) / max(night_interval_min, 1)
    adaptive_samples_per_zone_day = morning_samples_per_day + evening_samples_per_day + night_samples_per_day
    fixed_10m_samples_per_zone_day = (24.0 * 60.0) / 10.0
    continuous_1s_samples_per_zone_day = 86400.0

    total_adaptive_month = adaptive_samples_per_zone_day * num_zones * days
    total_fixed_10m_month = fixed_10m_samples_per_zone_day * num_zones * days
    total_continuous_month = continuous_1s_samples_per_zone_day * num_zones * days

    req_price = 0.0000002
    gb_sec_price = 0.00001667
    unit_inv_cost = req_price + (function_exec_sec * function_ram_gb * gb_sec_price)

    faas_adaptive_cost = total_adaptive_month * unit_inv_cost
    faas_fixed_10m_cost = total_fixed_10m_month * unit_inv_cost
    faas_continuous_cost = total_continuous_month * (req_price + (1.0 * 1.0 * gb_sec_price))
    iaas_pod_cost = 24.0 * days * iaas_hourly_usd

    savings_vs_fixed_pct = 100.0 * (1.0 - (adaptive_samples_per_zone_day / fixed_10m_samples_per_zone_day))
    crossover_reqs_per_hour = iaas_pod_cost / max(unit_inv_cost * 24.0 * days, 1e-12)

    return {
        "morning_samples_per_day": int(morning_samples_per_day),
        "evening_samples_per_day": int(evening_samples_per_day),
        "night_samples_per_day": int(night_samples_per_day),
        "adaptive_samples_per_zone_day": int(adaptive_samples_per_zone_day),
        "fixed_10m_samples_per_zone_day": int(fixed_10m_samples_per_zone_day),
        "total_adaptive_invocations_month": int(total_adaptive_month),
        "total_fixed_10m_invocations_month": int(total_fixed_10m_month),
        "bandwidth_and_battery_saved_pct": round(savings_vs_fixed_pct, 2),
        "faas_adaptive_monthly_usd": round(faas_adaptive_cost, 5),
        "faas_fixed_10m_monthly_usd": round(faas_fixed_10m_cost, 5),
        "faas_continuous_1s_monthly_usd": round(faas_continuous_cost, 2),
        "iaas_always_on_pod_monthly_usd": round(iaas_pod_cost, 2),
        "crossover_requests_per_hour": round(crossover_reqs_per_hour, 1),
    }


def evaluate_agronomic_alerts(farm_summary: dict, zones_flat: Dict[str, dict]) -> List[Dict[str, str]]:
    alerts: List[Dict[str, str]] = []
    if farm_summary.get("reservoir_liters", 50000.0) < 8000.0:
        alerts.append({
            "severity": "CRITICAL",
            "zone": "RESERVOIR",
            "title": "Low Water Reservoir Level",
            "action": "Refill main water tank or enable rainwater harvesting roof.",
        })

    for zid, z in zones_flat.items():
        m = z.get("soil_moisture_pct", 30.0)
        vpd = z.get("local_vpd_kpa", 0.9)
        ec = z.get("soil_ec_ds_m", 1.2)
        ph = z.get("soil_ph", 6.3)
        dis = z.get("disease_risk_pct", 5.0)
        temp = z.get("local_air_temp_c", 25.0)

        if m < 18.0:
            alerts.append({
                "severity": "CRITICAL",
                "zone": zid,
                "title": f"Severe Root-Zone Drought ({m:.1f}%)",
                "action": "Trigger immediate Drip Irrigation (250-400L) and apply Mulch.",
            })
        elif m > 48.0 and z.get("crop_type") != "RicePaddy":
            alerts.append({
                "severity": "WARNING",
                "zone": zid,
                "title": f"Soil Waterlogging Risk ({m:.1f}%)",
                "action": "Close Rain Shelter Roof (100%) and halt irrigation.",
            })

        if vpd > 1.85:
            alerts.append({
                "severity": "WARNING",
                "zone": zid,
                "title": f"High VPD Stomatal Closure Stress ({vpd:.2f} kPa)",
                "action": "Deploy Shade Cloth (50-70%) and activate High-Pressure Misting.",
            })

        if temp > 34.5:
            alerts.append({
                "severity": "CRITICAL",
                "zone": zid,
                "title": f"Canopy Heat Shock ({temp:.1f}°C)",
                "action": "Increase Shade Net to 70%, turn on Misting & Ventilation Fans.",
            })

        if ec > 2.6:
            alerts.append({
                "severity": "WARNING",
                "zone": zid,
                "title": f"Elevated Soil Salinity (EC={ec:.2f} dS/m)",
                "action": "Execute Freshwater Salinity Leaching Flush (15-20 mm).",
            })

        if ph < 5.3 or ph > 7.4:
            amend = "Apply Agricultural Lime (CaCO3)" if ph < 5.3 else "Apply Elemental Sulfur"
            alerts.append({
                "severity": "WARNING",
                "zone": zid,
                "title": f"Soil pH Nutrient Lock-Out (pH={ph:.2f})",
                "action": amend,
            })

        if dis > 35.0:
            alerts.append({
                "severity": "WARNING",
                "zone": zid,
                "title": f"Fungal Pathogen Risk ({dis:.1f}%)",
                "action": "Increase Ventilation Fan to 80% RPM and spray Bio-Fungicide.",
            })

    return alerts

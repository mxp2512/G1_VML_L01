"""
physics_models.py — Reusable physics models for Virtual Farm Lab.

These models are shared between:
  • core_benchmark (seminar demo tasks)
  • G1_VML_L01  (project backend simulation engine)

All functions are pure / stateless — suitable for FaaS invocation.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass, field, asdict
from typing import Optional


# ──────────────────────────────────────────────
# 1. Soil Moisture Balance   M(t+1) = M(t) + I(t) + R(t) − E(t) − D(t)
# ──────────────────────────────────────────────

@dataclass
class SoilState:
    """Snapshot of the soil at a given simulation tick."""
    moisture: float = 30.0       # % volumetric water content (0‒100)
    temperature: float = 25.0    # °C
    nitrogen: float = 80.0       # mg/kg
    phosphorus: float = 40.0     # mg/kg
    potassium: float = 60.0      # mg/kg
    tick: int = 0

    def to_dict(self) -> dict:
        return asdict(self)


def evapotranspiration(temp: float, humidity: float = 60.0,
                       wind_speed: float = 1.0) -> float:
    """
    Simplified Penman‑Monteith daily reference ET₀ (mm/day → scaled to %).

    Real Penman‑Monteith requires net radiation, soil heat flux, etc.
    We use a reduced form suitable for a teaching simulation:
        ET₀ ∝ (0.408 Δ Rn + γ (900/(T+273)) u₂ (eₛ − eₐ)) / (Δ + γ(1+0.34 u₂))

    Here we approximate:
        ET₀ ≈ k₁·T + k₂·(1 − humidity/100) + k₃·wind_speed
    """
    k1, k2, k3 = 0.05, 0.8, 0.3
    et0 = k1 * max(temp, 0) + k2 * (1.0 - humidity / 100.0) + k3 * wind_speed
    return max(0.0, et0)


def drainage(moisture: float, field_capacity: float = 65.0) -> float:
    """
    Excess water drains below root zone when moisture > field capacity.
    Drainage rate ∝ (M − FC)² — convex so it accelerates at high saturation.
    """
    if moisture <= field_capacity:
        return 0.0
    excess = moisture - field_capacity
    return 0.02 * excess ** 2


def compute_moisture(state: SoilState,
                     irrigation: float = 0.0,
                     rainfall: float = 0.0,
                     humidity: float = 60.0,
                     wind_speed: float = 1.0) -> float:
    """
    Core equation:  M(t+1) = M(t) + I(t) + R(t) − ET(t) − D(t)
    Returns new moisture clamped to [0, 100].
    """
    et = evapotranspiration(state.temperature, humidity, wind_speed)
    drain = drainage(state.moisture)
    new_m = state.moisture + irrigation + rainfall - et - drain
    return round(max(0.0, min(100.0, new_m)), 4)


# ──────────────────────────────────────────────
# 2. Temperature Cycle  (Day/Night sinusoidal)
# ──────────────────────────────────────────────

def temperature_at_tick(tick: int,
                        base_temp: float = 25.0,
                        amplitude: float = 8.0,
                        period: int = 1440,
                        phase_offset: float = 0.0,
                        noise_std: float = 0.5) -> float:
    """
    T(t) = T_base + A · sin(2π·t/P + φ) + ε

    Parameters
    ----------
    tick          : simulation step (minutes)
    base_temp     : average temperature
    amplitude     : day‑night swing  (peak − mean)
    period        : one full cycle in ticks (default 1440 = 24h if tick=1min)
    phase_offset  : shift the peak hour
    noise_std     : Gaussian noise σ for sensor realism
    """
    angle = 2.0 * math.pi * tick / period + phase_offset
    temp = base_temp + amplitude * math.sin(angle)
    if noise_std > 0:
        temp += random.gauss(0, noise_std)
    return round(temp, 3)


# ──────────────────────────────────────────────
# 3. Light / PAR Model  (Photosynthetically Active Radiation)
# ──────────────────────────────────────────────

def light_intensity(tick: int,
                    max_par: float = 1200.0,
                    period: int = 1440,
                    sunrise_offset: float = 0.25) -> float:
    """
    Simplified PAR model — half‑sine during daytime, 0 at night.

    PAR(t) = max_par · max(0, sin(2π(t/P − offset)))
    """
    phase = (tick % period) / period - sunrise_offset
    value = max_par * max(0.0, math.sin(2.0 * math.pi * phase))
    return round(value, 2)


# ──────────────────────────────────────────────
# 4. Nutrient Uptake & Decay
# ──────────────────────────────────────────────

@dataclass
class NutrientParams:
    uptake_rate_n: float = 0.02   # mg/kg per tick consumed by crop
    uptake_rate_p: float = 0.008
    uptake_rate_k: float = 0.012
    decay_rate: float = 0.001     # natural leaching / volatilisation


def update_nutrients(state: SoilState,
                     params: NutrientParams | None = None,
                     fertilizer_n: float = 0.0,
                     fertilizer_p: float = 0.0,
                     fertilizer_k: float = 0.0) -> tuple[float, float, float]:
    """
    N(t+1) = N(t) − uptake − decay + fertilizer
    Returns (new_N, new_P, new_K).
    """
    if params is None:
        params = NutrientParams()

    # Scale uptake by moisture availability (dry soil → poor uptake)
    moisture_factor = min(1.0, state.moisture / 50.0)

    new_n = state.nitrogen  - params.uptake_rate_n * moisture_factor \
                             - params.decay_rate * state.nitrogen   \
                             + fertilizer_n
    new_p = state.phosphorus - params.uptake_rate_p * moisture_factor \
                              - params.decay_rate * state.phosphorus  \
                              + fertilizer_p
    new_k = state.potassium  - params.uptake_rate_k * moisture_factor \
                              - params.decay_rate * state.potassium   \
                              + fertilizer_k

    return (round(max(0.0, new_n), 4),
            round(max(0.0, new_p), 4),
            round(max(0.0, new_k), 4))


# ──────────────────────────────────────────────
# 5. Full Single‑Step Update (combines all models)
# ──────────────────────────────────────────────

@dataclass
class EnvironmentInput:
    """External inputs for one simulation step."""
    irrigation: float = 0.0
    rainfall: float = 0.0
    humidity: float = 60.0
    wind_speed: float = 1.0
    fertilizer_n: float = 0.0
    fertilizer_p: float = 0.0
    fertilizer_k: float = 0.0


def step(state: SoilState,
         env: EnvironmentInput | None = None,
         nutrient_params: NutrientParams | None = None) -> SoilState:
    """
    Advance the simulation by one tick.  Pure function — no side effects.
    Returns a *new* SoilState (immutable‑style).
    """
    if env is None:
        env = EnvironmentInput()
    if nutrient_params is None:
        nutrient_params = NutrientParams()

    new_tick = state.tick + 1
    new_temp = temperature_at_tick(new_tick)
    new_moisture = compute_moisture(
        SoilState(moisture=state.moisture, temperature=new_temp, tick=new_tick),
        irrigation=env.irrigation,
        rainfall=env.rainfall,
        humidity=env.humidity,
        wind_speed=env.wind_speed,
    )
    new_n, new_p, new_k = update_nutrients(
        state, nutrient_params,
        fertilizer_n=env.fertilizer_n,
        fertilizer_p=env.fertilizer_p,
        fertilizer_k=env.fertilizer_k,
    )

    return SoilState(
        moisture=new_moisture,
        temperature=new_temp,
        nitrogen=new_n,
        phosphorus=new_p,
        potassium=new_k,
        tick=new_tick,
    )


# ──────────────────────────────────────────────
# 6. Batch simulation helper (for Task B / project reuse)
# ──────────────────────────────────────────────

def run_simulation(initial: SoilState | None = None,
                   env: EnvironmentInput | None = None,
                   nutrient_params: NutrientParams | None = None,
                   ticks: int = 1440) -> list[dict]:
    """
    Run *ticks* steps starting from *initial*.
    Returns a list of dicts (one per tick) for easy DataFrame conversion.
    """
    state = initial or SoilState()
    history: list[dict] = [state.to_dict()]
    for _ in range(ticks):
        state = step(state, env, nutrient_params)
        history.append(state.to_dict())
    return history


# ──────────────────────────────────────────────
# Quick sanity check when run as script
# ──────────────────────────────────────────────
if __name__ == "__main__":
    s = SoilState()
    print(f"Initial: {s.to_dict()}")
    for i in range(5):
        s = step(s)
        print(f"Tick {s.tick}: M={s.moisture}%  T={s.temperature}°C  "
              f"N={s.nitrogen} P={s.phosphorus} K={s.potassium}")

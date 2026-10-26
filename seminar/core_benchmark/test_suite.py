"""
test_benchmark.py — Comprehensive test suite for core_benchmark.

Tests:
  1. Physics models: conservation laws, bounds, boundary conditions.
  2. Task A endpoints: /health, /irrigate-event, /drought-alert.
  3. Task B endpoints: /health, /status, /control, /batch-simulate.
  4. Cost model: formulas, crossover traffic, edge cases.
  5. Harness helpers: stats calculation.
"""

from __future__ import annotations

import unittest
from fastapi.testclient import TestClient

from core_benchmark.physics_models import (
    SoilState,
    EnvironmentInput,
    NutrientParams,
    step,
    run_simulation,
    compute_moisture,
    evapotranspiration,
    drainage,
    temperature_at_tick,
    light_intensity,
    update_nutrients,
)
from core_benchmark.cost_model import (
    FaaSPricing,
    IaaSPricing,
    WorkloadProfile,
    calculate_cost,
    cost_over_time,
    calculate_crossover_traffic,
    TASK_A_PROFILE,
    TASK_B_PROFILE,
)
from core_benchmark.task_a_event import app as app_a
from core_benchmark.task_b_sim import app as app_b
from core_benchmark.harness import _compute_latency_stats


class TestPhysicsModels(unittest.TestCase):
    def test_moisture_bounds(self):
        s = SoilState(moisture=10.0, temperature=25.0)
        # Heavy rain should not exceed 100%
        new_m = compute_moisture(s, rainfall=200.0)
        self.assertLessEqual(new_m, 100.0)

        # High evapotranspiration should not drop below 0%
        s_dry = SoilState(moisture=1.0, temperature=50.0)
        new_dry = compute_moisture(s_dry, humidity=0.0, wind_speed=10.0)
        self.assertGreaterEqual(new_dry, 0.0)

    def test_temperature_cycle(self):
        # 24h cycle: t=0 and t=1440 should be close (excluding noise)
        t0 = temperature_at_tick(0, noise_std=0.0)
        t_24h = temperature_at_tick(1440, noise_std=0.0)
        self.assertAlmostEqual(t0, t_24h, places=2)

    def test_light_cycle(self):
        # Day peak vs night
        par_day = light_intensity(720)   # midday
        par_night = light_intensity(0)   # midnight
        self.assertGreater(par_day, 500.0)
        self.assertEqual(par_night, 0.0)

    def test_simulation_step(self):
        initial = SoilState(moisture=40.0, tick=0)
        next_state = step(initial)
        self.assertEqual(next_state.tick, 1)
        self.assertIsInstance(next_state.moisture, float)

    def test_batch_simulation(self):
        history = run_simulation(ticks=50)
        self.assertEqual(len(history), 51)  # 0 to 50 inclusive
        self.assertEqual(history[0]["tick"], 0)
        self.assertEqual(history[-1]["tick"], 50)


class TestTaskAEndpoints(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app_a)

    def test_health(self):
        r = self.client.get("/health")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["status"], "ok")

    def test_irrigate_event(self):
        payload = {
            "soil_moisture": 30.0,
            "soil_temperature": 25.0,
            "water_liters": 5.0,
            "rainfall_mm": 0.0,
            "humidity": 60.0,
            "wind_speed": 1.0,
            "nitrogen": 80.0,
            "phosphorus": 40.0,
            "potassium": 60.0,
            "tick": 1,
            "compute_intensity": 1000,
        }
        r = self.client.post("/irrigate-event", json=payload)
        self.assertEqual(r.status_code, 200)
        data = r.json()
        self.assertEqual(data["status"], "success")
        self.assertIn("new_soil_moisture", data)
        self.assertGreater(data["execution_time_ms"], 0.0)

    def test_drought_alert(self):
        payload = {"soil_moisture": 10.0, "threshold": 15.0, "tick": 5}
        r = self.client.post("/drought-alert", json=payload)
        self.assertEqual(r.status_code, 200)
        data = r.json()
        self.assertTrue(data["alert"])
        self.assertEqual(data["severity"], "warning")


class TestTaskBEndpoints(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app_b)

    def test_health(self):
        r = self.client.get("/health")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["status"], "ok")

    def test_status(self):
        r = self.client.get("/status")
        self.assertEqual(r.status_code, 200)
        data = r.json()
        self.assertEqual(data["mode"], "Continuous Long-Running")

    def test_control_lifecycle(self):
        # Start
        r = self.client.post("/control", json={"action": "start", "loop_interval": 0.05})
        self.assertEqual(r.status_code, 200)
        # Stop
        r = self.client.post("/control", json={"action": "stop", "loop_interval": 1.0})
        self.assertEqual(r.status_code, 200)
        # Reset
        r = self.client.post("/control", json={"action": "reset", "loop_interval": 1.0})
        self.assertEqual(r.status_code, 200)

    def test_batch_simulate(self):
        r = self.client.post("/batch-simulate", json={"ticks": 100, "loop_interval": 0.0, "initial_moisture": 35.0, "initial_temperature": 24.0})
        self.assertEqual(r.status_code, 200)
        data = r.json()
        self.assertEqual(data["ticks_computed"], 100)
        self.assertGreater(len(data["sample_points"]), 0)


class TestCostModel(unittest.TestCase):
    def test_task_a_faas_cheaper(self):
        res = calculate_cost(TASK_A_PROFILE)
        self.assertTrue(res.faas_cheaper)
        self.assertLess(res.faas_total_cost, 0.1)  # under 10 cents
        self.assertAlmostEqual(res.iaas_total_cost, 29.952, places=2)

    def test_task_b_iaas_cheaper(self):
        res = calculate_cost(TASK_B_PROFILE)
        self.assertFalse(res.faas_cheaper)  # IaaS is cheaper for continuous 24/7 load
        self.assertGreater(res.faas_total_cost, res.iaas_total_cost)

    def test_crossover_traffic_calculation(self):
        co = calculate_crossover_traffic(avg_execution_seconds=0.2, ram_gb=0.25)
        self.assertGreater(co["crossover_total_requests"], 0)
        self.assertGreater(co["crossover_reqs_per_hour"], 0)
        self.assertGreater(co["crossover_reqs_per_sec"], 0)


class TestHarnessStats(unittest.TestCase):
    def test_stats_computation(self):
        data = [10.0, 20.0, 30.0, 40.0, 50.0]
        stats = _compute_latency_stats(data)
        self.assertEqual(stats.count, 5)
        self.assertEqual(stats.min_ms, 10.0)
        self.assertEqual(stats.max_ms, 50.0)
        self.assertEqual(stats.median_ms, 30.0)


if __name__ == "__main__":
    unittest.main()

from __future__ import annotations
import argparse
from pathlib import Path

from simulation import Farm, load_scenario, load_map_from_csv
from sensors import AdaptiveSensorSuite
from communication import MQTTClient
from storage import Repository
from analytics import compute_adaptive_sampling_economics
from utils.logger import get_logger


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--scenario", default="normal")
    parser.add_argument("--steps", type=int, default=144)
    parser.add_argument("--map", default="config/maps/default_farm_map.csv")
    args = parser.parse_args()

    logger = get_logger("virtual_farm_lab")
    scenario = load_scenario(args.scenario)
    zones = load_map_from_csv(args.map)
    farm = Farm(scenario=scenario, zone_specs=zones)
    sensor_suite = AdaptiveSensorSuite(list(farm.zones.keys()))
    mqtt_client = MQTTClient()
    mqtt_client.connect()
    repo = Repository(db_path=Path("data/virtual_farm_lab.db"))

    logger.info("Virtual Farm Lab started: %s", farm.summary())

    for _ in range(args.steps):
        snap = farm.step(dt_minutes=10)
        agg = farm.aggregate_metrics()
        repo.add(agg)
        telemetry = sensor_suite.sample_farm(snap)
        if telemetry is not None:
            mqtt_client.publish("telemetry", telemetry)

    econ = compute_adaptive_sampling_economics(num_zones=len(farm.zones))
    logger.info(
        "Simulation completed: steps=%d, samples_taken=%d, samples_saved=%d, bandwidth_saved=%.1f%%, final=%s",
        args.steps,
        farm.total_sensor_samples_taken,
        farm.total_samples_saved_by_adaptive,
        econ["bandwidth_and_battery_saved_pct"],
        farm.summary(),
    )
    mqtt_client.disconnect()


if __name__ == "__main__":
    main()

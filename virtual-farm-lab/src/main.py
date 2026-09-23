"""Application entry point for the initial Virtual Farm Lab skeleton."""

from simulation import Environment, Farm, Nutrient, Scenario, Soil, Water
from utils.logger import get_logger


def main() -> None:
    """Run a minimal startup flow using placeholder simulation objects."""
    logger = get_logger("virtual_farm_lab")

    environment = Environment()
    soil = Soil()
    water = Water()
    nutrient = Nutrient()
    scenario = Scenario(name="baseline")
    farm = Farm(environment=environment, soil=soil, water=water, nutrient=nutrient, scenario=scenario)

    logger.info("Virtual Farm Lab skeleton started: %s", farm.summary())


if __name__ == "__main__":
    main()

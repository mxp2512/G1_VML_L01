"""Farm aggregate placeholder that composes simulation domain components."""

from dataclasses import dataclass

from .environment import Environment
from .nutrient import Nutrient
from .scenario import Scenario
from .soil import Soil
from .water import Water


@dataclass
class Farm:
    """Minimal aggregate root for the farm simulation structure."""

    environment: Environment
    soil: Soil
    water: Water
    nutrient: Nutrient
    scenario: Scenario

    def summary(self) -> str:
        """Return a concise, human-readable state summary."""
        return (
            f"scenario={self.scenario.name}, temp={self.environment.temperature_c}C, "
            f"humidity={self.environment.humidity_pct}%, soil_moisture={self.soil.moisture_pct}%"
        )

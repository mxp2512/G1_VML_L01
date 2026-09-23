"""Scenario placeholder for selecting preconfigured simulation conditions."""

from dataclasses import dataclass


@dataclass
class Scenario:
    """Represents a named scenario to apply to the simulation."""

    name: str

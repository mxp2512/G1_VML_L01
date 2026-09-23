"""MQTT client placeholder for future broker connectivity."""


class MQTTClient:
    """Minimal MQTT client interface without real broker implementation."""

    def connect(self) -> None:
        """Placeholder connect method."""

    def publish(self, topic: str, payload: str) -> None:
        """Placeholder publish method for future implementation."""
        _ = (topic, payload)

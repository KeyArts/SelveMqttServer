"""
Konfiguration für die selve-mqtt-Bridge.

Wird aus einer YAML-Datei geladen (siehe config/config.yaml), mit
optionalen Umgebungsvariablen-Overrides – nützlich für Docker/systemd,
wenn kein Klartext-Passwort in der Datei liegen soll.

Umgebungsvariablen (alle optional, überschreiben den YAML-Wert):
    SELVE_BACKEND
    SELVE_SERIAL_PORT
    SELVE_MQTT_HOST
    SELVE_MQTT_PORT
    SELVE_MQTT_USER
    SELVE_MQTT_PASSWORD
    SELVE_BASE_TOPIC
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

import yaml

DEFAULT_MQTT_PORT = 1883
DEFAULT_BASE_TOPIC = "selve"
DEFAULT_BACKEND = "real"
VALID_BACKENDS = ("real", "simulator")


@dataclass
class BridgeConfig:
    serial_port: str
    mqtt_host: str = "localhost"
    mqtt_port: int = DEFAULT_MQTT_PORT
    mqtt_user: Optional[str] = None
    mqtt_password: Optional[str] = None
    base_topic: str = DEFAULT_BASE_TOPIC
    # "real": echter Selve USB-RF-Gateway-Stick über serial_port.
    # "simulator": serial_port zeigt stattdessen auf einen laufenden
    # SelveSimulator (siehe ../SelveSimulator/README.md). Die Bridge
    # verbindet sich in beiden Fällen identisch über python-selve-new –
    # backend dient nur der Absicht/Klarheit (Log-Ausgabe, Validierung),
    # nicht der eigentlichen Transport-Auswahl.
    backend: str = DEFAULT_BACKEND

    @classmethod
    def load(cls, path: str | Path = "config/config.yaml") -> "BridgeConfig":
        """Lädt die Konfiguration aus YAML-Datei + Umgebungsvariablen.

        Die Datei ist optional: fehlt sie, wird ausschließlich aus
        Umgebungsvariablen gelesen (Docker-Setups ohne gemountete Datei).
        """
        data: dict[str, Any] = {}
        config_path = Path(path)
        if config_path.is_file():
            with config_path.open("r", encoding="utf-8") as fh:
                data = yaml.safe_load(fh) or {}

        mqtt = data.get("mqtt", {}) or {}

        def env(name: str, default: Any = None) -> Any:
            return os.environ.get(name, default)

        serial_port = env("SELVE_SERIAL_PORT", data.get("serial_port"))
        if not serial_port:
            raise ValueError(
                "serial_port ist nicht gesetzt (config.yaml: serial_port, "
                "oder Umgebungsvariable SELVE_SERIAL_PORT)"
            )

        backend = env("SELVE_BACKEND", data.get("backend", DEFAULT_BACKEND))
        if backend not in VALID_BACKENDS:
            raise ValueError(
                f"backend '{backend}' ungültig – erlaubt: {', '.join(VALID_BACKENDS)} "
                "(config.yaml: backend, oder Umgebungsvariable SELVE_BACKEND)"
            )

        return cls(
            serial_port=serial_port,
            mqtt_host=env("SELVE_MQTT_HOST", mqtt.get("host", "localhost")),
            mqtt_port=int(env("SELVE_MQTT_PORT", mqtt.get("port", DEFAULT_MQTT_PORT))),
            mqtt_user=env("SELVE_MQTT_USER", mqtt.get("username")),
            mqtt_password=env("SELVE_MQTT_PASSWORD", mqtt.get("password")),
            base_topic=env("SELVE_BASE_TOPIC", data.get("base_topic", DEFAULT_BASE_TOPIC)),
            backend=backend,
        )

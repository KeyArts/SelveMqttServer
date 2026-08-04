"""
selve-mqtt bridge – vollständig überarbeitete Version
Korrekte MQTT Discovery Payloads nach aktuellem HA-Standard (2024+).

Topic-Schema
============
State  (Pi → HA):
  selve/cover/<prefix>_<id>/state        open | closed | opening | closing | stopped
  selve/cover/<prefix>_<id>/position     0–100  (0 = geschlossen)
  selve/cover/<prefix>_<id>/availability online | offline

Command (HA → Pi):
  selve/cover/<prefix>_<id>/set          OPEN | CLOSE | STOP
  selve/cover/<prefix>_<id>/set_position 0–100

Discovery (Pi → HA, retained):
  homeassistant/cover/selve_<prefix>_<id>/config   JSON

Sensor (Pi → HA):
  selve/sensor/<id>/state          Wert
  selve/sensor/<id>/availability   online | offline

Gateway:
  selve/gateway/availability   online | offline
  selve/gateway/state          JSON
"""

import asyncio
import json
import logging
from typing import Any

import aiomqtt
from selve import Selve

from .config import BridgeConfig

logger = logging.getLogger(__name__)


class SelveMqttBridge:
    def __init__(self, config: BridgeConfig):
        self.config = config
        self.gateway: Selve | None = None
        self.mqtt: aiomqtt.Client | None = None
        self._running = False
        # Cache: uid → device-Objekt, für schnellen Lookup im Command-Handler
        self._device_map: dict[str, Any] = {}

    # ------------------------------------------------------------------ #
    #  Lebenszyklus                                                        #
    # ------------------------------------------------------------------ #

    async def start(self):
        logger.info("Starte Selve-MQTT-Bridge …")
        self._running = True

        if self.config.backend == "simulator":
            logger.warning(
                "Backend=simulator: erwarte SelveSimulator auf %s "
                "(siehe ../SelveSimulator/README.md) – KEIN echter Stick!",
                self.config.serial_port,
            )
        else:
            logger.info("Backend=real: verbinde mit echtem Stick auf %s", self.config.serial_port)

        self.gateway = Selve(port=self.config.serial_port)
        self.gateway.register_callback(self._on_device_state_change)

        try:
            await self.gateway.setup()
        except Exception as exc:
            logger.error("Gateway-Setup fehlgeschlagen: %s", exc)
            raise

        logger.info("Gateway verbunden: %s", self.config.serial_port)

        async with aiomqtt.Client(
            hostname=self.config.mqtt_host,
            port=self.config.mqtt_port,
            username=self.config.mqtt_user or None,
            password=self.config.mqtt_password or None,
            will=aiomqtt.Will(
                topic=f"{self.config.base_topic}/gateway/availability",
                payload="offline",
                retain=True,
            ),
        ) as client:
            self.mqtt = client
            await self._publish_gateway_online()
            await self._discover_and_publish_all()
            await self._subscribe_commands()

            logger.info("Bridge läuft – warte auf Befehle …")
            async for message in client.messages:
                if not self._running:
                    break
                await self._handle_command(message)

        if self.gateway:
            try:
                await self.gateway.stopWorker()
            except Exception:
                pass

    # ------------------------------------------------------------------ #
    #  Discovery                                                           #
    # ------------------------------------------------------------------ #

    async def _discover_and_publish_all(self):
        devices = self.gateway.discover_devices()
        groups  = self.gateway.discover_groups()
        sensors = (
            self.gateway.discover_sensors()
            if hasattr(self.gateway, "discover_sensors") else []
        )
        logger.info(
            "Gefunden: %d Geräte, %d Gruppen, %d Sensoren",
            len(devices), len(groups), len(sensors),
        )
        for dev in devices:
            await self._publish_cover_discovery(dev, prefix="device")
            self._device_map[f"device_{dev.id}"] = dev
            await self._publish_cover_state(dev, prefix="device")

        for grp in groups:
            await self._publish_cover_discovery(grp, prefix="group")
            self._device_map[f"group_{grp.id}"] = grp
            await self._publish_cover_state(grp, prefix="group")

        for sen in sensors:
            await self._publish_sensor_discovery(sen)
            await self._publish_sensor_state(sen)

    # ------------------------------------------------------------------ #
    #  Discovery-Payloads (HA-Format 2024+)                               #
    # ------------------------------------------------------------------ #

    async def _publish_cover_discovery(self, device, prefix: str):
        """
        Veröffentlicht einen MQTT-Discovery-Config-Payload.
        Felder nach: https://www.home-assistant.io/integrations/cover.mqtt/
        """
        uid  = f"selve_{prefix}_{device.id}"
        name = getattr(device, "name", None) or f"Selve {prefix.capitalize()} {device.id}"
        base = f"{self.config.base_topic}/cover/{prefix}_{device.id}"

        payload = {
            # Pflichtfelder
            "name": name,
            "unique_id": uid,
            # Gerätegruppierung in der HA-Geräteübersicht
            "device": {
                "identifiers": [uid],
                "name": name,
                "manufacturer": "Selve",
                "model": "commeo/iveo USB-RF-Gateway",
                "sw_version": "selve-mqtt-bridge",
            },
            # Availability
            "availability_topic": f"{base}/availability",
            "payload_available": "online",
            "payload_not_available": "offline",
            # State
            "state_topic": f"{base}/state",
            "state_open": "open",
            "state_closed": "closed",
            "state_opening": "opening",
            "state_closing": "closing",
            "state_stopped": "stopped",
            # Position (0 = geschlossen, 100 = offen — HA-Standard)
            "position_topic": f"{base}/position",
            "set_position_topic": f"{base}/set_position",
            "position_open": 100,
            "position_closed": 0,
            # Befehle
            "command_topic": f"{base}/set",
            "payload_open": "OPEN",
            "payload_close": "CLOSE",
            "payload_stop": "STOP",
            # Kein Optimistic-Modus: HA wartet auf echte State-Updates
            "optimistic": False,
            # Retain damit HA nach Neustart sofort den letzten Stand kennt
            "retain": True,
            # Geräteklasse
            "device_class": "shutter",
        }

        config_topic = f"homeassistant/cover/{uid}/config"
        await self.mqtt.publish(config_topic, json.dumps(payload), retain=True)
        # Gerät sofort als "online" markieren
        await self.mqtt.publish(f"{base}/availability", "online", retain=True)
        logger.debug("Discovery: %s → %s", name, config_topic)

    async def _publish_sensor_discovery(self, sensor):
        uid  = f"selve_sensor_{sensor.id}"
        name = getattr(sensor, "name", None) or f"Selve Sensor {sensor.id}"
        base = f"{self.config.base_topic}/sensor/{sensor.id}"

        payload = {
            "name": name,
            "unique_id": uid,
            "device": {
                "identifiers": [uid],
                "name": name,
                "manufacturer": "Selve",
                "model": "commeo Sensor",
            },
            "availability_topic": f"{base}/availability",
            "state_topic": f"{base}/state",
        }
        await self.mqtt.publish(
            f"homeassistant/sensor/{uid}/config",
            json.dumps(payload),
            retain=True,
        )
        await self.mqtt.publish(f"{base}/availability", "online", retain=True)

    # ------------------------------------------------------------------ #
    #  State-Veröffentlichung                                              #
    # ------------------------------------------------------------------ #

    async def _publish_gateway_online(self):
        base = f"{self.config.base_topic}/gateway"
        await self.mqtt.publish(f"{base}/availability", "online", retain=True)

        info: dict[str, Any] = {}
        for attr, method in [
            ("firmware", "firmwareGetVersion"),
            ("serial",   "getGatewaySerial"),
        ]:
            try:
                info[attr] = str(await getattr(self.gateway, method)())
            except Exception:
                pass

        await self.mqtt.publish(f"{base}/state", json.dumps(info), retain=True)
        logger.info("Gateway online: %s", info)

    async def _publish_cover_state(self, device, prefix: str):
        base = f"{self.config.base_topic}/cover/{prefix}_{device.id}"

        # Positionswert aus Geräteobjekt lesen (Attributname je nach Library-Version)
        pos = (
            getattr(device, "target_value", None)
            or getattr(device, "value", None)
        )

        if pos is not None:
            pos_int = int(pos)
            await self.mqtt.publish(f"{base}/position", str(pos_int), retain=True)

            if pos_int == 0:
                state = "closed"
            elif pos_int == 100:
                state = "open"
            else:
                state = "stopped"

            await self.mqtt.publish(f"{base}/state", state, retain=True)
            logger.debug("State update %s_%s: pos=%d state=%s", prefix, device.id, pos_int, state)

    async def _publish_sensor_state(self, sensor):
        base = f"{self.config.base_topic}/sensor/{sensor.id}"
        value = getattr(sensor, "value", None)
        if value is not None:
            await self.mqtt.publish(f"{base}/state", str(value))

    # ------------------------------------------------------------------ #
    #  Callback (Gateway → MQTT)                                           #
    # ------------------------------------------------------------------ #

    async def _on_device_state_change(self, device):
        logger.debug("Statusänderung Gerät %s: %s", device.id, getattr(device, "target_value", "?"))
        # Prefix aus Device-Map ermitteln
        for key, cached in self._device_map.items():
            if cached.id == device.id:
                prefix = key.split("_")[0]
                await self._publish_cover_state(device, prefix=prefix)
                return
        # Fallback falls Gerät nicht im Cache
        await self._publish_cover_state(device, prefix="device")

    # ------------------------------------------------------------------ #
    #  Command-Handling (HA → Gateway)                                     #
    # ------------------------------------------------------------------ #

    async def _subscribe_commands(self):
        base = self.config.base_topic
        await self.mqtt.subscribe(f"{base}/cover/+/set")
        await self.mqtt.subscribe(f"{base}/cover/+/set_position")
        logger.info("Subscribed: %s/cover/+/set[_position]", base)

    async def _handle_command(self, message: aiomqtt.Message):
        topic   = str(message.topic)
        payload = message.payload.decode().strip()
        parts   = topic.split("/")

        if len(parts) < 4:
            return

        device_key = parts[-2]   # z.B. "device_3" oder "group_1"
        command    = parts[-1]   # "set" oder "set_position"

        device = self._device_map.get(device_key)
        if device is None:
            logger.warning("Unbekanntes Gerät: %s", device_key)
            return

        try:
            if command == "set":
                await self._execute_command(device, payload, device_key)
            elif command == "set_position":
                if payload.isdigit():
                    pos = int(payload)
                    if 0 <= pos <= 100:
                        # Optimistic state update für schnellere UI-Reaktion
                        prefix = device_key.split("_")[0]
                        base   = f"{self.config.base_topic}/cover/{device_key}"
                        state  = "opening" if pos > 0 else "closing"
                        await self.mqtt.publish(f"{base}/state", state)
                        await device.set_position(pos)
                        logger.info("set_position %s → %d%%", device_key, pos)
                    else:
                        logger.warning("Position außerhalb 0–100: %s", payload)
                else:
                    logger.warning("Ungültige Position: %s", payload)
        except Exception as exc:
            logger.error("Fehler bei %s auf %s: %s", command, device_key, exc)

    async def _execute_command(self, device, payload: str, device_key: str):
        cmd  = payload.upper()
        base = f"{self.config.base_topic}/cover/{device_key}"

        if cmd == "OPEN":
            await self.mqtt.publish(f"{base}/state", "opening")
            await device.open()
        elif cmd == "CLOSE":
            await self.mqtt.publish(f"{base}/state", "closing")
            await device.close()
        elif cmd == "STOP":
            await device.stop()
            await self.mqtt.publish(f"{base}/state", "stopped")
        else:
            logger.warning("Unbekannter Befehl: %s", payload)
            return

        logger.info("%s → %s", device_key, cmd)

"""
selve-mqtt bridge – nutzt python-selve-new (Kannix2005/python-selve-new).

Korrekte MQTT Discovery Payloads nach aktuellem HA-Standard (2024+).

Wichtiger Hinweis zur Positions-Konvention:
python-selve-new gibt device.value/targetValue in der SELVE-eigenen Skala
zurück (0 = offen, 100 = geschlossen – siehe SELVE XML Spezifikation Kap.
4.8/10.1). Home Assistants cover.mqtt erwartet die genau umgekehrte Skala
(0 = geschlossen, 100 = offen, siehe position_open/position_closed unten
in _publish_cover_discovery). Jede Positions-Umrechnung in diesem Modul
invertiert daher bewusst (100 - x) – das ist kein Bug.

Topic-Schema
============
State  (Pi → HA):
  selve/cover/<prefix>_<id>/state        open | closed | opening | closing | stopped
  selve/cover/<prefix>_<id>/position     0–100  (HA-Konvention: 0 = geschlossen)
  selve/cover/<prefix>_<id>/availability online | offline

Command (HA → Pi):
  selve/cover/<prefix>_<id>/set          OPEN | CLOSE | STOP
  selve/cover/<prefix>_<id>/set_position 0–100  (HA-Konvention: 0 = geschlossen)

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
from selve.util.protocol import SelveTypes

from .config import BridgeConfig

logger = logging.getLogger(__name__)


def _ha_position(selve_value) -> "int | None":
    """SELVE-Skala (0=offen, 100=geschlossen) -> HA-Skala (0=geschlossen, 100=offen)."""
    if selve_value is None:
        return None
    return 100 - int(selve_value)


def _ha_to_selve_position(ha_position: int) -> int:
    """HA-Skala -> SELVE-Skala (siehe _ha_position)."""
    return 100 - int(ha_position)


class SelveMqttBridge:
    def __init__(self, config: BridgeConfig):
        self.config = config
        self.gateway: Selve | None = None
        self.mqtt: aiomqtt.Client | None = None
        self._running = False
        # Cache: uid → device-Objekt (SelveDevice/IveoDevice/SelveGroup), für
        # schnellen Lookup im Command-Handler.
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
        # Wird synchron aufgerufen (siehe _fire_callbacks in python-selve-new) -
        # _on_device_state_change darf daher kein "async def" sein.
        self.gateway.register_callback(self._on_device_state_change)

        try:
            # discover=True: liest beim Verbindungsaufbau alle angelernten
            # Geräte/Gruppen/Sensoren/IVEO-Kanäle ein (siehe python-selve-new
            # Selve._discover_unlocked) und aktiviert danach den Event-Modus.
            await self.gateway.setup(discover=True)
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
        # setup(discover=True) hat devices/groups/iveo/sensoren bereits
        # eingelesen (siehe python-selve-new Selve.devices, ein Dict pro
        # SelveTypes). Commeo- und Iveo-Aktore werden beide als "device_"
        # veröffentlicht - für HA ist der Unterschied irrelevant, beides
        # sind Cover-Entities.
        commeo_devices = list(self.gateway.devices[SelveTypes.DEVICE.value].values())
        iveo_devices = list(self.gateway.devices[SelveTypes.IVEO.value].values())
        devices = commeo_devices + iveo_devices
        groups = list(self.gateway.devices[SelveTypes.GROUP.value].values())
        sensors = list(self.gateway.devices[SelveTypes.SENSOR.value].values())

        logger.info(
            "Gefunden: %d Geräte (%d Commeo, %d Iveo), %d Gruppen, %d Sensoren",
            len(devices), len(commeo_devices), len(iveo_devices), len(groups), len(sensors),
        )
        for dev in devices:
            await self._publish_cover_discovery(dev, prefix="device")
            self._device_map[f"device_{dev.id}"] = dev
            await self._publish_cover_state(dev, prefix="device")

        for grp in groups:
            await self._publish_cover_discovery(grp, prefix="group")
            self._device_map[f"group_{grp.id}"] = grp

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
            # Position (0 = geschlossen, 100 = offen — HA-Standard, siehe
            # Modul-Docstring zur Umrechnung aus der SELVE-eigenen Skala)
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
        try:
            # getGatewaySerial() gibt bereits einen String zurück, aber
            # firmwareGetVersion() das volle Response-Objekt (.version) -
            # str(response) selbst ergäbe nur "<...Response object at 0x...>".
            info["firmware"] = str((await self.gateway.firmwareGetVersion()).version)
        except Exception:
            pass
        try:
            info["serial"] = str(await self.gateway.getGatewaySerial())
        except Exception:
            pass

        await self.mqtt.publish(f"{base}/state", json.dumps(info), retain=True)
        logger.info("Gateway online: %s", info)

    async def _publish_cover_state(self, device, prefix: str):
        base = f"{self.config.base_topic}/cover/{prefix}_{device.id}"

        # device.value liegt in SELVE-Skala vor (0=offen, 100=geschlossen,
        # None=unbekannt - siehe python-selve-new); HA erwartet 0=geschlossen,
        # 100=offen (siehe Modul-Docstring).
        ha_pos = _ha_position(getattr(device, "value", None))
        if ha_pos is None:
            logger.debug("Position von %s_%s unbekannt, überspringe State-Update", prefix, device.id)
            return

        await self.mqtt.publish(f"{base}/position", str(ha_pos), retain=True)

        movement_state = getattr(device, "state", None)
        state_name = getattr(movement_state, "name", "")
        if state_name == "UP_ON":
            state = "opening"
        elif state_name == "DOWN_ON":
            state = "closing"
        elif ha_pos <= 0:
            state = "closed"
        elif ha_pos >= 100:
            state = "open"
        else:
            state = "stopped"

        await self.mqtt.publish(f"{base}/state", state, retain=True)
        logger.debug("State update %s_%s: pos=%d state=%s", prefix, device.id, ha_pos, state)

    async def _publish_sensor_state(self, sensor):
        base = f"{self.config.base_topic}/sensor/{sensor.id}"
        value = getattr(sensor, "tempAnalog", None)
        if value is not None:
            await self.mqtt.publish(f"{base}/state", str(value))

    # ------------------------------------------------------------------ #
    #  Callback (Gateway → MQTT)                                           #
    # ------------------------------------------------------------------ #

    def _on_device_state_change(self, device):
        """Wird von python-selve-new SYNCHRON aufgerufen (siehe
        Selve._fire_callbacks) - kein "async def"! Die eigentliche
        MQTT-Veröffentlichung läuft als Task im selben Event-Loop."""
        if self.mqtt is None:
            return  # noch nicht verbunden (z.B. während setup()/discover())
        asyncio.create_task(self._publish_changed_device(device))

    async def _publish_changed_device(self, device):
        try:
            for key, cached in self._device_map.items():
                if cached is device or getattr(cached, "id", None) == getattr(device, "id", None):
                    prefix = key.split("_")[0]
                    if prefix == "device":
                        await self._publish_cover_state(device, prefix="device")
                    return
            logger.debug("Statusänderung für unbekanntes Gerät %s ignoriert", getattr(device, "id", "?"))
        except Exception:
            logger.exception("Fehler beim Veröffentlichen der Statusänderung")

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
                if device_key.startswith("group_"):
                    # python-selve-new bietet für Gruppen nur Auf/Ab/Stopp an,
                    # kein direktes Positions-Kommando.
                    logger.warning("set_position wird für Gruppen nicht unterstützt: %s", device_key)
                elif payload.isdigit():
                    ha_pos = int(payload)
                    if 0 <= ha_pos <= 100:
                        base  = f"{self.config.base_topic}/cover/{device_key}"
                        state = "opening" if ha_pos > 0 else "closing"
                        await self.mqtt.publish(f"{base}/state", state)
                        await self.gateway.moveDevicePos(device, _ha_to_selve_position(ha_pos))
                        logger.info("set_position %s → %d%% (HA)", device_key, ha_pos)
                    else:
                        logger.warning("Position außerhalb 0–100: %s", payload)
                else:
                    logger.warning("Ungültige Position: %s", payload)
        except Exception as exc:
            logger.error("Fehler bei %s auf %s: %s", command, device_key, exc)

    async def _execute_command(self, device, payload: str, device_key: str):
        cmd     = payload.upper()
        base    = f"{self.config.base_topic}/cover/{device_key}"
        is_group = device_key.startswith("group_")

        if cmd == "OPEN":
            await self.mqtt.publish(f"{base}/state", "opening")
            if is_group:
                await self.gateway.moveGroupUp(device)
            else:
                await self.gateway.moveDeviceUp(device)
        elif cmd == "CLOSE":
            await self.mqtt.publish(f"{base}/state", "closing")
            if is_group:
                await self.gateway.moveGroupDown(device)
            else:
                await self.gateway.moveDeviceDown(device)
        elif cmd == "STOP":
            if is_group:
                await self.gateway.stopGroup(device)
            else:
                await self.gateway.stopDevice(device)
            await self.mqtt.publish(f"{base}/state", "stopped")
        else:
            logger.warning("Unbekannter Befehl: %s", payload)
            return

        logger.info("%s → %s", device_key, cmd)

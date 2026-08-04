# SelveMqttBridge

MQTT-Bridge für Selve commeo/iveo Rolladenmotoren. Läuft als Satellit auf
einem Raspberry Pi mit angeschlossenem Selve USB-RF-Gateway-Stick und
veröffentlicht Geräte, Gruppen und Sensoren per MQTT Discovery in Home
Assistant.

Hintergrund und Gesamtarchitektur: siehe
[../selve-mqtt-README.md](../selve-mqtt-README.md).
Für die HA-seitige Konfiguration (Packages, Lovelace-Dashboard) siehe
[SelveMqttHomeAssistantIntegration](../SelveMqttHomeAssistantIntegration).

## Installation

```bash
pip install -r requirements.txt
```

## Konfiguration

`config/config.yaml` anpassen (mindestens `serial_port` und `mqtt.host`):

```yaml
serial_port: /dev/ttyUSB0

mqtt:
  host: 192.168.1.10
  port: 1883
  username: selve
  password: geheim

base_topic: selve
```

Jeder Wert lässt sich auch per Umgebungsvariable überschreiben (nützlich
für Docker/systemd, wenn kein Klartext-Passwort in der Datei liegen soll):

| Variable | Überschreibt |
|---|---|
| `SELVE_SERIAL_PORT` | `serial_port` |
| `SELVE_MQTT_HOST` | `mqtt.host` |
| `SELVE_MQTT_PORT` | `mqtt.port` |
| `SELVE_MQTT_USER` | `mqtt.username` |
| `SELVE_MQTT_PASSWORD` | `mqtt.password` |
| `SELVE_BASE_TOPIC` | `base_topic` |

## Starten

```bash
python main.py --config config/config.yaml
```

Beendet sich sauber bei `Strg+C` (SIGINT) bzw. `SIGTERM`.

## Topic-Schema, Discovery-Format

Siehe [../selve-mqtt-README.md](../selve-mqtt-README.md#topic-schema).

## Dateien

```
SelveMqttBridge/
├── main.py                    Einstiegspunkt, Signal-Handling
├── requirements.txt
├── selve_mqtt/
│   ├── bridge.py               Bridge-Kernlogik
│   └── config.py               Konfiguration (YAML + Umgebungsvariablen)
└── config/
    └── config.yaml             Anpassen: serial_port + mqtt.host
```

## Bekannte Lücken

- Kein systemd-Unit-File und kein Dockerfile/docker-compose bisher – im
  Root-README als Zielbild beschrieben, aber noch nicht angelegt.
- Kein CLI-Testtool (`selve_cli.py`) bisher vorhanden.
- Die verwendeten `python-selve-new`-Attribut-/Methodennamen
  (`target_value`/`value`, `discover_sensors`, `firmwareGetVersion`, …)
  wurden nicht gegen eine konkrete Library-Version verifiziert – ggf.
  Anpassung nötig, sobald das gegen den echten Stick getestet wird.
- Getestet wurde bisher nur gegen [SelveSimulator](../SelveSimulator),
  nicht gegen echte Hardware.

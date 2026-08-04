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
backend: real          # "real" (echter Stick) oder "simulator" (siehe unten)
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
| `SELVE_BACKEND` | `backend` |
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

## Testen ohne echten Stick (Simulator statt Hardware)

`backend`/`serial_port` verweisen wahlweise auf einen echten Stick oder
auf einen laufenden [SelveSimulator](../SelveSimulator) – die Bridge
verbindet sich technisch in beiden Fällen identisch über
`serial_port`; `backend` dient nur der Klarheit im Log und in der
Config-Datei, wählt aber keinen anderen Codepfad.

1. Virtuelles Port-Paar + Simulator starten (Details:
   [SelveSimulator/README.md](../SelveSimulator/README.md)):

   ```bash
   # Linux/Pi:
   socat -d -d pty,raw,echo=0,link=/tmp/selve0 pty,raw,echo=0,link=/tmp/selve1 &
   python -m selve_sim.server --port /tmp/selve1 --loglevel DEBUG
   ```

2. In `config/config.yaml` dieser Bridge:

   ```yaml
   backend: simulator
   serial_port: /tmp/selve0
   ```

3. Bridge normal starten (`python main.py`). Beim Start erscheint eine
   Warnung im Log, dass gegen den Simulator statt gegen einen echten
   Stick verbunden wird.

**Hinweis:** Dieser Ablauf wurde bisher nicht End-to-End ausgeführt (kein
echter Testlauf von Bridge gegen laufenden Simulator über ein reales
Port-Paar) – siehe „Bekannte Lücken" unten.

## Topic-Schema, Discovery-Format

Siehe [../selve-mqtt-README.md](../selve-mqtt-README.md#topic-schema).

## Dateien

```
SelveMqttBridge/
├── main.py                    Einstiegspunkt, Signal-Handling
├── requirements.txt
├── selve_mqtt/
│   ├── bridge.py               Bridge-Kernlogik
│   └── config.py               Konfiguration (YAML + Umgebungsvariablen, backend/serial_port/mqtt)
└── config/
    └── config.yaml             Anpassen: backend, serial_port, mqtt.host
```

## Bekannte Lücken

- Kein systemd-Unit-File und kein Dockerfile/docker-compose bisher – im
  Root-README als Zielbild beschrieben, aber noch nicht angelegt.
- Kein CLI-Testtool (`selve_cli.py`) bisher vorhanden.
- Die verwendeten `python-selve-new`-Attribut-/Methodennamen
  (`target_value`/`value`, `discover_sensors`, `firmwareGetVersion`, …)
  wurden nicht gegen eine konkrete Library-Version verifiziert – ggf.
  Anpassung nötig, sobald das gegen den echten Stick getestet wird.
- Weder gegen einen echten Stick noch End-to-End gegen einen laufenden
  [SelveSimulator](../SelveSimulator) über ein reales Port-Paar getestet.
  Verifiziert wurde bisher nur `config.py` isoliert (YAML laden,
  Env-Override, Fehlerfall) sowie die Kompatibilität des
  XML-Protokolls anhand des Simulator-Quellcodes (`selve_sim/dispatcher.py`).

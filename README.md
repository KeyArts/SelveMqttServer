# SelveMqttBridge

MQTT-Bridge für Selve commeo/iveo Rolladenmotoren. Läuft als Satellit auf
einem Raspberry Pi mit angeschlossenem Selve USB-RF-Gateway-Stick und
veröffentlicht Geräte, Gruppen und Sensoren per MQTT Discovery in Home
Assistant.

Hintergrund und Gesamtarchitektur: siehe
[../selve-mqtt-README.md](../selve-mqtt-README.md).
Für die HA-seitige Konfiguration (Packages, Lovelace-Dashboard) siehe
[SelveMqttHomeAssistantIntegration](../SelveMqttHomeAssistantIntegration).

**Produktiv auf einem Raspberry Pi einrichten** (echter Stick, systemd-
Dienst, Schritt für Schritt): siehe
[RASPBERRY_PI_SETUP.md](RASPBERRY_PI_SETUP.md). Die folgenden Abschnitte
hier sind eher die Kurzreferenz/Entwicklersicht.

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

## Tests

```bash
pip install -r requirements.txt
pytest tests/ -v
```

`tests/test_interop.py` prüft die Bridge-Abhängigkeit `python-selve-new`
direkt gegen [SelveSimulator](../SelveSimulator) – ohne echten oder
virtuellen seriellen Port: Beide Seiten tauschen dieselben XML-Bytes aus,
die auch über eine echte Verbindung liefen (`LoopbackSimulator.send_raw()`
↔ `Selve.processResponse()`), nur der pyserial-Transport fehlt. Deckt
Ping, Geräte-/Gruppen-Discovery, Bitmasken, Bewegen (`command.device`)
und den Event→Callback-Weg ab, den `bridge.py` tatsächlich nutzt. Setzt
voraus, dass `SelveSimulator` neben diesem Repo ausgecheckt ist (siehe
`tests/conftest.py`).

## Topic-Schema, Discovery-Format

Siehe [../selve-mqtt-README.md](../selve-mqtt-README.md#topic-schema).

Wichtig: `python-selve-new`s `device.value`/`targetValue` folgen der
**SELVE-eigenen** Skala (0=offen, 100=geschlossen), HAs `cover.mqtt`
erwartet die **umgekehrte** Skala (0=geschlossen, 100=offen). `bridge.py`
invertiert das bewusst an der Schnittstelle (`_ha_position()`/
`_ha_to_selve_position()`) – siehe dessen Docstring.

## Dateien

```
SelveMqttBridge/
├── main.py                    Einstiegspunkt, Signal-Handling
├── requirements.txt
├── selve_mqtt/
│   ├── bridge.py               Bridge-Kernlogik
│   └── config.py               Konfiguration (YAML + Umgebungsvariablen, backend/serial_port/mqtt)
├── config/
│   └── config.yaml             Anpassen: backend, serial_port, mqtt.host
├── selve-mqtt.service          systemd-Unit (siehe RASPBERRY_PI_SETUP.md)
├── RASPBERRY_PI_SETUP.md       Schritt-für-Schritt-Anleitung für den Pi
└── tests/
    ├── conftest.py              Macht ../SelveSimulator importierbar
    └── test_interop.py          Interop-Tests gegen python-selve-new + SelveSimulator
```

## Bekannte Lücken

- systemd-Unit ist jetzt vorhanden (`selve-mqtt.service`,
  [RASPBERRY_PI_SETUP.md](RASPBERRY_PI_SETUP.md)), aber noch nicht auf
  echter Pi-Hardware durchgespielt. Kein Dockerfile/docker-compose bisher
  – im Root-README als Zielbild beschrieben, aber noch nicht umgesetzt.
- Kein CLI-Testtool (`selve_cli.py`) bisher vorhanden.
- Gruppen haben in `python-selve-new` keinen eigenen Positions-/
  Zustands-Feedback-Mechanismus (nur Auf/Ab/Stopp, kein `moveGroupPos`) –
  Gruppen-Entities in HA zeigen daher keinen Positionswert an, nur
  Befehle wirken.
- `set_position` wird für Gruppen nicht unterstützt (von der Bibliothek
  nicht angeboten) – die Bridge loggt in dem Fall nur eine Warnung.
- Sensor-Werte werden vereinfacht auf `tempAnalog` abgebildet; andere
  Sensor-Kanäle (Wind, Regen, Helligkeit, …) werden nicht separat
  veröffentlicht.
- Protokoll-Ebene ist durch `tests/test_interop.py` gegen die echte
  `python-selve-new`-Bibliothek verifiziert (siehe oben) – ein Test mit
  echtem Stick oder über ein reales serielles Port-Paar (statt
  In-Process-Austausch) steht aber weiterhin aus.

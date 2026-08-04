# Selve-Satellit auf dem Raspberry Pi einrichten

Schritt-für-Schritt-Anleitung, um `SelveMqttBridge` produktiv als Satellit
auf einem Raspberry Pi zu betreiben – mit echtem Selve USB-RF-Gateway-Stick,
dauerhaft laufend als systemd-Dienst.

Hintergrund/Architektur: siehe [../selve-mqtt-README.md](../selve-mqtt-README.md).
Nur dieses Repo (`SelveMqttBridge`) muss auf den Pi – `SelveSimulator` ist
ein reines Entwicklungswerkzeug für Tests ohne Hardware und wird hier
nicht gebraucht.

---

## 0. Voraussetzungen (Checkliste)

- [ ] Raspberry Pi Zero 2W (oder größer) mit Raspberry Pi OS
- [ ] Selve USB-RF-Gateway-Stick (Art. 297792)
- [ ] **Der Stick wurde bereits an einem Windows-PC mit der Selve-Software
      (`SELVE_USB-RFGateway_Installer`) an die Rollläden angelernt.**
      Das Anlernen der Aktore funktioniert nur mit dieser PC-Software am
      echten Stick – der Pi kann nur bereits angelernte Geräte steuern.
- [ ] Aktiver USB-Hub mit eigenem Netzteil (versorgt den Pi über den
      USB-Daten-Port und stellt USB-A für den Stick bereit)
- [ ] LAN-Kabel (empfohlen, siehe Root-README zur Begründung)
- [ ] Home Assistant läuft bereits im selben Netzwerk, Mosquitto-Broker
      installiert (siehe
      [SelveMqttHomeAssistantIntegration/README.md](../SelveMqttHomeAssistantIntegration/README.md),
      Abschnitt „Installation" → „Mosquitto Add-on einrichten")

---

## 1. Raspberry Pi OS aufsetzen

1. [Raspberry Pi Imager](https://www.raspberrypi.com/software/) auf einem
   anderen Rechner installieren.
2. Image wählen: **Raspberry Pi OS Lite (64-bit)** – reicht völlig,
   spart Ressourcen (kein Desktop nötig).
3. Vor dem Schreiben im Imager auf das Zahnrad-Symbol (erweiterte
   Optionen) klicken und einrichten:
   - Hostname (z.B. `selve-pi`)
   - SSH aktivieren, Passwort-Authentifizierung oder eigenen SSH-Key hinterlegen
   - WLAN-Zugangsdaten (falls kein LAN-Kabel) – LAN bleibt aber empfohlen
   - Benutzername/Passwort setzen
4. SD-Karte schreiben, in den Pi einlegen, **noch nicht** den Stick
   anschließen, Pi starten.
5. Per SSH verbinden:
   ```bash
   ssh pi@selve-pi.local
   ```

---

## 2. System vorbereiten

```bash
sudo apt update && sudo apt upgrade -y
sudo apt install -y git python3-venv python3-pip
python3 --version   # sollte 3.11 oder neuer sein
```

Den Nutzer (hier `pi`) in die `dialout`-Gruppe aufnehmen, damit er ohne
`sudo` auf den seriellen Port zugreifen darf:

```bash
sudo usermod -aG dialout $USER
```

**Danach einmal aus- und wieder einloggen** (Gruppenmitgliedschaft wird
erst bei einer neuen Session wirksam):

```bash
exit
ssh pi@selve-pi.local
groups   # "dialout" sollte jetzt in der Liste stehen
```

---

## 3. Stick anschließen und Port ermitteln

Jetzt den Selve-Stick (über den aktiven USB-Hub) anschließen.

```bash
dmesg | tail -20
```

Sollte eine Zeile wie `ch341-uart converter now attached to ttyUSB0` oder
`FTDI USB Serial Device converter now attached to ttyUSB0` zeigen (der
Stick nutzt laut Spezifikation einen FTDI FT234XD-Chip). Zur Kontrolle:

```bash
ls -l /dev/ttyUSB*
```

Falls mehrere USB-Seriell-Geräte am Pi hängen und sich die Nummerierung
(`ttyUSB0` vs. `ttyUSB1`) nach einem Neustart ändern könnte, lohnt sich
ein stabiler udev-Symlink:

```bash
lsusb    # idVendor:idProduct des Sticks ablesen, z.B. "0403:6015"
```

```bash
sudo tee /etc/udev/rules.d/99-selve-stick.rules > /dev/null <<'EOF'
SUBSYSTEM=="tty", ATTRS{idVendor}=="0403", ATTRS{idProduct}=="6015", SYMLINK+="selve-stick"
EOF
sudo udevadm control --reload-rules && sudo udevadm trigger
```

(idVendor/idProduct ggf. an die `lsusb`-Ausgabe anpassen – nicht blind
übernehmen.) Danach steht der Stick stabil unter `/dev/selve-stick` zur
Verfügung, unabhängig von der ttyUSB-Nummerierung.

---

## 4. Code holen und Abhängigkeiten installieren

```bash
mkdir -p ~/selve-mqtt && cd ~/selve-mqtt
git clone <URL-zu-SelveMqttBridge> SelveMqttBridge
cd SelveMqttBridge

python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

(Ein venv ist auf aktuellem Raspberry Pi OS nicht optional – `pip
install` systemweit schlägt dort standardmäßig mit
"externally-managed-environment" fehl.)

---

## 5. Konfigurieren

```bash
cp config/config.yaml config/config.yaml.bak   # Vorlage sichern
nano config/config.yaml
```

```yaml
backend: real
serial_port: /dev/selve-stick     # oder /dev/ttyUSB0, falls kein udev-Symlink angelegt

mqtt:
  host: 192.168.1.10              # IP/Hostname des Home-Assistant-Hosts
  port: 1883
  username: selve
  password: "<in HA/Mosquitto angelegtes Passwort>"

base_topic: selve
```

Der MQTT-Nutzer muss vorher im Mosquitto-Add-on angelegt werden – siehe
[SelveMqttHomeAssistantIntegration/README.md](../SelveMqttHomeAssistantIntegration/README.md).

---

## 6. Manueller Testlauf

**Vor** dem Einrichten als Dienst einmal manuell starten, um Fehler direkt
im Terminal zu sehen:

```bash
source venv/bin/activate
python main.py --config config/config.yaml
```

Erwartete Ausgabe (Auszug):

```
INFO Starte Selve-MQTT-Bridge …
INFO Backend=real: verbinde mit echtem Stick auf /dev/selve-stick
INFO Gateway verbunden: /dev/selve-stick
INFO Gefunden: N Geräte (X Commeo, Y Iveo), Z Gruppen, W Sensoren
INFO Bridge läuft – warte auf Befehle …
```

Falls "Gefunden: 0 Geräte …" erscheint, obwohl Geräte angelernt sind:
Stick nicht am PC vor-angelernt, falscher Port, oder Verkabelung/Hub-
Problem – siehe [Troubleshooting](#troubleshooting) unten.

Mit `Strg+C` beenden, wenn der Testlauf erfolgreich war.

---

## 7. Als systemd-Dienst einrichten

Die vorbereitete Unit-Datei [`selve-mqtt.service`](selve-mqtt.service)
kopieren und **die beiden Pfade darin an die tatsächliche Installation
anpassen** (`WorkingDirectory`, `ExecStart` – Vorgabe ist
`/home/pi/selve-mqtt/SelveMqttBridge`; bei abweichendem Nutzernamen oder
Installationsort auch `User`/`Group` anpassen):

```bash
sudo cp selve-mqtt.service /etc/systemd/system/
sudo nano /etc/systemd/system/selve-mqtt.service   # Pfade/User prüfen
```

Aktivieren und starten:

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now selve-mqtt.service
```

Status und Logs prüfen:

```bash
sudo systemctl status selve-mqtt.service
journalctl -u selve-mqtt.service -f      # laufend mitverfolgen
```

Der Dienst startet jetzt automatisch bei jedem Boot und bei einem Absturz
neu (`Restart=on-failure`).

---

## 8. In Home Assistant prüfen

**Einstellungen → Geräte & Dienste → MQTT → Geräte** – die Selve-Geräte
sollten dort automatisch auftauchen (MQTT Discovery, kein manuelles
Anlegen nötig). Details/Troubleshooting auf HA-Seite:
[SelveMqttHomeAssistantIntegration/README.md](../SelveMqttHomeAssistantIntegration/README.md).

---

## Troubleshooting

**"Gefunden: 0 Geräte" / Gateway-Setup fehlgeschlagen**
- Stick am PC mit der Selve-Software an die Rollläden angelernt? (Der Pi
  selbst kann keine neuen Aktore anlernen, nur bereits eingelernte
  steuern.)
- Richtiger Port in `config.yaml`? `ls -l /dev/ttyUSB*` bzw.
  `/dev/selve-stick` prüfen.
- Berechtigung: `groups` zeigt `dialout`? Sonst Schritt 2 wiederholen und
  neu einloggen.
- Aktiver USB-Hub mit eigenem Netzteil? Ein passiver Hub/zu wenig Strom
  über den Pi selbst führt zu instabilen/abbrechenden Verbindungen.

**Dienst startet nicht / crasht sofort**
```bash
journalctl -u selve-mqtt.service -n 50 --no-pager
```
zeigt die letzten Log-Zeilen. Häufige Ursachen: falscher Pfad in
`ExecStart`/`WorkingDirectory`, venv nicht unter dem erwarteten Pfad,
`config.yaml` fehlt oder ungültig.

**Geräte erscheinen nicht in HA**
- Läuft Mosquitto? MQTT-Zugangsdaten in `config.yaml` korrekt?
- In HA: **Entwicklertools → MQTT → Abonnieren** → Topic
  `homeassistant/cover/#` – kommen dort retained JSON-Nachrichten an?
  Wenn nein, prüfen ob die Bridge tatsächlich läuft (`systemctl status`)
  und sich erfolgreich mit MQTT verbunden hat (Log-Zeile "Gateway online").

**Rollläden reagieren invertiert (fährt "runter" wenn HA "auf" sagt, o.ä.)**
Sollte nach der Positions-Korrektur in `bridge.py` nicht mehr auftreten
(siehe [README.md](README.md), Abschnitt „Topic-Schema"). Falls doch:
Issue mit genauer Beschreibung des Verhaltens anlegen.

---

## Aktualisieren

```bash
cd ~/selve-mqtt/SelveMqttBridge
sudo systemctl stop selve-mqtt.service
git pull
source venv/bin/activate
pip install -r requirements.txt --upgrade
sudo systemctl start selve-mqtt.service
journalctl -u selve-mqtt.service -f
```

---

## Bekannte Grenzen dieser Anleitung

- Kein Docker/docker-compose-Weg beschrieben (nur nativ per systemd) –
  siehe Root-README für den ursprünglich angedachten Docker-Ansatz, der
  noch nicht umgesetzt ist.
- Die udev-Regel in Schritt 3 nutzt eine Beispiel-idVendor/idProduct-
  Kombination für FTDI-Chips – **immer** mit der tatsächlichen `lsusb`-
  Ausgabe des eigenen Sticks abgleichen, nicht blind übernehmen.
- Dieser Ablauf wurde nicht auf echter Pi-Hardware durchgespielt (siehe
  [README.md](README.md), Abschnitt „Bekannte Lücken") – Rückmeldungen,
  wo die Anleitung nicht zur Realität passt, bitte einpflegen.

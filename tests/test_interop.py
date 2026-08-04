"""
Interop-Test: python-selve-new (die Bibliothek, die bridge.py nutzt) gegen
SelveSimulator - ohne echten oder virtuellen seriellen Port.

Beide Seiten tauschen die exakten XML-Bytes aus, die auch über eine echte
serielle Verbindung liefen (SimulatorLoopback.send_raw() <-> Selve.
processResponse()) - nur der Transport (pyserial) fehlt. Das prüft direkt,
ob die Antworten des Simulators von der echten Client-Bibliothek korrekt
verstanden werden (Methodennamen, Feldreihenfolge, Bitmasken, Events) -
und schließt damit die in SelveMqttBridge/README.md unter "Bekannte
Lücken" genannte Lücke ("weder gegen einen echten Stick noch End-to-End
gegen einen laufenden SelveSimulator getestet") für den Protokoll-Teil.

Setzt voraus, dass SelveSimulator neben diesem Repo ausgecheckt ist (siehe
tests/conftest.py) und `pip install -r requirements.txt` (python-selve-new)
ausgeführt wurde.
"""

import asyncio

import pytest

selve = pytest.importorskip("selve")
selve_sim = pytest.importorskip("selve_sim")

from selve.commands.command import CommandDriveDown, CommandDrivePos, CommandStop
from selve.commands.device import DeviceGetIds, DeviceGetInfo, DeviceGetValues
from selve.commands.group import GroupRead
from selve.commands.iveo import IveoGetIds, IveoManual
from selve.commands.service import ServiceGetVersion, ServicePing
from selve.util import Util
from selve.util.protocol import DeviceCommandType, DriveCommandIveo

from selve_sim.server import LoopbackSimulator


async def _roundtrip(gw, sim, command):
    """Sendet ein echtes python-selve-new-Kommando an den Simulator und lässt
    die Bibliothek jede Antwort/jedes Event ganz normal verarbeiten."""
    responses = sim.send_raw(command.serializeToXML().decode())
    results = []
    for xml in responses:
        results.append(await gw.processResponse(xml))
    return results


@pytest.fixture
def gw():
    return selve.Selve(port="INTEROP-TEST")  # kein echter Port geöffnet


@pytest.fixture
def sim():
    s = LoopbackSimulator()
    s.open()
    return s


def test_ping(gw, sim):
    async def run():
        r = await _roundtrip(gw, sim, ServicePing())
        assert r[0] is not False and r[0] is not None
    asyncio.run(run())


def test_get_version_reports_simulator_serial(gw, sim):
    async def run():
        r = await _roundtrip(gw, sim, ServiceGetVersion())
        assert "SIM" in r[0].serial
        assert r[0].spec == "2.0"
    asyncio.run(run())


def test_device_getids_bitmask_roundtrip(gw, sim):
    async def run():
        # Nur Commeo-Geräte - device 10 ist Iveo, siehe test_iveo_getids_...
        r = await _roundtrip(gw, sim, DeviceGetIds())
        assert set(r[0].ids) == {1, 2, 3, 5}
    asyncio.run(run())


def test_get_info_and_values(gw, sim):
    async def run():
        r = await _roundtrip(gw, sim, DeviceGetInfo(1))
        assert r[0].name == "Rollladen 1"

        r = await _roundtrip(gw, sim, DeviceGetValues(1))
        assert r[0].value == 0
    asyncio.run(run())


def test_move_down_updates_value_and_fires_callback(gw, sim):
    """Der Weg, den bridge.py tatsächlich nutzt: Kommando -> Event ->
    register_callback() mit dem aktualisierten Geräteobjekt.

    Feuert mindestens einmal (über selve.GW.event.device); ein
    nachfolgendes getValues löst über python-selve-new's eigene
    updateCommeoDeviceValuesFromResponse() einen weiteren, redundanten
    Callback aus - das ist Verhalten der Bibliothek, kein Simulator-Bug."""
    received = []
    gw.register_callback(received.append)

    async def run():
        await _roundtrip(gw, sim, CommandDriveDown(1, DeviceCommandType.MANUAL))
    asyncio.run(run())

    assert len(received) >= 1
    assert received[-1].id == 1
    assert received[-1].value == 100


def test_move_to_exact_percentage(gw, sim):
    async def run():
        raw = Util.percentageToValue(42)
        await _roundtrip(gw, sim, CommandDrivePos(1, DeviceCommandType.MANUAL, param=raw))
        r = await _roundtrip(gw, sim, DeviceGetValues(1))
        # Verlustbehafteter Rundtrip ist erwartet (siehe SelveSimulator/
        # selve_sim/state.py-Docstring) - exakt derselbe Wert, den ein
        # echter Client für 42% berechnen würde.
        assert r[0].value == Util.valueToPercentage(raw)
    asyncio.run(run())


def test_stop_after_move(gw, sim):
    async def run():
        await _roundtrip(gw, sim, CommandDriveDown(1, DeviceCommandType.MANUAL))
        r = await _roundtrip(gw, sim, CommandStop(1, DeviceCommandType.MANUAL))
        assert r[0] is not False
    asyncio.run(run())


def test_group_read(gw, sim):
    async def run():
        r = await _roundtrip(gw, sim, GroupRead(1))
        assert r[0].groupName == "Alle Rollläden"
        assert set(Util.b64_mask_to_list(r[0].mask)) == {1, 2, 3, 5}
    asyncio.run(run())


def test_iveo_getids_and_manual_command(gw, sim):
    async def run():
        r = await _roundtrip(gw, sim, IveoGetIds())
        assert 10 in r[0].ids

        r = await _roundtrip(gw, sim, IveoManual(10, DriveCommandIveo.DOWN))
        assert r[0] is not False

        r = await _roundtrip(gw, sim, DeviceGetValues(10))
        assert r[0].value == 100
    asyncio.run(run())

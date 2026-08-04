"""
Einstiegspunkt für die selve-mqtt-Bridge.

Usage:
    python main.py [--config config/config.yaml]

Beendet sich sauber bei Strg+C (SIGINT) bzw. SIGTERM (z.B. `systemctl stop`).
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import signal

from selve_mqtt.bridge import SelveMqttBridge
from selve_mqtt.config import BridgeConfig

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
)
logger = logging.getLogger("selve-mqtt.main")


async def main_async(config_path: str) -> None:
    config = BridgeConfig.load(config_path)
    bridge = SelveMqttBridge(config)

    task = asyncio.ensure_future(bridge.start())

    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, task.cancel)
        except NotImplementedError:
            # add_signal_handler ist unter Windows nicht verfügbar;
            # Strg+C wird dort stattdessen als KeyboardInterrupt behandelt.
            pass

    try:
        await task
    except asyncio.CancelledError:
        logger.info("Bridge beendet.")


def main() -> None:
    parser = argparse.ArgumentParser(description="selve-mqtt Bridge")
    parser.add_argument(
        "--config",
        default="config/config.yaml",
        help="Pfad zur config.yaml (Default: config/config.yaml)",
    )
    args = parser.parse_args()

    try:
        asyncio.run(main_async(args.config))
    except KeyboardInterrupt:
        logger.info("Bridge beendet (KeyboardInterrupt).")


if __name__ == "__main__":
    main()

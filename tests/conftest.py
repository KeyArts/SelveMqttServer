"""
Macht das benachbarte SelveSimulator-Repo importierbar (selve_sim), ohne es
als formale Paketabhängigkeit einzutragen. Setzt voraus, dass SelveMqttBridge
und SelveSimulator nebeneinander ausgecheckt sind (siehe Root-README).
"""

import sys
from pathlib import Path

_SIMULATOR_SRC = Path(__file__).resolve().parents[2] / "SelveSimulator"
if _SIMULATOR_SRC.is_dir():
    sys.path.insert(0, str(_SIMULATOR_SRC))

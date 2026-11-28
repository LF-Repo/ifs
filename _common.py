"""ifs — jailbroken iPhone filesystem as a Windows drive, standalone.

Commands:
  start    start forwarder + map drives
  stop     unmap drives + stop forwarder
  status   show processes / ports / mappings / capacity
  mount    map drives only (forwarder must be running)
  unmount  unmap drives only
  setup    generate keys and install the public key on the device
  doctor   end-to-end dependency and health check
"""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

CONFIG_PATH = HERE / "config.json"

DEFAULT_CONFIG = {
    "devices": [
        {"serial": "", "local_port": 2222, "device_port": 22, "user": "mobile"}
    ],
    "mount": {"drives": ["P"], "sshfs_variant": "kr"},
    "key": "keys\\id_ed25519",
    "sudo_password": "",
    "explorer_on_start": True,
}

DRIVE_FALLBACKS = ["P", "Q", "R", "S", "T", "U", "V", "W", "X", "Y", "Z"]


def load_config() -> dict:
    raw = {}
    if CONFIG_PATH.is_file():
        try:
            raw = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            print("[!] config.json invalid, using defaults")
    cfg = json.loads(json.dumps(DEFAULT_CONFIG))
    cfg.update({k: v for k, v in raw.items() if k != "mount"})
    if isinstance(raw.get("mount"), dict):
        cfg["mount"].update(raw["mount"])
    return cfg


def key_path(cfg: dict) -> Path:
    raw = os.path.expandvars(cfg.get("key") or DEFAULT_CONFIG["key"])
    path = Path(raw)
    return path if path.is_absolute() else HERE / path


def pythonw() -> str | None:
    exe = Path(sys.executable)
    candidate = exe.with_name("pythonw.exe")
    return str(candidate) if candidate.is_file() else None


def run(cmd: list[str], **kw) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True, **kw)


def process_running(name: str) -> bool:
    out = run(["tasklist", "/FI", f"IMAGENAME eq {name}"]).stdout
    return name.lower() in out.lower()


def port_open(port: int, timeout: float = 3.0) -> bool:
    try:
        s = socket.create_connection(("127.0.0.1", port), timeout=timeout)
        s.close()
        return True
    except OSError:
        return False


def drive_ready(letter: str) -> bool:
    return os.path.exists(f"{letter.upper()}:\\")

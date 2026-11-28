"""ifs device access: paramiko over usbmux, self-owned key from ifs/keys."""

from __future__ import annotations

import os
import time
from pathlib import Path

import paramiko

import usbmux

HERE = Path(__file__).resolve().parent


def _load_config() -> dict:
    import json

    try:
        cfg = json.loads((HERE / "config.json").read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        cfg = {}
    devices = cfg.get("devices") or [{}]
    return {
        "user": devices[0].get("user") or "mobile",
        "device_port": int(devices[0].get("device_port") or 22),
        "serial": str(devices[0].get("serial") or ""),
        "key": cfg.get("key") or "keys\\id_ed25519",
        "sudo_password": cfg.get("sudo_password") or "",
    }


def shell_quote(text: str) -> str:
    return "'" + text.replace("'", "'\\''") + "'"


class DeviceError(RuntimeError):
    pass


class Device:
    def __init__(self, serial: str = ""):
        cfg = _load_config()
        if serial:
            cfg["serial"] = serial
        self.cfg = cfg
        self.info: dict | None = None
        self.sock = None
        self.transport: paramiko.Transport | None = None

    def _pick(self) -> dict:
        devices = usbmux.list_devices()
        if self.cfg["serial"]:
            for dev in devices:
                if dev["serial"] == self.cfg["serial"]:
                    return dev
            raise DeviceError(f"device {self.cfg['serial']} not found")
        if not devices:
            raise DeviceError("usbmuxd sees no device")
        return devices[0]

    def open(self) -> "Device":
        self.info = self._pick()
        self.sock = usbmux.connect(self.info["device_id"],
                                   self.cfg["device_port"])
        transport = paramiko.Transport(self.sock)
        transport.banner_timeout = 15
        transport.handshake_timeout = 20
        transport.start_client(timeout=20)

        key_file = Path(os.path.expandvars(self.cfg["key"]))
        if not key_file.is_absolute():
            key_file = HERE / key_file
        if key_file.is_file():
            try:
                transport.auth_publickey(self.cfg["user"],
                                         paramiko.Ed25519Key(filename=str(key_file)))
                self.transport = transport
                return self
            except paramiko.AuthenticationException:
                pass
        transport.close()
        raise DeviceError(f"key auth failed with {key_file}; run `ifs.py setup`")

    def __enter__(self) -> "Device":
        return self.open()

    def __exit__(self, *exc) -> None:
        self.close()

    def close(self) -> None:
        try:
            if self.transport:
                self.transport.close()
            if self.sock:
                self.sock.close()
        except Exception:  # noqa: BLE001
            pass

    def run(self, command: str, timeout: float = 30.0) -> tuple[int, str, str]:
        assert self.transport is not None
        chan = self.transport.open_session(timeout=15)
        chan.settimeout(timeout)
        chan.exec_command(command)
        chan.shutdown_write()
        out, err = b"", b""
        last = time.monotonic()
        while True:
            moved = False
            if chan.recv_ready():
                out += chan.recv(65536)
                moved = True
            if chan.recv_stderr_ready():
                err += chan.recv_stderr(65536)
                moved = True
            if chan.exit_status_ready() and not chan.recv_ready() \
                    and not chan.recv_stderr_ready():
                break
            if not moved:
                if time.monotonic() - last > timeout:
                    chan.close()
                    raise TimeoutError(f"timeout: {command}")
                time.sleep(0.02)
            else:
                last = time.monotonic()
        code = chan.recv_exit_status() if chan.exit_status_ready() else -1
        chan.close()
        return code, out.decode("utf-8", "replace"), err.decode("utf-8", "replace")

    def run_root(self, command: str, timeout: float = 30.0) -> tuple[int, str, str]:
        password = self.cfg["sudo_password"]
        if not password:
            raise DeviceError("sudo_password not configured")
        quoted = password.replace("'", "'\\''")
        wrapped = f"echo '{quoted}' | sudo -S -p '' sh -c {shell_quote(command)}"
        return self.run(wrapped, timeout=timeout)

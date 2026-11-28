"""ifs forwarder: local TCP -> device TCP over usbmux.

Reads config.json (same directory). One listener per configured device.
Re-enumerates the device per connection so DeviceID churn (unplug/replug)
never breaks it.
"""

from __future__ import annotations

import os
import socket
import sys
import threading

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import usbmux  # noqa: E402


def load_devices() -> list[dict]:
    import json
    from pathlib import Path

    cfg_path = Path(__file__).resolve().parent / "config.json"
    try:
        cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        cfg = {}
    devices = cfg.get("devices") or [
        {"local_port": 2222, "device_port": 22, "serial": ""}]
    out = []
    for item in devices:
        out.append({
            "serial": str(item.get("serial") or ""),
            "local_port": int(item.get("local_port") or 2222),
            "device_port": int(item.get("device_port") or 22),
        })
    return out


def pick_device(serial: str) -> dict | None:
    devices = usbmux.list_devices()
    if serial:
        for dev in devices:
            if dev["serial"] == serial:
                return dev
        return None
    return devices[0] if devices else None


def pump(src: socket.socket, dst: socket.socket) -> None:
    try:
        while True:
            data = src.recv(65536)
            if not data:
                break
            dst.sendall(data)
    except OSError:
        pass
    finally:
        try:
            dst.shutdown(socket.SHUT_WR)
        except OSError:
            pass
        try:
            dst.close()
        except OSError:
            pass


def serve(cfg: dict) -> None:
    local, dport, serial = cfg["local_port"], cfg["device_port"], cfg["serial"]
    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        server.bind(("127.0.0.1", local))
    except OSError as exc:
        print(f"[forwarder] port {local} unavailable: {exc}")
        return
    server.listen(16)
    print(f"[forwarder] 127.0.0.1:{local} -> device:{dport}"
          f" (serial={serial or 'any'})")

    def handle(client: socket.socket) -> None:
        try:
            dev = pick_device(serial)
            if dev is None:
                raise RuntimeError("no matching device on usbmuxd")
            device = usbmux.connect(dev["device_id"], dport, timeout=8)
        except Exception as exc:  # noqa: BLE001
            print(f"[forwarder] connect failed: {exc}")
            client.close()
            return
        t = threading.Thread(target=pump, args=(client, device), daemon=True)
        t.start()
        try:
            pump(device, client)
        finally:
            t.join(timeout=2)

    while True:
        client, _addr = server.accept()
        threading.Thread(target=handle, args=(client,), daemon=True).start()


def main() -> None:
    configs = load_devices()
    threads = []
    for cfg in configs[1:]:
        t = threading.Thread(target=serve, args=(cfg,), daemon=True)
        t.start()
        threads.append(t)
    serve(configs[0])


if __name__ == "__main__":
    main()
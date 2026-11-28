from __future__ import annotations

import plistlib
import socket
import struct

MUX_HOST = "127.0.0.1"
MUX_PORT = 27015
LOCKDOWN_PORT = 62078


class MuxError(RuntimeError):
    pass


def _read_packet(sock: socket.socket) -> tuple[int, int, bytes]:
    head = b""
    while len(head) < 16:
        chunk = sock.recv(16 - len(head))
        if not chunk:
            raise ConnectionError("usbmuxd closed the connection")
        head += chunk
    total, version, message, _tag = struct.unpack("<IIII", head)
    body = b""
    while len(body) < total - 16:
        chunk = sock.recv(total - 16 - len(body))
        if not chunk:
            raise ConnectionError("usbmuxd closed the connection")
        body += chunk
    return version, message, body


def _plist_ask(payload: dict, timeout: float = 8.0) -> dict:
    sock = socket.create_connection((MUX_HOST, MUX_PORT), timeout=timeout)
    sock.settimeout(timeout)
    try:
        full = {
            "ClientVersionString": "ifs-probe",
            "ProgName": "ifs",
            "kLibUSBMuxVersion": 3,
            **payload,
        }
        data = plistlib.dumps(full, fmt=plistlib.FMT_BINARY)
        sock.sendall(struct.pack("<IIII", 16 + len(data), 1, 8, 1) + data)
        _version, _message, body = _read_packet(sock)
        return plistlib.loads(body) if body else {}
    finally:
        sock.close()


def list_devices(timeout: float = 8.0) -> list[dict]:
    reply = _plist_ask({"MessageType": "ListDevices"}, timeout)
    if reply.get("Number", 0) != 0:
        raise MuxError(f"ListDevices failed: {reply.get('Number')}")
    out: list[dict] = []
    for entry in reply.get("DeviceList") or []:
        props = entry.get("Properties") or {}
        out.append({
            "device_id": int(entry.get("DeviceID") or 0),
            "serial": str(props.get("SerialNumber") or ""),
            "connection": str(props.get("ConnectionType") or entry.get("ConnectionType") or "USB"),
        })
    return out


def connect(device_id: int, port: int, timeout: float = 10.0) -> socket.socket:
    sock = socket.create_connection((MUX_HOST, MUX_PORT), timeout=timeout)
    sock.settimeout(timeout)
    try:
        payload = {
            "MessageType": "Connect",
            "DeviceID": device_id,
            "PortNumber": socket.htons(port),
            "ClientVersionString": "ifs-probe",
            "ProgName": "ifs",
            "kLibUSBMuxVersion": 3,
        }
        data = plistlib.dumps(payload, fmt=plistlib.FMT_BINARY)
        sock.sendall(struct.pack("<IIII", 16 + len(data), 1, 8, 1) + data)
        _version, _message, body = _read_packet(sock)
        reply = plistlib.loads(body) if body else {}
        code = reply.get("Number", 0)
        if code != 0:
            raise MuxError(f"Connect port {port} failed: {code}")
        sock.settimeout(None)
        return sock
    except Exception:
        sock.close()
        raise


def default_device() -> dict:
    devices = list_devices()
    if not devices:
        raise MuxError("usbmuxd sees no device")
    return devices[0]

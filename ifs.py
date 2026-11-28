"""ifs.py — unified entry point. Run: py -3 ifs.py <start|stop|status|mount|unmount|setup|doctor>"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from _common import (CONFIG_PATH, DEFAULT_CONFIG, DRIVE_FALLBACKS,  # noqa: E402
                     drive_ready, key_path, load_config,
                     port_open, process_running, pythonw, run)

FORWARDER = "pythonw.exe"
SSHFS = "sshfs.exe"


# ---------------------------------------------------------------- start/stop

def ensure_forwarder(cfg: dict) -> bool:
    wanted = {int(d["local_port"]) for d in cfg["devices"]}
    if all(port_open(p, timeout=1.0) for p in wanted) and process_running(FORWARDER):
        return True
    if process_running(FORWARDER):
        run(["taskkill", "/F", "/IM", FORWARDER])
        time.sleep(1)
    pyw = pythonw()
    if not pyw:
        print("[!] pythonw.exe not found next to the current python")
        return False
    subprocess.Popen(
        [pyw, str(Path(__file__).resolve().parent / "forwarder.py")],
        cwd=str(Path(__file__).resolve().parent),
        creationflags=subprocess.CREATE_NO_WINDOW)
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        if all(port_open(p, timeout=1.0) for p in wanted):
            return True
        time.sleep(0.5)
    print("[!] forwarder ports did not come up:", ", ".join(map(str, wanted)))
    return False


def sshfs_target(device_cfg: dict, variant: str) -> str:
    return f"\\\\sshfs.{variant}\\{device_cfg['user']}@127.0.0.1!{device_cfg['local_port']}"


def mount_drives(cfg: dict) -> bool:
    drives = cfg["mount"]["drives"]
    variant = cfg["mount"].get("sshfs_variant") or "kr"
    ok = True
    for device_cfg, drive in zip(cfg["devices"], drives):
        if drive_ready(drive):
            print(f"[=] {drive.upper()}: already mounted")
            continue
        result = run(["net", "use", f"{drive.upper()}:",
                      sshfs_target(device_cfg, variant), "/persistent:yes"])
        if drive_ready(drive):
            print(f"[+] {drive.upper()}: mounted ({result.stdout.strip() or 'ok'})")
        else:
            print(f"[-] {drive.upper()}: mount failed {result.stderr.strip()}")
            ok = False
    if ok and cfg.get("explorer_on_start"):
        for drive in drives:
            if drive_ready(drive):
                subprocess.Popen(["explorer.exe", f"{drive.upper()}:\\"])
    return ok


def cmd_start(cfg: dict) -> int:
    if not ensure_forwarder(cfg):
        return 1
    time.sleep(1)
    return 0 if mount_drives(cfg) else 1


def cmd_stop(cfg: dict) -> int:
    for drive in cfg["mount"]["drives"]:
        run(["net", "use", f"{drive.upper()}:", "/delete", "/yes"])
    run(["taskkill", "/F", "/IM", SSHFS])
    run(["taskkill", "/F", "/IM", FORWARDER])
    print("[+] stopped")
    return 0


def cmd_unmount(cfg: dict) -> int:
    for drive in cfg["mount"]["drives"]:
        run(["net", "use", f"{drive.upper()}:", "/delete", "/yes"])
        print(f"[-] {drive.upper()}: unmounted")
    return 0


def cmd_mount(cfg: dict) -> int:
    return 0 if mount_drives(cfg) else 1


# ---------------------------------------------------------------- status

def cmd_status(cfg: dict) -> int:
    print(f"forwarder: {'running' if process_running(FORWARDER) else 'stopped'}")
    print(f"sshfs:     {'running' if process_running(SSHFS) else 'stopped'}")
    for device_cfg in cfg["devices"]:
        port = int(device_cfg["local_port"])
        print(f"port {port}: {'open' if port_open(port) else 'closed'}")
    for drive in cfg["mount"]["drives"]:
        letter = drive.upper()
        if not drive_ready(letter):
            print(f"{letter}:: not mounted")
            continue
        free = run(["powershell", "-NoProfile", "-Command",
                    f"(Get-PSDrive {letter}).Free"])
        try:
            gib = int(free.stdout.strip()) / 1024 ** 3
            print(f"{letter}:: mounted, {gib:.1f} GiB free")
        except ValueError:
            print(f"{letter}:: mounted")
    return 0


# ---------------------------------------------------------------- doctor

def cmd_doctor(cfg: dict) -> int:
    checks: list[tuple[str, bool, str]] = []

    winfsp = Path(r"C:\Program Files (x86)\WinFsp\bin\winfsp-x64.dll")
    checks.append(("WinFsp", winfsp.is_file(), str(winfsp)))

    sshfs_exe = Path(r"C:\Program Files\SSHFS-Win\bin\sshfs.exe")
    checks.append(("SSHFS-Win", sshfs_exe.is_file(), str(sshfs_exe)))

    try:
        import usbmux  # noqa: E402
        devices = usbmux.list_devices()
        checks.append(("usbmuxd device", bool(devices),
                       devices[0]["serial"] if devices else "none"))
    except Exception as exc:  # noqa: BLE001
        checks.append(("usbmuxd device", False, str(exc)))
        devices = []

    key = key_path(cfg)
    checks.append(("key pair", key.is_file() and
                   key.with_suffix(".pub").is_file(), str(key)))

    forwarder_ok = ensure_forwarder(cfg)
    checks.append(("forwarder", forwarder_ok,
                   ", ".join(str(d["local_port"]) for d in cfg["devices"])))

    if devices:
        try:
            from device import Device  # noqa: E402
            with Device() as dev:
                code, out, _ = dev.run("id -un", timeout=15)
                checks.append(("ssh key auth", code == 0,
                               out.strip() or "failed"))
                code, out, _ = dev.run("df -h / | tail -1", timeout=15)
                print("device df:", out.strip())
        except Exception as exc:  # noqa: BLE001
            checks.append(("ssh key auth", False, str(exc)))
    else:
        checks.append(("ssh key auth", False, "no device"))

    for drive in cfg["mount"]["drives"]:
        letter = drive.upper()
        checks.append((f"drive {letter}:", drive_ready(letter),
                       "mounted" if drive_ready(letter) else "not mounted"))

    print()
    ok = True
    for name, good, detail in checks:
        mark = "[+]" if good else "[-]"
        print(f"{mark} {name:16} {detail}")
        ok = ok and good
    print()
    print("all green" if ok else "some checks failed")
    return 0 if ok else 1


# ---------------------------------------------------------------- setup

def cmd_setup(cfg: dict, password: str = "") -> int:
    key = key_path(cfg)
    pub_file = key.with_suffix(".pub")

    if not (key.is_file() and pub_file.is_file()):
        print("[*] generating key pair")
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric import ed25519
        import paramiko  # noqa: F401

        key.parent.mkdir(parents=True, exist_ok=True)
        key_obj = ed25519.Ed25519PrivateKey.generate()
        key.write_bytes(key_obj.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.OpenSSH,
            serialization.NoEncryption()))
        pub_file.write_bytes(key_obj.public_key().public_bytes(
            serialization.Encoding.OpenSSH,
            serialization.PublicFormat.OpenSSH) + b" ifs\n")
        print(f"[+] key pair written: {key}")
    else:
        print(f"[=] key pair exists: {key}")

    import usbmux  # noqa: E402
    import paramiko
    devices = usbmux.list_devices()
    if not devices:
        print("[-] no device on usbmuxd")
        return 1
    device_cfg = cfg["devices"][0]
    sock = usbmux.connect(devices[0]["device_id"],
                          int(device_cfg["device_port"]))
    transport = paramiko.Transport(sock)
    transport.banner_timeout = 15
    transport.start_client(timeout=20)

    bootstrap = Path(os.path.expandvars(r"%USERPROFILE%\.ssh\id_rsa"))
    authed = ""
    if bootstrap.is_file():
        try:
            transport.auth_publickey(device_cfg["user"],
                                     paramiko.Ed25519Key(filename=str(bootstrap)))
            authed = f"bootstrap key ({bootstrap.name})"
        except paramiko.AuthenticationException:
            pass
    if not authed and password:
        try:
            transport.auth_password(device_cfg["user"], password)
            authed = "password"
        except paramiko.AuthenticationException:
            print("[-] password rejected")
    if not authed:
        print("[-] could not log in. Either keep a working key at "
              f"{bootstrap}, or run:")
        print(f"    py -3 ifs.py setup --password <device ssh password>")
        transport.close()
        return 1
    print(f"[*] logged in via {authed}; installing public key")

    pub = pub_file.read_text().strip()
    chan = transport.open_session(timeout=15)
    chan.exec_command(
        "mkdir -p ~/.ssh && chmod 700 ~/.ssh && "
        "touch ~/.ssh/authorized_keys && "
        f"grep -qF '{pub}' ~/.ssh/authorized_keys || "
        f"echo '{pub}' >> ~/.ssh/authorized_keys; "
        "chmod 600 ~/.ssh/authorized_keys; wc -l ~/.ssh/authorized_keys")
    out = b""
    while True:
        chunk = chan.recv(4096)
        if not chunk:
            break
        out += chunk
    transport.close()
    print("[+] public key installed:", out.decode(errors="replace").strip())

    ssh_dir = Path(os.path.expandvars(r"%USERPROFILE%\.ssh"))
    ssh_dir.mkdir(parents=True, exist_ok=True)
    target = ssh_dir / "id_rsa"
    target.write_bytes(key.read_bytes())
    print(f"[+] private key deployed for SSHFS: {target}")
    print("[*] done — run: py -3 ifs.py doctor")
    return 0


# ---------------------------------------------------------------- main

def main() -> int:
    cmd = sys.argv[1] if len(sys.argv) > 1 else "status"
    cfg = load_config()
    if cmd == "setup":
        password = ""
        argv = sys.argv[2:]
        if "--password" in argv:
            i = argv.index("--password")
            if i + 1 < len(argv):
                password = argv[i + 1]
        return cmd_setup(cfg, password)
    handlers = {
        "start": cmd_start, "stop": cmd_stop, "status": cmd_status,
        "mount": cmd_mount, "unmount": cmd_unmount, "doctor": cmd_doctor,
    }
    handler = handlers.get(cmd)
    if handler is None:
        print(__doc__)
        return 2
    return handler(cfg)


if __name__ == "__main__":
    sys.exit(main())
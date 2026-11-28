# ifs

Mounts a jailbroken iPhone's complete filesystem as a Windows drive letter (default `P:`) with read/write access and real capacity reporting. This bypasses the MTP sandbox ("This PC\Apple iPhone\Internal Storage" only exposes media — ifs exposes the entire `/`).

Chain: `usbmux local forward → SSH (SFTP) → SSHFS-Win (WinFsp) → net use drive`

## Requirements

- Jailbroken device (rootless, e.g. Dopamine) with OpenSSH installed, connected via USB and unlocked
- Python 3 with `paramiko` and `cryptography` (`pip install paramiko cryptography`)
- [WinFsp](https://winfsp.com/) and [SSHFS-Win](https://github.com/billziss-gh/sshfs-win) (installer backups live in `tools/`; silent install: `msiexec /i xxx.msi /qn`)

## Quick start

```cmd
start.cmd         REM mount (run setup below once before first use)
stop.cmd          REM unmount and stop background processes
```

First-time setup — generates a key pair and installs the public key on the device:

```
py -3 ifs.py setup
```

`setup` authenticates using an existing key at `%USERPROFILE%\.ssh\id_rsa` if one works; otherwise pass the device's SSH password (default `alpine` on many jailbreaks):

```
py -3 ifs.py setup --password alpine
```

## Commands

| Command | Purpose |
|---|---|
| `py -3 ifs.py start` | start forwarder + map drives |
| `py -3 ifs.py stop` | unmap drives + stop forwarder |
| `py -3 ifs.py status` | processes / ports / drives / capacity |
| `py -3 ifs.py doctor` | dependency and connectivity check, item by item |
| `py -3 ifs.py setup` | generate keys and install the public key on the device |
| `py -3 ifs.py mount` / `unmount` | map / unmap only |

## Configuration (config.json)

```json
{
  "devices": [
    { "serial": "", "local_port": 2222, "device_port": 22, "user": "mobile" }
  ],
  "mount": { "drives": ["P"], "sshfs_variant": "kr" },
  "key": "keys\\id_ed25519",
  "sudo_password": "",
  "explorer_on_start": true
}
```

- `devices.serial` empty = first device usbmuxd reports; with several devices attached, fill in each UDID — every entry in `devices` gets the matching drive from `mount.drives`
- `local_port` is the local forwarded port; `device_port` is sshd on the device
- `sshfs_variant`: `kr` mounts from `/` (root) with key auth, `k` mounts from the user's home
- Permissions follow the SSH login user: `mobile` cannot read `/var/root` or `/var/db`
- Any device works as long as it runs sshd: plug it in, run `py -3 ifs.py setup --password <ssh password>`, then `start.cmd`

## Files

| File | Purpose |
|---|---|
| `ifs.py` | unified entry point |
| `config.json` | all configuration |
| `forwarder.py` | usbmux → device TCP forwarder (background daemon) |
| `device.py` / `usbmux.py` / `_common.py` | SSH access / usbmuxd protocol / shared helpers |
| `keys/` | ifs' own SSH key pair |
| `tools/` | WinFsp and SSHFS-Win installer backups |

## Troubleshooting

- **Drive not mounted**: confirm the device is unlocked and this PC is trusted → `py -3 ifs.py doctor` shows which check failed
- **`ssh key auth` failed**: re-run `py -3 ifs.py setup --password <ssh password>`
- **Device missing after replug**: check the Apple Mobile Device Service, then re-run `start.cmd` (the forwarder re-enumerates devices per connection, so no restart of anything else is needed)
- **Large files**: no size caps like MTP's; throughput is limited by USB + SFTP, which is normal

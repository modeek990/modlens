<p align="center"><img src="modlens/assets/logo.png" alt="Energy Tracks" height="90"></p>

# ModLens

**Free, open-source Modbus and BACnet master / poll tool for Windows, macOS and Linux.**

ModLens lets you test and troubleshoot field devices — PLCs, energy meters, VFDs, HVAC controllers — from your laptop:

| Protocol | Transports |
|---|---|
| **Modbus** | RTU and ASCII over RS-485 / RS-232, Modbus TCP, Modbus UDP, RTU over TCP (serial gateways) |
| **BACnet** | BACnet/IP (UDP 47808), BACnet MS/TP over RS-485, devices behind BACnet routers |

Developed by **Eng. Mohammad Aldeek** · **Energy Tracks**

MIT licensed. No accounts, no license keys, no telemetry.


## Screenshots

**Modbus poll windows** (per-cell formats, tag names, live traffic)

![Modbus](docs/screenshots/modbus.png)

**BACnet device browser** (energy meter over BACnet/IP or MS/TP)

![BACnet](docs/screenshots/bacnet.png)

**Connection setup**

![Connection](docs/screenshots/connection.png)

## Features

**Modbus**
- Multiple poll windows at once, each with its own slave ID, function, address range and scan rate
- Read coils (FC01), discrete inputs (FC02), holding registers (FC03), input registers (FC04)
- Write by double-clicking a value: single coil (FC05), single register (FC06), multiple registers (FC16)
- Display formats: signed, unsigned, hex, binary, 32-bit long / float and 64-bit double in all byte/word orders (AB CD, CD AB, BA DC, DC BA …)
- 0-based or PLC-style (40001) addressing
- Tag names per register, saved with the project
- Tx / error counters per window, exception codes shown in plain words

**BACnet**
- Device discovery with Who-Is / I-Am (local network and through routers)
- Manual device entry when broadcasts are blocked
- Reads the device's object list, then name, present value, units, status flags and description of every object
- Auto-refreshes present values
- Write present value with priority 1–16, or relinquish (`null`)
- MS/TP: built-in token-passing master node, no extra router needed

**General**
- Traffic monitor with timestamps for every request, response and error
- Save a single poll window (`.mlpoll`) or a whole workspace with the connection (`.mlp`), both readable JSON
- Recent files list
- Export values to CSV, or as a snapshot the bundled simulator can serve (`tools/modbus_sim.py --load snapshot.json`)
- Print, print preview and page setup (report with company name, date and connection)
- Dark UI built with Qt

## Install

### Option 1 — download a build
Grab the latest `ModLens.exe` (Windows), `ModLens-macos.zip` or `ModLens` (Linux) from the **Releases** page.

### Option 2 — run from source
```bash
git clone https://github.com/<your-user>/modlens.git
cd modlens
pip install -r requirements.txt
python -m modlens
```
Linux: add yourself to the `dialout` group to access serial ports (`sudo usermod -aG dialout $USER`, then log out and in).

## Quick start

**Modbus TCP**
1. *Connection → Connect…* (F3), mode `TCP`, enter the IP address and port 502.
2. *Poll → Read definition…* (F8): slave ID, function, start address, quantity, scan rate.
3. Pick a display format in the window's *Format* box. Double-click a value to write it.

**Modbus RTU (RS-485)**
1. *Connection → Connect…*, mode `RTU`, choose the COM port, baud, parity and stop bits of your device.
2. Same as above. If you get timeouts: check A/B wiring, termination, baud/parity, and the slave ID.

**BACnet/IP**
1. *BACnet → New BACnet connection…* (Ctrl+B), choose `BACnet/IP` and your network interface.
2. ModLens sends Who-Is automatically. Pick a device on the left to read its objects.
3. Nothing found? Enter your subnet broadcast (e.g. `192.168.1.255`) or use *Add device…*.

**BACnet MS/TP (RS-485)**
1. *BACnet → New BACnet connection…*, choose `BACnet MS/TP`, the COM port and the trunk's baud rate (often 38400 or 76800).
2. Give ModLens a **free MAC address** (0–127) that no controller on the trunk uses.
3. ModLens joins the token ring and discovers devices.

> **USB-RS485 adapters and MS/TP:** MS/TP has tight timing. On FTDI-based adapters set the
> latency timer to **1 ms** (Windows: Device Manager → port → Port Settings → Advanced).
> MS/TP support is new; please report adapters and controllers that work or don't.

## Testing without hardware

```bash
python tools/modbus_sim.py --port 5020          # Modbus TCP slave on 127.0.0.1:5020
python tools/bacnet_sim.py ip --port 47809      # simulated BACnet/IP device 1001
python tools/bacnet_sim.py mstp --serial COM5   # simulated MS/TP device (needs a second RS-485 port)
```

Run the test suite:
```bash
pip install pytest
pytest -q tests
```

## Build a standalone app

```bash
pip install pyinstaller
python tools/build.py
```
Build on each OS you want to ship (PyInstaller does not cross-compile). The included GitHub Actions
workflow builds Windows, macOS and Linux automatically and attaches them to a release when you push a
tag like `v0.1.0`.

## Project layout

```
modlens/
  core.py        Modbus connection (pymodbus)
  formats.py     register <-> value conversion
  ui.py          main window, Modbus poll windows
  bacnet/
    codec.py     BACnet NPDU/APDU encoding (Who-Is, ReadProperty, WriteProperty)
    mstp.py      MS/TP framing + token-passing master
    client.py    BACnet/IP and MS/TP transports, request matching
  bacnet_ui.py   BACnet device/object browser
tools/           simulators, build script
tests/           automated tests
```

## Roadmap
- Modbus: FC23 read/write, FC22 mask write, charts, logging to file
- BACnet: ReadPropertyMultiple, COV subscriptions, trend log reading, segmentation
- Modbus slave/server simulator mode

## Credits
Developed by **Eng. Mohammad Aldeek** for **Energy Tracks**.
The Energy Tracks name and logo belong to Energy Tracks.

## License
© 2026 Energy Tracks. Code released under the MIT License — see [LICENSE](LICENSE). ModLens is an independent project and is not affiliated with any
other Modbus or BACnet software vendor. Modbus is a trademark of Schneider Electric;
BACnet is a trademark of ASHRAE.

## Installers

| OS | File | How to build |
|---|---|---|
| Windows | `installers/ModLens-<version>-Setup.exe` | `python packaging/build_installer.py` (needs Inno Setup 6: `winget install JRSoftware.InnoSetup`) |
| Linux (Debian/Ubuntu) | `installers/modlens_<version>_amd64.deb` | on Linux: `python3 packaging/build_installer.py` |
| macOS | `installers/ModLens-<version>-macOS-<arch>.dmg` | on a Mac: `python3 packaging/build_installer.py` |

Each installer must be built on its own OS. Pushing a tag such as `v0.1.0` to GitHub
builds all of them automatically (`.github/workflows/build.yml`) and attaches them to the release.

Install on Linux: `sudo apt install ./modlens_0.1.0_amd64.deb`, then `sudo usermod -aG dialout $USER`
for serial/RS-485 access. On macOS the app is not notarized: the first time, right-click → Open.

# ESP32 Wi-Fi Device Monitoring System

An academic IoT/networking project built around ESP32 Wi-Fi management-frame monitoring, MQTT transport, a Python processing service, MySQL persistence and a PyQt desktop interface.

> **Project provenance:** This repository incorporates upstream ETS-PoliTO ESP32 Sniffer code and related components. Preserve the original notices and licenses in `UPSTREAM_NOTICES.md` and the component folders. Clearly distinguish upstream code from your own modifications.

## Architecture

```text
ESP32 firmware (C / legacy ESP-IDF)
  -> authorised Wi-Fi management-frame observation
  -> MQTT transport  (topic ETS/<room>/<esp_id>)
  -> Python ingestion and analysis  (server/main.py)
  -> MySQL persistence  (database `ets`, table `devices`)
  -> PyQt desktop visualisation  (gui/start.py)
```

## Repository contents

| Path | What it is |
|---|---|
| `firmware/` | ESP32 firmware documentation and configuration guidance. |
| `server/main.py` | MQTT listener, time-window analysis and MySQL storage service. |
| `server/configurations.example.yaml` | Broker, room layout and database template. |
| `gui/start.py` | PyQt5 dashboard: room view, device-count timeline, MAC frequency, device types. |
| `gui/configurations.example.yaml` | Room geometry for the dashboard. |
| `tools/packet_report.py` | Privacy-conscious CSV reporting utility (project extension). |
| `tools/tests/` | Automated tests for the reporting utility. |

## Quick start: packet report utility

This utility analyses an existing CSV export; it does not perform packet capture.

```bash
python tools/packet_report.py path/to/authorised_capture.csv --output report.json
python -m unittest discover -s tools/tests -v
```

By default, device MAC addresses are pseudonymised and SSID values are suppressed from generated reports.

## Full application setup

Create a virtual environment from the repository root:

```bash
python -m venv .venv
# Windows PowerShell: .venv\Scripts\Activate.ps1
# macOS/Linux: source .venv/bin/activate
pip install -r server/requirements.txt
pip install -r gui/requirements.txt
```

### 1. Configure

```bash
cp server/configurations.example.yaml server/configurations.yaml
cp gui/configurations.example.yaml gui/configurations.yaml
```

Edit `server/configurations.yaml` for your broker, room layout and MySQL account. Set the database password through the environment rather than committing it:

```bash
export ETS_DB_PASSWORD='your-password'   # PowerShell: $env:ETS_DB_PASSWORD='your-password'
```

Validate the configuration before starting:

```bash
cd server && python main.py --config configurations.yaml --check
```

### 2. Create the database

```sql
CREATE DATABASE IF NOT EXISTS ets CHARACTER SET utf8mb4;
```

The server creates the `devices` table on first run. Use a least-privilege account that only needs `SELECT`, `INSERT` and `CREATE` on this schema.

### 3. Start the server

```bash
cd server && python main.py --config configurations.yaml
```

Useful flags:

- `--check` — validate the configuration and exit.
- `--no-db` — analyse incoming windows and log results without touching MySQL.
- `--log-level DEBUG` — verbose topic and payload logging.

### 4. Start the dashboard

The GUI reads its credentials from the environment:

```bash
export ETS_DB_USER='ets_reader'
export ETS_DB_PASSWORD='your-password'
export ETS_DB_HOST='127.0.0.1'
export ETS_DB_PORT='3306'
export ETS_DB_NAME='ets'
cd gui && python start.py
```

### 5. Firmware

The firmware uses the legacy ESP-IDF build system. Consult `firmware/README.md`; the upstream documentation specifies ESP-IDF v3.2 and an ESP-WROOM-32 target. Hardware flashing still requires validation on your own target board.

## Data flow contract

The server and firmware agree on this interface:

- **Topic:** `ETS/<room>/<esp_id>`, for example `ETS/1/3`. The listener subscribes to `ETS/#`.
- **Chunk header:** the first line of each MQTT payload is either `F <TID>` (more chunks follow) or `T <TID>` (final chunk). A payload with no header is treated as a single complete window.
- **Payload body:** a JSON array of packet objects, a JSON object wrapping one, or CSV with a header row. Column names are matched case-insensitively, so `mac`, `mac_address` and `device_mac` all work.
- **Fields used:** MAC, SSID, RSSI, timestamp, sequence number, HT Capabilities Info.
- **Analysis:** packets are grouped into a stable device identity using `SHA-256(OUI + HTCI + sequence bucket)`, so a device keeps its identity after MAC randomisation. RSSI maps to zones A (near, >= -65 dBm), B (medium, >= -78 dBm) and C (far, >= -90 dBm). Device type is inferred from the HT Capabilities Info bits.
- **Storage:** one row per device per window in `ets.devices`.

If you change the firmware payload shape, adjust `decode_payload()` and `split_header()` in `server/main.py`.

## Security, privacy and responsible use

- Capture and analyse Wi-Fi management traffic only on networks and devices where you have explicit authorisation.
- Device identifiers and probe-request metadata may be personal data. Minimise collection, access, retention and sharing.
- Never commit Wi-Fi passwords, MQTT credentials, database passwords, private IP details or raw capture files.
- Use a least-privilege database account.
- Rotate any credential that was ever committed or shared; deleting it from the latest version does not remove it from Git history.

## Development status

- `tools/packet_report.py` has unit tests and is verified.
- `server/main.py` and `gui/start.py` are original scaffolds written to satisfy the documented interface. They have not been run against live ESP32 hardware in this repository, so treat the firmware-to-server integration as unverified until you test it on your own setup.
- The legacy firmware and the end-to-end MQTT path have not been validated here.

Do not describe hardware deployment or live monitoring as tested until you have run those checks yourself.

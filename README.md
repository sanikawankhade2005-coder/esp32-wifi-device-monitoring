# ESP32 Wi-Fi Device Monitoring System

An academic IoT/networking project built around ESP32 Wi-Fi management-frame monitoring, MQTT transport, a Python processing service, MySQL persistence and a PyQt desktop interface.

> **Project provenance:** This repository incorporates upstream ETS-PoliTO ESP32 Sniffer code and related components. Preserve the original notices and licenses in `UPSTREAM_NOTICES.md` and the component folders. Clearly distinguish upstream code from your own modifications.

## Architecture

```text
ESP32 firmware (C / legacy ESP-IDF)
  -> authorised Wi-Fi management-frame observation
  -> MQTT transport
  -> Python ingestion and analysis
  -> MySQL persistence
  -> PyQt desktop visualisation
```

## Repository contents

- `firmware/` — ESP32 firmware documentation and configuration guidance.
- `server/` — Python MQTT listener, data handling and analysis.
- `gui/` — PyQt desktop interface.
- `tools/packet_report.py` — privacy-conscious CSV reporting utility (added as a project extension).
- `tools/tests/` — automated tests for the reporting utility.
- `tools/README.md` — usage and test instructions.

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
# Windows PowerShell: .venv\\Scripts\\Activate.ps1
# macOS/Linux: source .venv/bin/activate
pip install -r server/requirements.txt
pip install -r gui/requirements.txt
```

Copy the example configuration files to local files named `configurations.yaml` and configure the MQTT broker, database and room layout. Do not commit local credentials.

Start the server from `server/`:

```bash
python main.py --config configurations.yaml
```

Start the GUI from `gui/` after setting `ETS_DB_USER`, `ETS_DB_PASSWORD`, `ETS_DB_HOST`, `ETS_DB_PORT` and `ETS_DB_NAME`:

```bash
python start.py
```

The firmware uses the legacy ESP-IDF build system. Consult `firmware/README.md` and `firmware/README_CONFIGURATION.md`; the upstream documentation specifies ESP-IDF v3.2 and an ESP-WROOM-32 target. Hardware flashing and live MQTT integration still require validation on the target setup.

## Security, privacy and responsible use

- Capture and analyse Wi-Fi management traffic only on networks and devices where you have explicit authorisation.
- Device identifiers and probe-request metadata may be personal data. Minimise collection, access, retention and sharing.
- Never commit Wi-Fi passwords, MQTT credentials, database passwords, private IP details or raw capture files.
- Use a least-privilege database account.
- Rotate any credential that was ever committed or shared; deleting it from the latest version does not remove it from Git history.
- Keep raw captures and unredacted reports private. The reporting helper pseudonymises MAC addresses by default and suppresses SSID values.

## Development status

The packet-report extension includes unit tests. The legacy firmware, MQTT broker, MySQL integration and desktop GUI have not been fully validated end-to-end in this environment. Do not describe hardware deployment or live monitoring as tested until you have run those checks yourself.

## Interview discussion

Be ready to explain the ESP32 promiscuous-mode callback, MQTT message flow, server-side parsing, database schema, room-analysis assumptions, GUI queries, privacy controls and which components you personally implemented versus adapted from upstream projects.

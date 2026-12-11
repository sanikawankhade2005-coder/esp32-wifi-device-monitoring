# ESP32 Wi-Fi Device Monitoring System

An ESP32-based Wi-Fi probe-request monitoring system with a Python server, MQTT messaging, MySQL persistence, and a PyQt desktop interface.

> **Project provenance:** This codebase includes and adapts components from the ETS-PoliTO ESP32 Sniffer project and related server/GUI projects. Preserve upstream notices and licenses. Clearly document your own contributions; do not claim the entire upstream implementation as original work.

## Architecture

```text
ESP32 firmware (ESP-IDF / C)
  -> Wi-Fi promiscuous-mode capture of supported management frames
  -> local buffering / MQTT transfer
  -> Python server (MQTT listener, parsing, analysis)
  -> MySQL persistence
  -> PyQt desktop GUI (device/room views and historical graphs)
```

## Repository layout

- `firmware/` — ESP32 firmware and ESP-IDF components.
- `server/` — MQTT listener, data handling, analysis and MySQL persistence.
- `gui/` — PyQt desktop application and image assets.
- `server/configurations.example.yaml` — safe server configuration template.
- `gui/configurations.example.yaml` — room-layout template.
- `.env.example` — example GUI database environment variables.

## Security and privacy

- Never commit real Wi-Fi passwords, MQTT credentials, database passwords, private IP details, or captured device data.
- Copy example configuration files to local files named `configurations.yaml`; keep local secrets out of Git.
- Use a dedicated least-privilege MySQL account rather than the MySQL root account.
- Capture and analyze Wi-Fi management traffic only on networks/devices where you have authorization. Device identifiers and probe information can be personal data; minimize collection, retention and sharing.
- If any real credential was ever committed or shared, rotate it. Removing it from current files does not invalidate copies or Git history elsewhere.

## Python setup

From the repository root:

```bash
python -m venv .venv
# Windows PowerShell: .venv\\Scripts\\Activate.ps1
# macOS/Linux: source .venv/bin/activate
pip install -r server/requirements.txt
pip install -r gui/requirements.txt
```

Copy the example configurations to local `configurations.yaml` files and edit them for your MQTT broker, MySQL database, and room layout.

Start the server from `server/`:

```bash
python main.py --config configurations.yaml
```

Start the GUI from `gui/` after setting `ETS_DB_USER`, `ETS_DB_PASSWORD`, `ETS_DB_HOST`, `ETS_DB_PORT`, and `ETS_DB_NAME`:

```bash
python start.py
```

The firmware uses the legacy ESP-IDF build system. Consult the firmware documentation; the upstream project documents ESP-IDF v3.2 and an ESP-WROOM-32 target. Hardware flashing and live MQTT operation have not been verified in this cleanup.

## Important limitations

This is a packaging/cleanup pass, not a modernization or verified end-to-end deployment. Build, hardware, broker and database integration must be tested on the target setup before describing the project as reproducibly deployable. See `UPSTREAM_NOTICES.md` for provenance.

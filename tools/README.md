# Local packet report utility

This repository includes a privacy-conscious CSV reporting helper. It does **not**
capture traffic; it summarises an export produced by the authorised monitoring
pipeline.

## Run

```bash
python tools/packet_report.py path/to/authorised_capture.csv --output report.json
```

Expected columns are detected case-insensitively. Supported aliases:
- MAC: `mac`, `mac_address`, `device_mac`, `address`
- RSSI: `rssi`, `signal`, `signal_strength`
- Time: `timestamp`, `time`, `datetime`
- SSID: `ssid`, `requested_ssid`

By default, MAC addresses are pseudonymised and SSID values are never written
to the report. Use a private, stable salt for local correlation. Do not publish
raw captures or reports containing personal data.

## Tests

```bash
python -m unittest discover -s tools/tests -v
```

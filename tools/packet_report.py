#!/usr/bin/env python3
"""Summarise an authorised Wi-Fi management-frame CSV export.

This utility does not capture packets. It analyses an existing CSV export and
supports MAC pseudonymisation so reports can be shared with less identifying
information.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from statistics import mean
from typing import Any

MAC_FIELDS = ("mac", "mac_address", "device_mac", "address")
RSSI_FIELDS = ("rssi", "signal", "signal_strength")
TIME_FIELDS = ("timestamp", "time", "datetime")
SSID_FIELDS = ("ssid", "requested_ssid")


def first_value(row: dict[str, str], candidates: tuple[str, ...]) -> str:
    lowered = {key.lower().strip(): value for key, value in row.items() if key}
    for candidate in candidates:
        value = lowered.get(candidate)
        if value is not None and value.strip():
            return value.strip()
    return ""


def pseudonymise(value: str, salt: str) -> str:
    """Return a stable per-report identifier; never emit the original MAC."""
    digest = hashlib.sha256((salt + value.lower()).encode("utf-8")).hexdigest()
    return "device-" + digest[:10]


def parse_timestamp(value: str) -> str:
    if not value:
        return "unknown"
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return parsed.strftime("%Y-%m-%d %H:00")
    except ValueError:
        return "unparsed"


def analyse_csv(path: Path, *, salt: str = "local-report", redact: bool = True) -> dict[str, Any]:
    devices: Counter[str] = Counter()
    rssi_by_device: dict[str, list[float]] = defaultdict(list)
    hourly: Counter[str] = Counter()
    ssids: Counter[str] = Counter()
    rows_seen = 0

    with path.open("r", newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        if not reader.fieldnames:
            raise ValueError("CSV must include a header row")
        for row in reader:
            rows_seen += 1
            mac = first_value(row, MAC_FIELDS) or "unknown"
            device = pseudonymise(mac, salt) if redact and mac != "unknown" else mac
            devices[device] += 1

            raw_rssi = first_value(row, RSSI_FIELDS)
            try:
                rssi_by_device[device].append(float(raw_rssi))
            except (TypeError, ValueError):
                pass

            hourly[parse_timestamp(first_value(row, TIME_FIELDS))] += 1
            ssid = first_value(row, SSID_FIELDS)
            if ssid:
                # SSIDs can reveal personal information; omit them from output.
                ssids["observed_ssid_field_present"] += 1

    return {
        "records_processed": rows_seen,
        "unique_devices": len(devices),
        "device_observations": [
            {
                "device": device,
                "observations": count,
                "average_rssi_dbm": round(mean(rssi_by_device[device]), 2)
                if rssi_by_device[device] else None,
            }
            for device, count in devices.most_common()
        ],
        "observations_by_hour": dict(sorted(hourly.items())),
        "ssid_values_suppressed": sum(ssids.values()),
        "privacy": {
            "mac_addresses_pseudonymised": redact,
            "ssid_values_included": False,
            "note": "Use only authorised captures; treat source CSV files as sensitive.",
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv_file", type=Path, help="CSV export to analyse")
    parser.add_argument("--salt", default="local-report", help="local pseudonymisation salt")
    parser.add_argument("--keep-mac", action="store_true", help="include raw MACs (not recommended)")
    parser.add_argument("--output", type=Path, help="write JSON report to this path")
    args = parser.parse_args()

    report = analyse_csv(args.csv_file, salt=args.salt, redact=not args.keep_mac)
    rendered = json.dumps(report, indent=2)
    if args.output:
        args.output.write_text(rendered + "\n", encoding="utf-8")
    else:
        print(rendered)


if __name__ == "__main__":
    main()

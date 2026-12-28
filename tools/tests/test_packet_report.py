import csv
import tempfile
import unittest
from pathlib import Path

from tools.packet_report import analyse_csv, pseudonymise


class PacketReportTests(unittest.TestCase):
    def test_pseudonym_is_stable_and_does_not_reveal_mac(self):
        mac = "aa:bb:cc:dd:ee:ff"
        token = pseudonymise(mac, "test")
        self.assertEqual(token, pseudonymise(mac, "test"))
        self.assertNotIn(mac, token)

    def test_report_aggregates_and_suppresses_identifiers(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "capture.csv"
            with path.open("w", newline="", encoding="utf-8") as handle:
                writer = csv.DictWriter(handle, fieldnames=["mac", "rssi", "timestamp", "ssid"])
                writer.writeheader()
                writer.writerow({"mac": "aa:bb:cc:dd:ee:ff", "rssi": "-45",
                                 "timestamp": "2026-12-28T10:15:00", "ssid": "private-network"})
                writer.writerow({"mac": "aa:bb:cc:dd:ee:ff", "rssi": "-55",
                                 "timestamp": "2026-12-28T10:25:00", "ssid": "private-network"})
            report = analyse_csv(path, salt="test")
            self.assertEqual(report["records_processed"], 2)
            self.assertEqual(report["unique_devices"], 1)
            self.assertEqual(report["device_observations"][0]["average_rssi_dbm"], -50.0)
            self.assertEqual(report["ssid_values_suppressed"], 2)
            self.assertNotIn("private-network", str(report))
            self.assertNotIn("aa:bb:cc:dd:ee:ff", str(report))


if __name__ == "__main__":
    unittest.main()

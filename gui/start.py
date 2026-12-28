"""PyQt5 desktop interface for the ESP32 Wi-Fi device-monitoring system.

Reads the MySQL `devices` table written by server/main.py and presents four
views: a live room map, device count over time, MAC frequency ranking and
device-type analytics.

This module is an original implementation written to fill in the documented
interface. It is not derived from the upstream ETS-PoliTO GUI application;
see UPSTREAM_NOTICES.md.

Database credentials are read from the environment so they never live in the
repository: ETS_DB_USER, ETS_DB_PASSWORD, ETS_DB_HOST, ETS_DB_PORT, ETS_DB_NAME.
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path
from typing import Any

from matplotlib.backends.backend_qt5agg import FigureCanvasQTAgg as FigureCanvas
from matplotlib.figure import Figure
from PyQt5 import QtCore, QtWidgets

REFRESH_INTERVAL_MS = 5000

ZONE_COLOURS = {"A": "#2ecc71", "B": "#f39c12", "C": "#e74c3c", "D": "#7f8c8d"}
ZONE_LABELS = {
    "A": "A - near (>= -65 dBm)",
    "B": "B - medium (>= -78 dBm)",
    "C": "C - far (>= -90 dBm)",
    "D": "D - very far",
}


def connection_settings() -> dict[str, Any]:
    """Collect database settings from the environment."""
    return {
        "user": os.environ.get("ETS_DB_USER", ""),
        "password": os.environ.get("ETS_DB_PASSWORD", ""),
        "host": os.environ.get("ETS_DB_HOST", "127.0.0.1"),
        "port": int(os.environ.get("ETS_DB_PORT", "3306")),
        "database": os.environ.get("ETS_DB_NAME", "ets"),
    }


def load_config(path: Path) -> dict[str, Any]:
    import yaml

    if not path.exists():
        return {"numRoom": 1, "room": {"1": {"numEsp": 1, "X": 0.0, "Y": 0.0}}}
    return yaml.safe_load(path.read_text(encoding="utf-8")) or {}


class Database:
    """Read-only access to the devices table."""

    def __init__(self, settings: dict[str, Any]) -> None:
        self._settings = settings
        self._connection: Any = None

    def connection(self) -> Any:
        import mysql.connector

        if self._connection is None or not self._connection.is_connected():
            self._connection = mysql.connector.connect(**self._settings)
        return self._connection

    def query(self, sql: str, params: tuple[Any, ...] = ()) -> list[tuple[Any, ...]]:
        cursor = self.connection().cursor()
        try:
            cursor.execute(sql, params)
            return list(cursor.fetchall())
        finally:
            cursor.close()

    def latest_devices(self, tid: str | None = None) -> list[tuple[Any, ...]]:
        """Most recent window per device, deduplicated by STABLE_ID."""
        if tid:
            return self.query(
                "SELECT STABLE_ID, MAC, X, Y, ZONE, DEVICE_TYPE, TID, record "
                "FROM devices WHERE TID = %s ORDER BY STABLE_ID",
                (tid,),
            )
        return self.query(
            "SELECT STABLE_ID, MAC, X, Y, ZONE, DEVICE_TYPE, TID, record FROM devices d "
            "WHERE record = (SELECT MAX(record) FROM devices WHERE STABLE_ID = d.STABLE_ID) "
            "ORDER BY STABLE_ID"
        )

    def device_counts(self, limit: int = 60) -> list[tuple[Any, ...]]:
        return self.query(
            "SELECT TID, COUNT(DISTINCT STABLE_ID) FROM devices "
            "GROUP BY TID ORDER BY MIN(record) DESC LIMIT %s",
            (limit,),
        )

    def mac_frequency(self, limit: int = 15) -> list[tuple[Any, ...]]:
        return self.query(
            "SELECT STABLE_ID, COUNT(*) FROM devices "
            "GROUP BY STABLE_ID ORDER BY COUNT(*) DESC LIMIT %s",
            (limit,),
        )

    def device_types(self) -> list[tuple[Any, ...]]:
        return self.query(
            "SELECT DEVICE_TYPE, COUNT(DISTINCT STABLE_ID) FROM devices GROUP BY DEVICE_TYPE"
        )

    def available_windows(self, limit: int = 50) -> list[str]:
        rows = self.query("SELECT DISTINCT TID FROM devices ORDER BY TID DESC LIMIT %s", (limit,))
        return [str(row[0]) for row in rows]


class RoomMap(QtWidgets.QWidget):
    """Scatter the latest devices across the configured room."""

    def __init__(self, config: dict[str, Any]) -> None:
        super().__init__()
        self.config = config
        self.figure = Figure(figsize=(5, 4), tight_layout=True)
        self.canvas = FigureCanvas(self.figure)
        layout = QtWidgets.QVBoxLayout(self)
        layout.addWidget(self.canvas)

    def _room_extent(self) -> tuple[float, float]:
        rooms = self.config.get("room") or {}
        first = next(iter(rooms.values()), {})
        return float(first.get("X", 5.0)), float(first.get("Y", 5.0))

    def update_devices(self, rows: list[tuple[Any, ...]]) -> None:
        self.figure.clear()
        axes = self.figure.add_subplot(111)
        width, height = self._room_extent()
        axes.set_xlim(0, max(width, 1.0))
        axes.set_ylim(0, max(height, 1.0))
        axes.set_xlabel("X (m)")
        axes.set_ylabel("Y (m)")
        axes.set_title(f"Room view - {len(rows)} device(s) in the latest window")
        axes.grid(True, linestyle=":", alpha=0.4)

        for stable_id, _mac, x, y, zone, device_type, _tid, _record in rows:
            colour = ZONE_COLOURS.get(str(zone), ZONE_COLOURS["D"])
            axes.scatter(float(x), float(y), s=90, color=colour, edgecolors="black", zorder=3)
            axes.annotate(
                f"{stable_id}\n{device_type}",
                (float(x), float(y)),
                textcoords="offset points",
                xytext=(6, 6),
                fontsize=7,
            )
        self.canvas.draw()


class ChartPanel(QtWidgets.QWidget):
    """A labelled matplotlib axes inside a titled group box."""

    def __init__(self, title: str, kind: str) -> None:
        super().__init__()
        self.kind = kind
        self.figure = Figure(figsize=(5, 3.2), tight_layout=True)
        self.canvas = FigureCanvas(self.figure)
        box = QtWidgets.QGroupBox(title)
        inner = QtWidgets.QVBoxLayout(box)
        inner.addWidget(self.canvas)
        layout = QtWidgets.QVBoxLayout(self)
        layout.addWidget(box)
        self.axes = self.figure.add_subplot(111)

    def update_data(self, rows: list[tuple[Any, ...]]) -> None:
        self.axes.clear()
        if not rows:
            self.axes.text(0.5, 0.5, "No data yet", ha="center", va="center")
            self.axes.set_axis_off()
            self.canvas.draw()
            return
        self.axes.set_axis_on()
        if self.kind == "time":
            tids = [str(row[0]) for row in rows][::-1]
            counts = [int(row[1]) for row in rows][::-1]
            self.axes.plot(tids, counts, marker="o")
            self.axes.set_ylabel("Devices")
            self.axes.tick_params(axis="x", rotation=60, labelsize=7)
        elif self.kind == "mac":
            labels = [str(row[0]) for row in rows]
            counts = [int(row[1]) for row in rows]
            self.axes.barh(labels[::-1], counts[::-1], color="#3498db")
            self.axes.tick_params(axis="y", labelsize=7)
            self.axes.set_xlabel("Observations")
        else:
            labels = [str(row[0]) for row in rows]
            counts = [int(row[1]) for row in rows]
            self.axes.pie(counts, labels=labels, autopct="%1.0f%%", textprops={"fontsize": 8})
        self.canvas.draw()


class MainWindow(QtWidgets.QMainWindow):
    def __init__(self, database: Database, config: dict[str, Any]) -> None:
        super().__init__()
        self.database = database
        self.setWindowTitle("ESP32 Wi-Fi Device Monitoring")
        self.resize(1180, 760)

        central = QtWidgets.QWidget()
        self.setCentralWidget(central)
        root = QtWidgets.QVBoxLayout(central)

        controls = QtWidgets.QHBoxLayout()
        self.room_map = RoomMap(config)
        self.map_panel = QtWidgets.QGroupBox("Room view")
        map_layout = QtWidgets.QVBoxLayout(self.map_panel)
        map_layout.addWidget(self.room_map)

        self.time_panel = ChartPanel("Device count over time", "time")
        self.mac_panel = ChartPanel("MAC frequency ranking", "mac")
        self.type_panel = ChartPanel("Device types", "type")

        controls.addWidget(QtWidgets.QLabel("Window:"))
        self.window_selector = QtWidgets.QComboBox()
        self.window_selector.addItem("Latest")
        self.window_selector.currentIndexChanged.connect(self.refresh)
        controls.addWidget(self.window_selector)
        controls.addStretch(1)
        self.status_label = QtWidgets.QLabel("Starting...")
        controls.addWidget(self.status_label)
        refresh = QtWidgets.QPushButton("Refresh")
        refresh.clicked.connect(self.refresh)
        controls.addWidget(refresh)
        auto = QtWidgets.QPushButton("Pause auto-refresh")
        auto.setCheckable(True)
        auto.toggled.connect(self._toggle_auto)
        controls.addWidget(auto)
        root.addLayout(controls)

        grid = QtWidgets.QGridLayout()
        grid.addWidget(self.map_panel, 0, 0)
        grid.addWidget(self.time_panel, 0, 1)
        grid.addWidget(self.mac_panel, 1, 0)
        grid.addWidget(self.type_panel, 1, 1)
        root.addLayout(grid)

        legend = QtWidgets.QLabel(
            "  |  ".join(ZONE_LABELS[key] for key in ("A", "B", "C", "D"))
            + "    MAC addresses are pseudonymised as STABLE_ID values."
        )
        legend.setWordWrap(True)
        root.addWidget(legend)

        self.timer = QtCore.QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(REFRESH_INTERVAL_MS)
        self.refresh()

    def _toggle_auto(self, paused: bool) -> None:
        if paused:
            self.timer.stop()
            self.status_label.setText("Auto-refresh paused")
        else:
            self.timer.start(REFRESH_INTERVAL_MS)
            self.refresh()

    def _sync_windows(self) -> None:
        windows = self.database.available_windows()
        current = self.window_selector.currentText()
        if self.window_selector.count() - 1 == len(windows):
            return
        self.window_selector.blockSignals(True)
        self.window_selector.clear()
        self.window_selector.addItem("Latest")
        self.window_selector.addItems(windows)
        index = self.window_selector.findText(current)
        self.window_selector.setCurrentIndex(max(0, index))
        self.window_selector.blockSignals(False)

    @QtCore.pyqtSlot()
    def refresh(self) -> None:
        selected = self.window_selector.currentText()
        chosen = None if selected == "Latest" else selected
        try:
            self._sync_windows()
            devices = self.database.latest_devices(chosen)
            self.room_map.update_devices(devices)
            self.time_panel.update_data(self.database.device_counts())
            self.mac_panel.update_data(self.database.mac_frequency())
            self.type_panel.update_data(self.database.device_types())
            window = chosen or "latest"
            self.status_label.setText(
                f"{len(devices)} device(s) in window {window} - updated "
                f"{QtCore.QTime.currentTime().toString('HH:mm:ss')}"
            )
        except Exception as error:  # surfaced in the UI, not swallowed
            self.status_label.setText(f"Database error: {error}")


def create_window() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=Path("configurations.yaml"))
    args = parser.parse_args(sys.argv[1:])

    config = load_config(args.config)
    settings = connection_settings()
    if not settings["user"]:
        print(
            "ETS_DB_USER is not set. Export ETS_DB_USER, ETS_DB_PASSWORD and "
            "optionally ETS_DB_HOST, ETS_DB_PORT, ETS_DB_NAME before starting.",
            file=sys.stderr,
        )
        return 2

    application = QtWidgets.QApplication(sys.argv)
    database = Database(settings)
    window = MainWindow(database, config)
    window.show()
    return application.exec_()


def main() -> int:
    """Alias kept so the documented `python start.py` entry point works."""
    return create_window()


if __name__ == "__main__":
    sys.exit(create_window())

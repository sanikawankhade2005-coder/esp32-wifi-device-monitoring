"""ESP32 Wi-Fi device-monitoring ingestion and analysis service.

Pipeline: MQTT (ETS/#) -> time-window grouping -> analysis -> MySQL -> GUI.

This module is an original implementation written to fill in the documented
interface. It follows the topic and schema conventions described in README.md
and server/configurations.example.yaml. It is not derived from the upstream
ETS-PoliTO server; see UPSTREAM_NOTICES.md.

IMPORTANT: reading Wi-Fi management frames is lawful only on networks and
devices where you have explicit authorisation. Probe-request metadata may be
personal data - minimise, restrict and delete it. Never commit credentials or
raw captures.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import logging
import re
import signal
import sys
import threading
import time
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable

LOGGER = logging.getLogger("ets")

# --- Packet record contract -------------------------------------------------

MAC_FIELDS = ("mac", "mac_address", "device_mac", "address")
SSID_FIELDS = ("ssid", "requested_ssid")
RSSI_FIELDS = ("rssi", "signal", "signal_strength")
TIME_FIELDS = ("timestamp", "time", "datetime")
SN_FIELDS = ("sn", "sequence_number", "sequence", "seq")
HTCI_FIELDS = ("htci", "ht_capabilities", "ht_capabilities_info")

# RSSI zone thresholds in dBm, strongest first.
ZONES: tuple[tuple[str, float], ...] = (
    ("A", -65.0),  # near
    ("B", -78.0),  # medium
    ("C", -90.0),  # far
)


def _pick(row: dict[str, Any], candidates: Iterable[str]) -> str:
    """Return the first non-empty value in `row` matching a candidate key."""
    lowered = {str(key).lower().strip(): value for key, value in row.items() if key}
    for candidate in candidates:
        value = lowered.get(candidate)
        if value is not None and str(value).strip():
            return str(value).strip()
    return ""


def zone_for_rssi(rssi: float) -> str:
    """Classify a signal strength into a proximity zone (A nearest, C farthest)."""
    for name, threshold in ZONES:
        if rssi >= threshold:
            return name
    return "D"


def device_type_from_htci(htci: str) -> str:
    """Coarse device class from the HT Capabilities Info field.

    A deliberately simple, documented heuristic: HT capability bit patterns
    broadly distinguish capable (laptop-class) from constrained (IoT-class)
    hardware. Refine it against your own captures.
    """
    if not htci:
        return "unknown"
    try:
        value = int(htci, 16) if htci.lower().startswith("0x") else int(htci)
    except ValueError:
        return "unknown"
    if value <= 0:
        return "unknown"
    if value & 0x0200:
        return "laptop"
    if value & 0x0010:
        return "iot"
    return "phone"


def stable_id(mac: str, htci: str, sn: str, window: int = 32) -> str:
    """Build an identifier that survives MAC randomisation.

    Modern devices rotate their MAC address, so the MAC cannot be the identity.
    The OUI (first three octets) is more stable, combined with device
    capabilities and a bucketed sequence number.
    """
    oui = ":".join(mac.lower().split(":")[:3])
    sn_bucket = "-1"
    try:
        sn_bucket = str(int(sn) // window)
    except (TypeError, ValueError):
        pass
    digest = hashlib.sha256(f"{oui}|{htci}|{sn_bucket}".encode("utf-8")).hexdigest()
    return "dev-" + digest[:16]


def packet_hash(payload: str) -> str:
    """Stable hash used to group repeated frames and deduplicate counting."""
    return hashlib.md5(payload.encode("utf-8")).hexdigest()


# --- Configuration ----------------------------------------------------------


@dataclass
class RoomConfig:
    room_id: str
    num_esps: int = 1
    x: float = 0.0
    y: float = 0.0
    esp_coords: dict[str, tuple[float, float]] = field(default_factory=dict)


@dataclass
class Settings:
    mqtt_broker: str = "127.0.0.1"
    mqtt_port: int = 1883
    mqtt_topic: str = "ETS/#"
    mqtt_transport: str = "tcp"
    mqtt_username: str = ""
    mqtt_password: str = ""
    keep_alive: int = 60
    rooms: dict[str, RoomConfig] = field(default_factory=dict)
    db_user: str = ""
    db_password: str = ""
    db_host: str = "127.0.0.1"
    db_port: int = 3306
    db_name: str = "ets"

    @classmethod
    def from_yaml(cls, path: Path) -> "Settings":
        import yaml  # lazy import so --help works without dependencies

        raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        settings = cls(
            mqtt_broker=raw.get("MQTT_Broker", "127.0.0.1"),
            mqtt_port=int(raw.get("MQTT_Port", 1883)),
            mqtt_topic=raw.get("MQTT_Topic", "ETS/#"),
            mqtt_transport=raw.get("MQTT_Transport", "tcp"),
            mqtt_username=raw.get("MQTT_username_listener", "") or "",
            mqtt_password=raw.get("MQTT_password_listener", "") or "",
            keep_alive=int(raw.get("Keep_Alive_Interval", 60)),
            db_user=raw.get("username", "") or "",
            db_password=raw.get("password", "") or "",
            db_host=raw.get("host", "127.0.0.1"),
            db_port=int(raw.get("port", 3306)),
            db_name=raw.get("database", "ets"),
        )
        for room_id, room in (raw.get("room") or {}).items():
            coords = {
                str(esp): (float(spec.get("X", 0.0)), float(spec.get("Y", 0.0)))
                for esp, spec in (room.get("EspCoor") or {}).items()
            }
            settings.rooms[str(room_id)] = RoomConfig(
                room_id=str(room_id),
                num_esps=int(room.get("numEsp", max(1, len(coords)))),
                x=float(room.get("X", 0.0)),
                y=float(room.get("Y", 0.0)),
                esp_coords=coords,
            )
        return settings


# --- Parsing ----------------------------------------------------------------


@dataclass
class Observation:
    room_id: str
    esp_id: str
    mac: str
    ssid: str
    rssi: float | None
    timestamp: str
    sequence: str
    htci: str
    payload_hash: str


TOPIC_RE = re.compile(r"^(?P<prefix>[^/]+)/(?P<room>[^/]+)/(?P<esp>[^/]+)$")


def parse_topic(topic: str) -> tuple[str, str] | None:
    """Extract (room_id, esp_id) from a topic such as ETS/1/3."""
    match = TOPIC_RE.match(topic)
    if not match:
        return None
    return match.group("room"), match.group("esp")


def observation_from_row(room_id: str, esp_id: str, row: dict[str, Any]) -> Observation:
    mac = _pick(row, MAC_FIELDS) or "unknown"
    htci = _pick(row, HTCI_FIELDS)
    sequence = _pick(row, SN_FIELDS)
    raw_rssi = _pick(row, RSSI_FIELDS)
    try:
        rssi: float | None = float(raw_rssi)
    except (TypeError, ValueError):
        rssi = None
    return Observation(
        room_id=room_id,
        esp_id=esp_id,
        mac=mac,
        ssid=_pick(row, SSID_FIELDS),
        rssi=rssi,
        timestamp=_pick(row, TIME_FIELDS),
        sequence=sequence,
        htci=htci,
        payload_hash=packet_hash(json.dumps(row, sort_keys=True, default=str)),
    )


def decode_payload(payload: bytes) -> list[dict[str, Any]]:
    """Decode an MQTT payload into packet rows.

    The firmware sends chunked bulk data. Accepted shapes, in order: a JSON
    array of objects, a JSON object wrapping such an array, or CSV with a
    header row.
    """
    text = payload.decode("utf-8", errors="replace").strip()
    if not text:
        return []
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        import csv as _csv
        import io

        reader = _csv.DictReader(io.StringIO(text))
        return [dict(row) for row in reader]
    if isinstance(parsed, list):
        return [row for row in parsed if isinstance(row, dict)]
    if isinstance(parsed, dict):
        for key in ("packets", "data", "rows", "records"):
            value = parsed.get(key)
            if isinstance(value, list):
                return [row for row in value if isinstance(row, dict)]
        return [parsed]
    return []


# --- Analysis ---------------------------------------------------------------


@dataclass
class DeviceRecord:
    hash: str
    stable_id: str
    mac: str
    tid: str
    room_id: str
    x: float
    y: float
    zone: str
    device_type: str
    sequence: str
    htci: str


def estimate_position(
    observations: list[Observation], room: RoomConfig | None
) -> tuple[float, float]:
    """Approximate position from one ESP, or trilateration from three or more."""
    if room is None:
        return (0.0, 0.0)
    usable = [o for o in observations if o.rssi is not None and o.esp_id in room.esp_coords]
    if not usable:
        return (room.x, room.y)
    if len({o.esp_id for o in usable}) >= 3:
        weight_total = 0.0
        x_total = 0.0
        y_total = 0.0
        for obs in usable:
            weight = max(1.0, abs(obs.rssi or 0.0))
            ex, ey = room.esp_coords[obs.esp_id]
            x_total += ex * weight
            y_total += ey * weight
            weight_total += weight
        if weight_total:
            return (round(x_total / weight_total, 2), round(y_total / weight_total, 2))
    nearest = max(usable, key=lambda o: o.rssi if o.rssi is not None else -999)
    return room.esp_coords.get(nearest.esp_id, (room.x, room.y))


def analyse_window(
    tid: str,
    observations: list[Observation],
    rooms: dict[str, RoomConfig],
) -> list[DeviceRecord]:
    """Group one time window into per-device records ready for storage."""
    by_identity: dict[str, list[Observation]] = defaultdict(list)
    for obs in observations:
        by_identity[stable_id(obs.mac, obs.htci, obs.sequence)].append(obs)

    records: list[DeviceRecord] = []
    for identity, group in by_identity.items():
        representative = group[0]
        room = rooms.get(representative.room_id)
        x, y = estimate_position(group, room)
        strengths = [o.rssi for o in group if o.rssi is not None]
        average = sum(strengths) / len(strengths) if strengths else None
        records.append(
            DeviceRecord(
                hash=representative.payload_hash,
                stable_id=identity,
                mac=representative.mac,
                tid=tid,
                room_id=representative.room_id,
                x=x,
                y=y,
                zone=zone_for_rssi(average) if average is not None else "unknown",
                device_type=device_type_from_htci(representative.htci),
                sequence=representative.sequence,
                htci=representative.htci,
            )
        )
    return records


# --- Persistence ------------------------------------------------------------

SCHEMA = """
CREATE TABLE IF NOT EXISTS devices (
    id BIGINT AUTO_INCREMENT PRIMARY KEY,
    HASH CHAR(32) NOT NULL,
    STABLE_ID VARCHAR(32) NOT NULL,
    MAC VARCHAR(32) NOT NULL,
    TID VARCHAR(64) NOT NULL,
    ROOM_ID VARCHAR(32) NOT NULL,
    X FLOAT NOT NULL DEFAULT 0,
    Y FLOAT NOT NULL DEFAULT 0,
    ZONE VARCHAR(8) NOT NULL DEFAULT 'unknown',
    DEVICE_TYPE VARCHAR(32) NOT NULL DEFAULT 'unknown',
    SEQUENCE_NUMBER VARCHAR(32) NOT NULL DEFAULT '',
    HTCI VARCHAR(32) NOT NULL DEFAULT '',
    record TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    INDEX idx_stable_id (STABLE_ID),
    INDEX idx_tid (TID),
    INDEX idx_room (ROOM_ID),
    INDEX idx_record (record)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
"""


class Storage:
    """Thin MySQL layer. Keeps a single connection; reconnects on failure."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._connection: Any = None
        self._lock = threading.Lock()

    def _connect(self) -> Any:
        import mysql.connector  # lazy import

        return mysql.connector.connect(
            user=self._settings.db_user,
            password=self._settings.db_password,
            host=self._settings.db_host,
            port=self._settings.db_port,
            database=self._settings.db_name,
            autocommit=True,
        )

    def connection(self) -> Any:
        with self._lock:
            if self._connection is None or not self._connection.is_connected():
                self._connection = self._connect()
            return self._connection

    def ensure_schema(self) -> None:
        cursor = self.connection().cursor()
        try:
            cursor.execute(SCHEMA)
        finally:
            cursor.close()

    def save(self, records: list[DeviceRecord]) -> int:
        if not records:
            return 0
        cursor = self.connection().cursor()
        try:
            cursor.executemany(
                "INSERT INTO devices "
                "(HASH, STABLE_ID, MAC, TID, ROOM_ID, X, Y, ZONE, DEVICE_TYPE, "
                " SEQUENCE_NUMBER, HTCI) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                [
                    (
                        r.hash, r.stable_id, r.mac, r.tid, r.room_id, r.x, r.y,
                        r.zone, r.device_type, r.sequence, r.htci,
                    )
                    for r in records
                ],
            )
        finally:
            cursor.close()
        return len(records)


# --- MQTT service -----------------------------------------------------------


class Collector:
    """Buffer MQTT chunks per TID until every expected ESP has closed it."""

    def __init__(self, expected_esps: int = 1) -> None:
        self.expected_esps = max(1, expected_esps)
        self._buffers: dict[str, dict[str, list[Observation]]] = defaultdict(lambda: defaultdict(list))
        self._closed: dict[str, set[str]] = defaultdict(set)

    def add(self, tid: str, final: bool, observations: list[Observation]) -> bool:
        """Add a chunk; return True when the window is complete and ready."""
        state = self._buffers[tid]
        for obs in observations:
            state[f"{obs.room_id}/{obs.esp_id}"].append(obs)
        if final:
            for obs in observations:
                self._closed[tid].add(f"{obs.room_id}/{obs.esp_id}")
        return len(self._closed[tid]) >= self.expected_esps and bool(state)

    def drain(self, tid: str) -> list[Observation]:
        merged: list[Observation] = []
        for group in self._buffers.pop(tid, {}).values():
            merged.extend(group)
        self._closed.pop(tid, None)
        return merged


HEADER_RE = re.compile(r"^\s*(?P<kind>[FT])\s+(?P<tid>\S+)\s*$")


def split_header(payload: bytes) -> tuple[str, bool, bytes]:
    """Separate the F/T header line from the body.

    F <TID> marks a non-final chunk, T <TID> the last one. A payload with no
    recognisable header is treated as final and self-contained.
    """
    text = payload.decode("utf-8", errors="replace")
    head, _, tail = text.partition("\n")
    match = HEADER_RE.match(head)
    if not match:
        return (f"single-{int(time.time())}", True, payload)
    return (match.group("tid"), match.group("kind") == "T", tail.encode("utf-8"))


def build_service(settings: Settings, storage: Storage | None) -> Callable[[], None]:
    """Return a callable that connects to MQTT and processes until stopped."""
    import paho.mqtt.client as mqtt

    stop_event = threading.Event()
    expected = max((room.num_esps for room in settings.rooms.values()), default=1)
    collector = Collector(expected_esps=expected)

    def on_connect(client: Any, _userdata: Any, _flags: Any, reason_code: Any, *_extra: Any) -> None:
        LOGGER.info("MQTT connected (%s); subscribing to %s", reason_code, settings.mqtt_topic)
        client.subscribe(settings.mqtt_topic)

    def on_message(_client: Any, _userdata: Any, message: Any) -> None:
        topic_parts = parse_topic(message.topic)
        if topic_parts is None:
            LOGGER.debug("Ignoring topic %s", message.topic)
            return
        room_id, esp_id = topic_parts
        if settings.rooms and room_id not in settings.rooms:
            LOGGER.debug("Ignoring unconfigured room %s", room_id)
            return
        tid, final, body = split_header(message.payload)
        rows = decode_payload(body)
        if not rows:
            return
        observations = [observation_from_row(room_id, esp_id, row) for row in rows]
        LOGGER.info("Window %s: %d packets from room %s ESP %s", tid, len(rows), room_id, esp_id)
        if not collector.add(tid, final, observations):
            return
        merged = collector.drain(tid)
        records = analyse_window(tid, merged, settings.rooms)
        LOGGER.info("Window %s: %d device records", tid, len(records))
        if storage is not None:
            try:
                storage.save(records)
            except Exception:  # keep the service alive through DB blips
                LOGGER.exception("Failed to store window %s", tid)

    def run() -> None:
        client = mqtt.Client(client_id="ets-server-listener", transport=settings.mqtt_transport)
        if settings.mqtt_username:
            client.username_pw_set(settings.mqtt_username, settings.mqtt_password or None)
        client.on_connect = on_connect
        client.on_message = on_message
        client.connect(settings.mqtt_broker, settings.mqtt_port, settings.keep_alive)
        client.loop_start()

        def _stop(_signum: int, _frame: Any) -> None:
            LOGGER.info("Shutdown requested")
            stop_event.set()

        for sig in (signal.SIGINT, signal.SIGTERM):
            try:
                signal.signal(sig, _stop)
            except (ValueError, AttributeError):
                pass
        try:
            while not stop_event.is_set():
                time.sleep(0.5)
        finally:
            client.loop_stop()
            client.disconnect()
            LOGGER.info("Stopped")

    return run


# --- Entry point ------------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=Path("configurations.yaml"))
    parser.add_argument("--no-db", action="store_true", help="analyse without writing to MySQL")
    parser.add_argument("--log-level", default="INFO")
    parser.add_argument("--check", action="store_true", help="validate config and exit")
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=getattr(logging, args.log_level.upper(), logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    if not args.config.exists():
        LOGGER.error("Config file not found: %s", args.config)
        LOGGER.error("Copy server/configurations.example.yaml to %s and fill it in.", args.config)
        return 2

    settings = Settings.from_yaml(args.config)
    LOGGER.info(
        "Config loaded: broker=%s:%s topic=%s rooms=%s database=%s@%s",
        settings.mqtt_broker, settings.mqtt_port, settings.mqtt_topic,
        sorted(settings.rooms) or ["(all)"], settings.db_name, settings.db_host,
    )

    if args.check:
        LOGGER.info("Configuration is valid")
        return 0

    storage: Storage | None = None
    if not args.no_db:
        storage = Storage(settings)
        try:
            storage.ensure_schema()
            LOGGER.info("Database ready")
        except Exception:
            LOGGER.exception(
                "Could not reach the database. Check credentials in %s, or run "
                "with --no-db to analyse without storage.", args.config,
            )
            return 3

    build_service(settings, storage)()
    return 0


if __name__ == "__main__":
    sys.exit(main())

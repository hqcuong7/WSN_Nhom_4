#!/usr/bin/env python3
"""
WSN SHT3x Multi-Node Live Dashboard — EE4552 (Nhóm 04, SV3: Bùi Hải Anh)
========================================================================
- 100% Offline (zero external Python packages, zero browser CDN dependencies)
  so it works seamlessly when the laptop connects to ESP32 SoftAP `WSN-GW`.
- 3 colored real-time traces: Relay `1.1` (0x10), Leaf `1.1.1` (0x11), Leaf `1.1.2` (0x12)
  (+ automatic color assignment for extra nodes such as `1.2` in Scenario B).
- Metrics per node: Temp (°C), Humidity (%RH), Hop Count, Sender, RSSI (dBm),
  Prev RTT (ms), RX/DUP/GAP, PDR (%), PLR (%), Last Seen (s), ONLINE/OFFLINE.
- NODE_OFFLINE_S = 20.0 s (ensures red OFFLINE alert < 30 s per FR-05 & Test T6)
  with automatic T6 fault-detection and recovery timing log.
- Per-test CSV session manager: T3, T6, T4_1node, T4_2node, T4_3node,
  T5_pos1, T5_pos2, T5_pos3_2hop, T5_pos3_1hop, plus Download CSV.
- Supports binary 27B DATA + 30B STOP packets (easily editable struct below),
  JSON UDP packets, and key=value text UDP packets, plus `--simulate` mode.

Usage:
  Live with Gateway (connected to Wi-Fi `WSN-GW`):
      python dashboard.py --udp-port 5000 --http-port 8888 --data-dir ./data

  Rehearse / Test offline at home (includes T6 Relay Cut button):
      python dashboard.py --simulate --http-port 8888 --data-dir ./data_sim
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import http.server
import json
import math
import os
import random
import re
import socket
import socketserver
import struct
import threading
import time
import urllib.parse
from collections import deque
from typing import Any, Dict, List, Optional, Tuple

# ==============================================================================
# 1. USER CONFIGURATION & THRESHOLDS (SV3)
# ==============================================================================
NODE_OFFLINE_S: float = 20.0      # < 30s per FR-05 so T6 red alert triggers reliably
DEFAULT_EXPECTED_M: int = 50      # M = 50 packets/run for Monday fast tests
SAMPLE_PERIOD_S: float = 2.0      # SAMPLE_PERIOD_MS = 2000 ms
MAX_CHART_POINTS: int = 120       # Sliding window points per node on charts
MAX_RECENT_PACKETS: int = 80      # Recent packets table rows

# FR-04 environmental alert thresholds (editable in UI or here)
THRESHOLDS = {
    "temp_high": 35.0,   # °C
    "temp_low": 15.0,    # °C
    "rh_high": 85.0,     # %RH
    "rh_low": 30.0,      # %RH
    "rssi_low": -80.0,   # dBm warning
}

# ==============================================================================
# 2. PACKET FORMAT CONFIGURATION (EDIT HERE IF SV2 FIRMWARE STRUCT DIFFERS)
# ==============================================================================
# Binary 27-byte DATA packet (little-endian):
#   pkt_type     : uint8  (1 = DATA)
#   src_id       : uint8  (0x00=1, 0x10=1.1, 0x11=1.1.1, 0x12=1.1.2, 0x20=1.2)
#   sender_id    : uint8  (immediate transmitter / relay)
#   dst_id       : uint8  (0x00 = GW)
#   hop_count    : uint8  (1 or 2)
#   run_id       : uint32 (session ID, e.g. 0xf9d980dd)
#   seq          : uint16 (sequence number 1..M)
#   timestamp_ms : uint32 (node uptime ms)
#   temp_c       : float32 (°C)
#   rh_pct       : float32 (%RH)
#   prev_rtt_ms  : uint16 (RTT of previous packet in ms * 10, i.e., 0.1 ms unit)
#   rssi_dbm     : int8   (RSSI in dBm, negative)
#   flags        : uint8  (bit flags / reserved)
# Total = 1+1+1+1+1 + 4+2+4 + 4+4 + 2+1+1 = 27 bytes
DATA_PKT_SIZE = 27
DATA_STRUCT_FMT = "<BBBBBIHIffHbB"
PKT_TYPE_DATA = 1

# Binary 30-byte STOP packet (little-endian):
#   pkt_type     : uint8  (2 = STOP)
#   src_id       : uint8
#   sender_id    : uint8
#   dst_id       : uint8
#   hop_count    : uint8
#   run_id       : uint32
#   last_seq     : uint16
#   timestamp_ms : uint32
#   total_sent_m : uint16 (M)
#   ack_rx_count : uint16 (ACKs received by node)
#   rtt_min_x10  : uint16 (0.1 ms)
#   rtt_avg_x10  : uint16 (0.1 ms)
#   rtt_max_x10  : uint16 (0.1 ms)
#   rssi_avg_dbm : int8
#   rssi_min_dbm : int8
#   rssi_max_dbm : int8
#   flags        : uint8
#   reserved     : uint8
# Total = 1+1+1+1+1 + 4+2+4 + 2+2+2+2+2 + 1+1+1+1+1 = 30 bytes
STOP_PKT_SIZE = 30
STOP_STRUCT_FMT = "<BBBBBIHIHHHHHbbbBB"
PKT_TYPE_STOP = 2

assert struct.calcsize(DATA_STRUCT_FMT) == DATA_PKT_SIZE
assert struct.calcsize(STOP_STRUCT_FMT) == STOP_PKT_SIZE

NODE_META: Dict[str, Dict[str, str]] = {
    "1.1":   {"label": "Relay R (1.1)",  "role": "Relay (1-hop)",  "color": "#F59E0B", "hex": "0x10"},
    "1.1.1": {"label": "Leaf N1 (1.1.1)", "role": "Sensor (2-hop)", "color": "#38BDF8", "hex": "0x11"},
    "1.1.2": {"label": "Leaf N2 (1.1.2)", "role": "Sensor (2-hop)", "color": "#34D399", "hex": "0x12"},
    "1.2":   {"label": "Node N3 (1.2)",   "role": "Sensor (1-hop)", "color": "#C084FC", "hex": "0x20"},
}
EXTRA_COLORS = ["#FB7185", "#A78BFA", "#2DD4BF", "#FACC15"]

TEST_PRESETS = [
    "T3",
    "T6",
    "T4_1node",
    "T4_2node",
    "T4_3node",
    "T5_pos1",
    "T5_pos2",
    "T5_pos3_2hop",
    "T5_pos3_1hop",
    "T3_kbB",
]


def decode_node_addr(val: int) -> str:
    """Decode 1-byte hierarchical address (4-bit branch, 4-bit leaf):
    0x00 -> '1', 0x10 -> '1.1', 0x11 -> '1.1.1', 0x12 -> '1.1.2', 0x20 -> '1.2'.
    """
    val = int(val) & 0xFF
    if val == 0x00:
        return "1"
    branch = (val >> 4) & 0x0F
    leaf = val & 0x0F
    if branch == 0:
        return f"1.{leaf}"
    if leaf == 0:
        return f"1.{branch}"
    return f"1.{branch}.{leaf}"


def encode_node_addr(addr: str) -> int:
    """Encode '1.x.y' string into 1-byte address."""
    parts = [int(p) for p in addr.strip().split(".") if p.isdigit()]
    if len(parts) <= 1:
        return 0x00
    if len(parts) == 2:
        return ((parts[1] & 0x0F) << 4)
    return ((parts[1] & 0x0F) << 4) | (parts[2] & 0x0F)


def normalize_addr(raw: Any) -> Tuple[str, str]:
    """Return (logical_addr, hex_str) from int, '0x11', or '1.1.1'."""
    if isinstance(raw, int):
        return decode_node_addr(raw), f"0x{raw & 0xFF:02X}"
    s = str(raw).strip()
    if s.lower().startswith("0x"):
        v = int(s, 16)
        return decode_node_addr(v), f"0x{v & 0xFF:02X}"
    if "." in s:
        v = encode_node_addr(s)
        return s, f"0x{v:02X}"
    if s.isdigit():
        v = int(s)
        return decode_node_addr(v), f"0x{v & 0xFF:02X}"
    return s, "0x00"


# ==============================================================================
# 3. PACKET PARSER (BINARY 27B/30B + JSON + KEY=VALUE TEXT FALLBACK)
# ==============================================================================
def parse_udp_payload(data: bytes) -> Optional[Dict[str, Any]]:
    """Parse incoming UDP bytes into a normalized dict."""
    if not data:
        return None

    # A. Binary 27-byte DATA packet
    if len(data) == DATA_PKT_SIZE and data[0] == PKT_TYPE_DATA:
        (
            pkt_type, src_id, sender_id, dst_id, hop_count,
            run_id, seq, ts_ms, temp_c, rh_pct, prev_rtt_x10, rssi_dbm, flags
        ) = struct.unpack(DATA_STRUCT_FMT, data)
        src_addr, src_hex = normalize_addr(src_id)
        sender_addr, sender_hex = normalize_addr(sender_id)
        dst_addr, _ = normalize_addr(dst_id)
        return {
            "pkt_type": "DATA",
            "src_addr": src_addr,
            "src_hex": src_hex,
            "sender_addr": sender_addr,
            "sender_hex": sender_hex,
            "dst_addr": dst_addr,
            "hop_count": int(hop_count),
            "run_id": f"{run_id:08x}",
            "seq": int(seq),
            "node_ts_ms": int(ts_ms),
            "temp_c": round(float(temp_c), 2),
            "rh_pct": round(float(rh_pct), 2),
            "prev_rtt_ms": round(float(prev_rtt_x10) / 10.0, 2),
            "rssi_dbm": int(rssi_dbm),
            "flags": int(flags),
        }

    # B. Binary 30-byte STOP packet
    if len(data) == STOP_PKT_SIZE and data[0] == PKT_TYPE_STOP:
        (
            pkt_type, src_id, sender_id, dst_id, hop_count,
            run_id, last_seq, ts_ms, total_sent_m, ack_rx_count,
            rtt_min_x10, rtt_avg_x10, rtt_max_x10,
            rssi_avg, rssi_min, rssi_max, flags, _reserved
        ) = struct.unpack(STOP_STRUCT_FMT, data)
        src_addr, src_hex = normalize_addr(src_id)
        sender_addr, sender_hex = normalize_addr(sender_id)
        dst_addr, _ = normalize_addr(dst_id)
        return {
            "pkt_type": "STOP",
            "src_addr": src_addr,
            "src_hex": src_hex,
            "sender_addr": sender_addr,
            "sender_hex": sender_hex,
            "dst_addr": dst_addr,
            "hop_count": int(hop_count),
            "run_id": f"{run_id:08x}",
            "seq": int(last_seq),
            "node_ts_ms": int(ts_ms),
            "total_sent_m": int(total_sent_m),
            "ack_rx_count": int(ack_rx_count),
            "rtt_min_ms": round(float(rtt_min_x10) / 10.0, 2),
            "rtt_avg_ms": round(float(rtt_avg_x10) / 10.0, 2),
            "rtt_max_ms": round(float(rtt_max_x10) / 10.0, 2),
            "rssi_avg_dbm": int(rssi_avg),
            "rssi_min_dbm": int(rssi_min),
            "rssi_max_dbm": int(rssi_max),
            "flags": int(flags),
        }

    # C. Try UTF-8 JSON or Key=Value text mirror from Gateway
    try:
        text = data.decode("utf-8", errors="strict").strip()
    except UnicodeDecodeError:
        return None

    if text.startswith("{") and text.endswith("}"):
        try:
            obj = json.loads(text)
            src_addr, src_hex = normalize_addr(obj.get("src", obj.get("src_addr", obj.get("node_id", "1.1.1"))))
            sender_addr, sender_hex = normalize_addr(obj.get("sender", obj.get("sender_addr", src_addr)))
            dst_addr, _ = normalize_addr(obj.get("dst", obj.get("dst_addr", "1")))
            pkt_type = str(obj.get("pkt_type", obj.get("type", "DATA"))).upper()
            res = {
                "pkt_type": pkt_type,
                "src_addr": src_addr,
                "src_hex": src_hex,
                "sender_addr": sender_addr,
                "sender_hex": sender_hex,
                "dst_addr": dst_addr,
                "hop_count": int(obj.get("hop", obj.get("hop_count", 2 if src_addr.count(".") == 2 else 1))),
                "run_id": str(obj.get("run", obj.get("run_id", "00000000"))),
                "seq": int(obj.get("seq", 0)),
                "node_ts_ms": int(obj.get("ts_ms", obj.get("timestamp", 0))),
            }
            if pkt_type == "STOP":
                res.update({
                    "total_sent_m": int(obj.get("M", obj.get("total_sent_m", DEFAULT_EXPECTED_M))),
                    "ack_rx_count": int(obj.get("ack_rx", obj.get("ack_rx_count", 0))),
                    "rtt_min_ms": float(obj.get("rtt_min_ms", 0.0)),
                    "rtt_avg_ms": float(obj.get("rtt_avg_ms", obj.get("rtt_ms", 0.0))),
                    "rtt_max_ms": float(obj.get("rtt_max_ms", 0.0)),
                    "rssi_avg_dbm": float(obj.get("rssi_avg", obj.get("rssi_dbm", -65))),
                })
            else:
                res.update({
                    "temp_c": round(float(obj.get("temp_c", obj.get("T", obj.get("temp", 0.0)))), 2),
                    "rh_pct": round(float(obj.get("rh_pct", obj.get("RH", obj.get("humidity", 0.0)))), 2),
                    "prev_rtt_ms": round(float(obj.get("prev_rtt_ms", obj.get("rtt_ms", 0.0))), 2),
                    "rssi_dbm": float(obj.get("rssi_dbm", obj.get("rssi", -65))),
                })
            return res
        except Exception:
            return None

    # D. Key=Value text line (e.g. "src=1.1.1 sender=1.1 hop=2 run=abcd seq=5 T=26.5 RH=68.2 rssi=-62 rtt=14.2")
    kv = dict(re.findall(r"([A-Za-z_]+)=([^\s|,;]+)", text))
    if kv and ("T" in kv or "temp_c" in kv or "M" in kv or "GW_SUMMARY" in text):
        pkt_type = "STOP" if ("GW_SUMMARY" in text or kv.get("type", "").upper() == "STOP") else "DATA"
        src_addr, src_hex = normalize_addr(kv.get("src", kv.get("node", "1.1.1")))
        sender_addr, sender_hex = normalize_addr(kv.get("sender", src_addr))
        dst_addr, _ = normalize_addr(kv.get("dst", "1"))
        res = {
            "pkt_type": pkt_type,
            "src_addr": src_addr,
            "src_hex": src_hex,
            "sender_addr": sender_addr,
            "sender_hex": sender_hex,
            "dst_addr": dst_addr,
            "hop_count": int(float(kv.get("hop", 2 if src_addr.count(".") == 2 else 1))),
            "run_id": kv.get("run", "00000000"),
            "seq": int(float(kv.get("seq", 0))),
            "node_ts_ms": int(float(kv.get("ts", 0))),
        }
        if pkt_type == "STOP":
            res.update({
                "total_sent_m": int(float(kv.get("M", DEFAULT_EXPECTED_M))),
                "ack_rx_count": int(float(kv.get("ack", kv.get("count_rx", 0)))),
                "rtt_avg_ms": float(kv.get("rtt", kv.get("rtt_avg", 0.0))),
                "rssi_avg_dbm": float(kv.get("rssi", kv.get("rssi_avg", -65))),
            })
        else:
            rtt_val = float(kv.get("rtt", kv.get("prev_rtt_ms", 0.0)))
            if "rtt_us" in kv:
                rtt_val = float(kv["rtt_us"]) / 1000.0
            res.update({
                "temp_c": round(float(kv.get("T", kv.get("temp_c", 0.0))), 2),
                "rh_pct": round(float(kv.get("RH", kv.get("rh_pct", 0.0))), 2),
                "prev_rtt_ms": round(rtt_val, 2),
                "rssi_dbm": float(kv.get("rssi", kv.get("rssi_dbm", -65))),
            })
        return res

    return None


# ==============================================================================
# 4. APPLICATION STATE & CSV LOGGER
# ==============================================================================
CSV_HEADERS = [
    "timestamp", "elapsed_s", "session", "pkt_type", "run_id",
    "src_addr", "src_hex", "sender_addr", "sender_hex", "dst_addr",
    "hop_count", "seq", "temp_c", "rh_pct", "rssi_dbm", "prev_rtt_ms",
    "is_dup", "expected_m", "rx_count", "pdr_pct", "plr_pct",
]


class NodeState:
    def __init__(self, addr: str, color: str, expected_m: int):
        meta = NODE_META.get(addr, {})
        self.addr = addr
        self.hex = meta.get("hex", f"0x{encode_node_addr(addr):02X}")
        self.label = meta.get("label", f"Node ({addr})")
        self.role = meta.get("role", "Sensor (2-hop)" if addr.count(".") == 2 else "Relay/1-hop")
        self.color = meta.get("color", color)
        self.expected_m = expected_m

        self.rx_unique: int = 0
        self.dup_count: int = 0
        self.gap_count: int = 0
        self.seen_seqs: set = set()
        self.min_seq: Optional[int] = None
        self.max_seq: int = 0
        self.run_id: str = ""
        self.sender_addr: str = ""
        self.hop_count: int = 0

        self.last_temp: Optional[float] = None
        self.last_rh: Optional[float] = None
        self.last_rssi: Optional[float] = None
        self.last_rtt: Optional[float] = None
        self.min_temp: Optional[float] = None
        self.max_temp: Optional[float] = None
        self.min_rh: Optional[float] = None
        self.max_rh: Optional[float] = None

        self.rssi_vals: List[float] = []
        self.rtt_vals: List[float] = []

        self.first_seen_ts: Optional[float] = None
        self.last_seen_ts: Optional[float] = None
        self.is_offline: bool = False
        self.offline_since_ts: Optional[float] = None
        self.last_detect_s: Optional[float] = None
        self.last_recover_s: Optional[float] = None

        self.history: deque = deque(maxlen=MAX_CHART_POINTS)
        self.stop_summary: Optional[Dict[str, Any]] = None

    def denom_m(self) -> int:
        if self.stop_summary and self.stop_summary.get("total_sent_m", 0) > 0:
            return int(self.stop_summary["total_sent_m"])
        if self.max_seq > 0:
            return max(self.max_seq, self.rx_unique)
        return max(self.expected_m, 1)

    def pdr_pct(self) -> float:
        m = self.denom_m()
        if m <= 0:
            return 0.0
        return round(min(100.0, (self.rx_unique / m) * 100.0), 2)

    def plr_pct(self) -> float:
        return round(max(0.0, 100.0 - self.pdr_pct()), 2)

    def avg_rssi(self) -> Optional[float]:
        return round(sum(self.rssi_vals) / len(self.rssi_vals), 2) if self.rssi_vals else None

    def avg_rtt(self) -> Optional[float]:
        valid = [v for v in self.rtt_vals if v > 0]
        return round(sum(valid) / len(valid), 2) if valid else None

    def to_dict(self, now_ts: float, offline_s: float) -> Dict[str, Any]:
        last_seen_age = round(now_ts - self.last_seen_ts, 1) if self.last_seen_ts else None
        status = "WAITING"
        if self.last_seen_ts is not None:
            status = "OFFLINE" if last_seen_age >= offline_s else "ONLINE"

        alerts = []
        if status == "OFFLINE":
            alerts.append(f"MẤT KẾT NỐI ({last_seen_age:.1f}s ≥ {offline_s:.0f}s)")
        if self.last_temp is not None:
            if self.last_temp > THRESHOLDS["temp_high"]:
                alerts.append(f"NHIỆT ĐỘ CAO ({self.last_temp:.1f}°C)")
            elif self.last_temp < THRESHOLDS["temp_low"]:
                alerts.append(f"NHIỆT ĐỘ THẤP ({self.last_temp:.1f}°C)")
        if self.last_rh is not None:
            if self.last_rh > THRESHOLDS["rh_high"]:
                alerts.append(f"ĐỘ ẨM CAO ({self.last_rh:.1f}%)")
            elif self.last_rh < THRESHOLDS["rh_low"]:
                alerts.append(f"ĐỘ ẨM THẤP ({self.last_rh:.1f}%)")
        if self.last_rssi is not None and self.last_rssi < THRESHOLDS["rssi_low"]:
            alerts.append(f"RSSI YẾU ({self.last_rssi:.0f} dBm)")

        return {
            "addr": self.addr,
            "hex": self.hex,
            "label": self.label,
            "role": self.role,
            "color": self.color,
            "status": status,
            "alerts": alerts,
            "run_id": self.run_id,
            "sender_addr": self.sender_addr,
            "hop_count": self.hop_count,
            "rx_unique": self.rx_unique,
            "dup_count": self.dup_count,
            "gap_count": self.gap_count,
            "max_seq": self.max_seq,
            "expected_m": self.denom_m(),
            "pdr_pct": self.pdr_pct(),
            "plr_pct": self.plr_pct(),
            "last_temp": self.last_temp,
            "min_temp": self.min_temp,
            "max_temp": self.max_temp,
            "last_rh": self.last_rh,
            "min_rh": self.min_rh,
            "max_rh": self.max_rh,
            "last_rssi": self.last_rssi,
            "avg_rssi": self.avg_rssi(),
            "last_rtt": self.last_rtt,
            "avg_rtt": self.avg_rtt(),
            "last_seen_age_s": last_seen_age,
            "last_detect_s": self.last_detect_s,
            "last_recover_s": self.last_recover_s,
            "history": list(self.history),
            "stop_summary": self.stop_summary,
        }


class DashboardStore:
    def __init__(self, data_dir: str, offline_s: float, expected_m: int, udp_port: int, simulate: bool):
        self.lock = threading.RLock()
        self.data_dir = os.path.abspath(data_dir)
        os.makedirs(self.data_dir, exist_ok=True)

        self.offline_s = offline_s
        self.expected_m = expected_m
        self.udp_port = udp_port
        self.simulate = simulate
        self.sim_relay_cut = False
        self.sim_fault_start_ts: Optional[float] = None
        self.sim_fault_restore_ts: Optional[float] = None

        self.session_name = "T3"
        self.session_start_ts = time.time()
        self.nodes: Dict[str, NodeState] = {}
        self.recent_packets: deque = deque(maxlen=MAX_RECENT_PACKETS)
        self.events: deque = deque(maxlen=100)
        self.total_udp_rx = 0
        self.unknown_udp_rx = 0

        self._init_default_nodes()
        self._csv_path = ""
        self._events_csv_path = ""
        self._prepare_csv_files()

    def _init_default_nodes(self) -> None:
        self.nodes = {}
        for addr in ["1.1", "1.1.1", "1.1.2"]:
            self.nodes[addr] = NodeState(addr, NODE_META[addr]["color"], self.expected_m)

    def _sanitize_session(self, name: str) -> str:
        clean = re.sub(r"[^A-Za-z0-9_\-.]", "_", name.strip())
        return clean or f"session_{dt.datetime.now().strftime('%H%M%S')}"

    def _prepare_csv_files(self) -> None:
        self._csv_path = os.path.join(self.data_dir, f"{self.session_name}.csv")
        self._events_csv_path = os.path.join(self.data_dir, f"{self.session_name}_events.csv")
        if not os.path.exists(self._csv_path):
            with open(self._csv_path, "w", newline="", encoding="utf-8-sig") as f:
                csv.writer(f).writerow(CSV_HEADERS)
        if not os.path.exists(self._events_csv_path):
            with open(self._events_csv_path, "w", newline="", encoding="utf-8-sig") as f:
                csv.writer(f).writerow(["timestamp", "elapsed_s", "session", "level", "node", "message"])

    def start_new_session(self, name: str, expected_m: Optional[int] = None, overwrite: bool = True) -> str:
        with self.lock:
            self.session_name = self._sanitize_session(name)
            if expected_m and expected_m > 0:
                self.expected_m = int(expected_m)
            self.session_start_ts = time.time()
            self.recent_packets.clear()
            self.events.clear()
            self.total_udp_rx = 0
            self.unknown_udp_rx = 0
            self._init_default_nodes()
            self._csv_path = os.path.join(self.data_dir, f"{self.session_name}.csv")
            self._events_csv_path = os.path.join(self.data_dir, f"{self.session_name}_events.csv")
            if overwrite:
                with open(self._csv_path, "w", newline="", encoding="utf-8-sig") as f:
                    csv.writer(f).writerow(CSV_HEADERS)
                with open(self._events_csv_path, "w", newline="", encoding="utf-8-sig") as f:
                    csv.writer(f).writerow(["timestamp", "elapsed_s", "session", "level", "node", "message"])
            else:
                self._prepare_csv_files()
            self._log_event("INFO", "SYS", f"Bắt đầu phiên đo '{self.session_name}' (M={self.expected_m}, NODE_OFFLINE_S={self.offline_s}s)")
            return self._csv_path

    def _log_event(self, level: str, node: str, message: str) -> None:
        now = time.time()
        ts_str = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]
        elapsed = round(now - self.session_start_ts, 2)
        ev = {"ts": ts_str, "elapsed_s": elapsed, "level": level, "node": node, "message": message}
        self.events.appendleft(ev)
        try:
            with open(self._events_csv_path, "a", newline="", encoding="utf-8-sig") as f:
                csv.writer(f).writerow([ts_str, elapsed, self.session_name, level, node, message])
        except OSError:
            pass

    def _get_or_create_node(self, addr: str) -> NodeState:
        if addr not in self.nodes:
            idx = len(self.nodes) % len(EXTRA_COLORS)
            color = NODE_META.get(addr, {}).get("color", EXTRA_COLORS[idx])
            self.nodes[addr] = NodeState(addr, color, self.expected_m)
        return self.nodes[addr]

    def ingest_packet(self, pkt: Dict[str, Any], peer_ip: str = "") -> None:
        with self.lock:
            now = time.time()
            ts_str = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]
            time_hms = dt.datetime.now().strftime("%H:%M:%S")
            elapsed = round(now - self.session_start_ts, 2)
            self.total_udp_rx += 1

            addr = pkt["src_addr"]
            node = self._get_or_create_node(addr)

            # Check recovery from OFFLINE (T6)
            if node.is_offline:
                outage_s = round(now - (node.offline_since_ts or now), 2)
                recover_s = outage_s
                if self.sim_fault_restore_ts is not None:
                    recover_s = round(now - self.sim_fault_restore_ts, 2)
                node.is_offline = False
                node.offline_since_ts = None
                node.last_recover_s = recover_s
                self._log_event(
                    "RECOVERY", addr,
                    f"Nút {addr} KHÔI PHỤC ONLINE (nhận lại gói seq={pkt.get('seq')}; thời gian phục hồi/gián đoạn: {recover_s:.1f}s)"
                )

            if node.first_seen_ts is None:
                node.first_seen_ts = now
            node.last_seen_ts = now
            node.sender_addr = pkt.get("sender_addr", node.sender_addr)
            node.hop_count = pkt.get("hop_count", node.hop_count)
            node.run_id = pkt.get("run_id", node.run_id)

            is_dup = 0
            if pkt["pkt_type"] == "STOP":
                m_val = int(pkt.get("total_sent_m", self.expected_m))
                node.stop_summary = {
                    "ts": ts_str,
                    "run_id": pkt.get("run_id", ""),
                    "total_sent_m": m_val,
                    "count_rx": node.rx_unique,
                    "ack_rx_count": pkt.get("ack_rx_count", 0),
                    "pdr_pct": round(min(100.0, (node.rx_unique / max(m_val, 1)) * 100.0), 2),
                    "plr_pct": round(max(0.0, 100.0 - min(100.0, (node.rx_unique / max(m_val, 1)) * 100.0)), 2),
                    "rtt_min_ms": pkt.get("rtt_min_ms", 0.0),
                    "rtt_avg_ms": pkt.get("rtt_avg_ms", node.avg_rtt() or 0.0),
                    "rtt_max_ms": pkt.get("rtt_max_ms", 0.0),
                    "rssi_avg_dbm": pkt.get("rssi_avg_dbm", node.avg_rssi() or 0.0),
                }
                self._log_event(
                    "SUMMARY", addr,
                    f"GW_SUMMARY {addr}: M={m_val}, RX={node.rx_unique}, PDR={node.stop_summary['pdr_pct']}%, "
                    f"PLR={node.stop_summary['plr_pct']}%, RTT_avg={node.stop_summary['rtt_avg_ms']}ms, RSSI_avg={node.stop_summary['rssi_avg_dbm']}dBm"
                )
            else:
                seq = int(pkt.get("seq", 0))
                if seq in node.seen_seqs:
                    node.dup_count += 1
                    is_dup = 1
                else:
                    if node.max_seq > 0 and seq > node.max_seq + 1:
                        node.gap_count += (seq - node.max_seq - 1)
                    node.seen_seqs.add(seq)
                    node.rx_unique += 1
                    if node.min_seq is None or seq < node.min_seq:
                        node.min_seq = seq
                    if seq > node.max_seq:
                        node.max_seq = seq

                t_c = pkt.get("temp_c")
                rh = pkt.get("rh_pct")
                rssi = pkt.get("rssi_dbm")
                rtt = pkt.get("prev_rtt_ms")

                if t_c is not None:
                    node.last_temp = float(t_c)
                    node.min_temp = node.last_temp if node.min_temp is None else min(node.min_temp, node.last_temp)
                    node.max_temp = node.last_temp if node.max_temp is None else max(node.max_temp, node.last_temp)
                if rh is not None:
                    node.last_rh = float(rh)
                    node.min_rh = node.last_rh if node.min_rh is None else min(node.min_rh, node.last_rh)
                    node.max_rh = node.last_rh if node.max_rh is None else max(node.max_rh, node.last_rh)
                if rssi is not None:
                    node.last_rssi = float(rssi)
                    node.rssi_vals.append(float(rssi))
                if rtt is not None:
                    node.last_rtt = float(rtt)
                    if float(rtt) > 0:
                        node.rtt_vals.append(float(rtt))

                node.history.append({
                    "t": time_hms,
                    "ts": round(elapsed, 1),
                    "seq": seq,
                    "temp_c": node.last_temp,
                    "rh_pct": node.last_rh,
                    "rssi_dbm": node.last_rssi,
                    "rtt_ms": node.last_rtt,
                })

            row = {
                "timestamp": ts_str,
                "elapsed_s": elapsed,
                "session": self.session_name,
                "pkt_type": pkt["pkt_type"],
                "run_id": pkt.get("run_id", ""),
                "src_addr": addr,
                "src_hex": pkt.get("src_hex", node.hex),
                "sender_addr": pkt.get("sender_addr", ""),
                "sender_hex": pkt.get("sender_hex", ""),
                "dst_addr": pkt.get("dst_addr", "1"),
                "hop_count": pkt.get("hop_count", 0),
                "seq": pkt.get("seq", 0),
                "temp_c": pkt.get("temp_c", ""),
                "rh_pct": pkt.get("rh_pct", ""),
                "rssi_dbm": pkt.get("rssi_dbm", pkt.get("rssi_avg_dbm", "")),
                "prev_rtt_ms": pkt.get("prev_rtt_ms", pkt.get("rtt_avg_ms", "")),
                "is_dup": is_dup,
                "expected_m": node.denom_m(),
                "rx_count": node.rx_unique,
                "pdr_pct": node.pdr_pct(),
                "plr_pct": node.plr_pct(),
            }
            self.recent_packets.appendleft(row)

            try:
                with open(self._csv_path, "a", newline="", encoding="utf-8-sig") as f:
                    csv.writer(f).writerow([row[h] for h in CSV_HEADERS])
            except OSError:
                pass

    def check_offline_watchdog(self) -> None:
        """Called every 0.5s by watchdog thread to fire T6 OFFLINE alerts at exact NODE_OFFLINE_S."""
        with self.lock:
            now = time.time()
            for addr, node in self.nodes.items():
                if node.last_seen_ts is None:
                    continue
                age = now - node.last_seen_ts
                if not node.is_offline and age >= self.offline_s:
                    node.is_offline = True
                    node.offline_since_ts = now
                    detect_s = round(age, 2)
                    if self.sim_fault_start_ts is not None:
                        detect_s = round(now - self.sim_fault_start_ts, 2)
                    node.last_detect_s = detect_s
                    self._log_event(
                        "OFFLINE", addr,
                        f"CẢNH BÁO ĐỎ: Nút {addr} mất tín hiệu {age:.1f}s (≥ {self.offline_s:.0f}s) — đạt chuẩn FR-05 (< 30s)!"
                    )

    def toggle_sim_relay_cut(self) -> bool:
        with self.lock:
            self.sim_relay_cut = not self.sim_relay_cut
            if self.sim_relay_cut:
                self.sim_fault_start_ts = time.time()
                self.sim_fault_restore_ts = None
                self._log_event("WARN", "1.1", "[SIM T6] Đã NGẮT nguồn Relay 1.1 — chờ cảnh báo OFFLINE (< 30s)...")
            else:
                self.sim_fault_restore_ts = time.time()
                self._log_event("INFO", "1.1", "[SIM T6] Đã CẮM LẠI nguồn Relay 1.1 — chờ khôi phục tuyến 2-hop...")
            return self.sim_relay_cut

    def snapshot(self) -> Dict[str, Any]:
        with self.lock:
            now = time.time()
            ordered_keys = sorted(self.nodes.keys(), key=lambda k: (k.count("."), k))
            nodes_out = [self.nodes[k].to_dict(now, self.offline_s) for k in ordered_keys]
            offline_nodes = [n["addr"] for n in nodes_out if n["status"] == "OFFLINE"]
            return {
                "server_time": dt.datetime.now().strftime("%H:%M:%S"),
                "session": self.session_name,
                "csv_file": os.path.basename(self._csv_path),
                "csv_path": self._csv_path,
                "udp_port": self.udp_port,
                "offline_s": self.offline_s,
                "expected_m": self.expected_m,
                "simulate": self.simulate,
                "sim_relay_cut": self.sim_relay_cut,
                "total_udp_rx": self.total_udp_rx,
                "unknown_udp_rx": self.unknown_udp_rx,
                "offline_nodes": offline_nodes,
                "thresholds": THRESHOLDS,
                "presets": TEST_PRESETS,
                "nodes": nodes_out,
                "recent_packets": list(self.recent_packets)[:30],
                "events": list(self.events)[:25],
            }

    def read_csv_bytes(self) -> Tuple[str, bytes]:
        with self.lock:
            fname = os.path.basename(self._csv_path)
            if os.path.exists(self._csv_path):
                with open(self._csv_path, "rb") as f:
                    return fname, f.read()
            return fname, (",".join(CSV_HEADERS) + "\n").encode("utf-8-sig")


# ==============================================================================
# 5. BACKGROUND THREADS (UDP LISTENER, WATCHDOG, OPTIONAL SIMULATOR)
# ==============================================================================
def udp_listener_loop(store: DashboardStore, host: str, port: int) -> None:
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind((host, port))
    print(f"[UDP] Listening on {host}:{port} (27B DATA / 30B STOP / JSON / key=value)")
    while True:
        try:
            data, addr = sock.recvfrom(2048)
            pkt = parse_udp_payload(data)
            if pkt is not None:
                store.ingest_packet(pkt, peer_ip=addr[0])
            else:
                with store.lock:
                    store.unknown_udp_rx += 1
                hex_preview = " ".join(f"{b:02X}" for b in data[:32])
                print(f"[UDP][WARN] Unrecognized {len(data)}B packet from {addr}: {hex_preview}")
        except Exception as exc:
            print(f"[UDP][ERR] {exc}")
            time.sleep(0.2)


def watchdog_loop(store: DashboardStore) -> None:
    while True:
        store.check_offline_watchdog()
        time.sleep(0.5)


def simulator_loop(store: DashboardStore, target_port: int) -> None:
    """Sends realistic binary 27B DATA & 30B STOP packets over local UDP."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    run_id = 0xEE455204
    seq_map = {"1.1": 0, "1.1.1": 0, "1.1.2": 0}
    base_temp = {"1.1": 27.4, "1.1.1": 25.8, "1.1.2": 26.5}
    base_rh = {"1.1": 64.0, "1.1.1": 68.5, "1.1.2": 66.2}
    base_rssi = {"1.1": -56, "1.1.1": -65, "1.1.2": -69}
    base_rtt = {"1.1": 9.5, "1.1.1": 18.2, "1.1.2": 20.6}
    t0 = time.time()

    print(f"[SIM] Sending simulated 27B DATA packets every {SAMPLE_PERIOD_S}s to 127.0.0.1:{target_port}")
    time.sleep(0.8)
    while True:
        if not store.sim_relay_cut:
            elapsed = time.time() - t0
            for addr, src_b, sender_b, hop in [
                ("1.1",   0x10, 0x10, 1),
                ("1.1.1", 0x11, 0x10, 2),
                ("1.1.2", 0x12, 0x10, 2),
            ]:
                seq_map[addr] += 1
                seq = seq_map[addr]
                # Small realistic 2% drop on 2-hop leaves
                if hop == 2 and random.random() < 0.02:
                    continue
                temp = base_temp[addr] + 0.6 * math.sin(elapsed / 25.0) + random.uniform(-0.12, 0.12)
                rh = base_rh[addr] + 1.5 * math.cos(elapsed / 30.0) + random.uniform(-0.35, 0.35)
                rssi = int(base_rssi[addr] + random.randint(-3, 3))
                rtt = max(3.0, base_rtt[addr] + random.uniform(-2.5, 4.0))
                payload = struct.pack(
                    DATA_STRUCT_FMT,
                    PKT_TYPE_DATA, src_b, sender_b, 0x00, hop,
                    run_id, seq, int(elapsed * 1000),
                    float(temp), float(rh), int(rtt * 10), rssi, 0
                )
                sock.sendto(payload, ("127.0.0.1", target_port))

                if seq % store.expected_m == 0:
                    stop_pkt = struct.pack(
                        STOP_STRUCT_FMT,
                        PKT_TYPE_STOP, src_b, sender_b, 0x00, hop,
                        run_id, seq, int(elapsed * 1000),
                        store.expected_m, seq,
                        int((base_rtt[addr] - 2.0) * 10),
                        int(base_rtt[addr] * 10),
                        int((base_rtt[addr] + 6.0) * 10),
                        base_rssi[addr], base_rssi[addr] - 4, base_rssi[addr] + 3,
                        0, 0
                    )
                    sock.sendto(stop_pkt, ("127.0.0.1", target_port))
        time.sleep(SAMPLE_PERIOD_S)


# ==============================================================================
# 6. SELF-CONTAINED OFFLINE HTML/CSS/JS DASHBOARD UI (ZERO CDN)
# ==============================================================================
INDEX_HTML = r"""<!DOCTYPE html>
<html lang="vi">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>WSN SHT3x Multi-Node Dashboard — Nhóm 04 (EE4552)</title>
<style>
  :root {
    --bg: #0b1120;
    --card: #111827;
    --card-border: #1f2937;
    --text: #f1f5f9;
    --muted: #94a3b8;
    --accent: #3b82f6;
    --green: #10b981;
    --red: #ef4444;
    --amber: #f59e0b;
    --cyan: #38bdf8;
  }
  * { box-sizing: border-box; margin: 0; padding: 0; }
  body {
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif;
    background: var(--bg);
    color: var(--text);
    padding: 16px 20px 28px;
    line-height: 1.4;
  }
  .container { max-width: 1440px; margin: 0 auto; }

  /* Header */
  .topbar {
    display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center;
    gap: 12px; margin-bottom: 14px;
  }
  .brand h1 { font-size: 22px; font-weight: 700; letter-spacing: -0.2px; }
  .brand .sub { font-size: 12.5px; color: var(--muted); margin-top: 2px; }
  .top-actions { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; }
  .pill {
    display: inline-flex; align-items: center; gap: 6px;
    padding: 6px 12px; border-radius: 999px; font-size: 12px; font-weight: 700;
    background: rgba(16, 185, 129, 0.14); color: #34d399; border: 1px solid rgba(16, 185, 129, 0.35);
  }
  .pill .dot { width: 8px; height: 8px; border-radius: 50%; background: #10b981; animation: pulse 1.6s infinite; }
  .pill.warn { background: rgba(239, 68, 68, 0.18); color: #f87171; border-color: rgba(239, 68, 68, 0.5); }
  .pill.warn .dot { background: #ef4444; }
  @keyframes pulse { 0%,100% { opacity: 1; } 50% { opacity: 0.35; } }

  .btn {
    border: none; border-radius: 8px; padding: 8px 14px; font-size: 12.5px; font-weight: 600;
    cursor: pointer; transition: opacity 0.15s, transform 0.08s; text-decoration: none;
    display: inline-flex; align-items: center; gap: 6px;
  }
  .btn:hover { opacity: 0.9; }
  .btn:active { transform: scale(0.98); }
  .btn-primary { background: #2563eb; color: #fff; }
  .btn-success { background: #059669; color: #fff; }
  .btn-danger  { background: #dc2626; color: #fff; }
  .btn-amber   { background: #d97706; color: #fff; }
  .btn-ghost   { background: #1e293b; color: #e2e8f0; border: 1px solid #334155; }

  /* Alert Banner for T6 OFFLINE */
  #alertBanner {
    display: none;
    background: linear-gradient(90deg, #991b1b, #dc2626);
    border: 2px solid #fca5a5;
    border-radius: 12px;
    padding: 12px 18px;
    margin-bottom: 14px;
    align-items: center;
    justify-content: space-between;
    animation: flashBorder 1.1s infinite;
  }
  #alertBanner.show { display: flex; }
  @keyframes flashBorder {
    0%, 100% { box-shadow: 0 0 0 0 rgba(239,68,68,0.65); }
    50% { box-shadow: 0 0 22px 4px rgba(239,68,68,0.85); }
  }
  .alert-title { font-size: 16px; font-weight: 800; color: #fff; }
  .alert-sub { font-size: 12.5px; color: #fee2e2; margin-top: 2px; }

  /* Session Control Bar */
  .session-bar {
    background: var(--card); border: 1px solid var(--card-border); border-radius: 12px;
    padding: 10px 14px; margin-bottom: 14px;
    display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 10px;
  }
  .session-group { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; }
  .session-group label { font-size: 12px; color: var(--muted); font-weight: 600; }
  select, input[type="text"], input[type="number"] {
    background: #0f172a; color: #f8fafc; border: 1px solid #334155; border-radius: 7px;
    padding: 6px 10px; font-size: 12.5px; outline: none;
  }
  select:focus, input:focus { border-color: #3b82f6; }

  /* Node Cards Grid */
  .nodes-grid {
    display: grid; grid-template-columns: repeat(auto-fit, minmax(320px, 1fr));
    gap: 14px; margin-bottom: 14px;
  }
  .node-card {
    background: var(--card); border: 1px solid var(--card-border); border-radius: 12px;
    padding: 14px 16px; position: relative; transition: border-color 0.2s, box-shadow 0.2s;
  }
  .node-card.offline {
    border: 2px solid #ef4444;
    background: linear-gradient(180deg, rgba(127,29,29,0.36), #111827 75%);
    box-shadow: 0 0 18px rgba(239, 68, 68, 0.35);
  }
  .node-head { display: flex; justify-content: space-between; align-items: center; margin-bottom: 10px; }
  .node-title { display: flex; align-items: center; gap: 8px; font-weight: 700; font-size: 15px; }
  .swatch { width: 11px; height: 11px; border-radius: 50%; display: inline-block; }
  .badge {
    padding: 3px 9px; border-radius: 999px; font-size: 11px; font-weight: 800; letter-spacing: 0.3px;
  }
  .badge-online  { background: rgba(16,185,129,0.18); color: #34d399; border: 1px solid rgba(16,185,129,0.4); }
  .badge-offline { background: #dc2626; color: #fff; border: 1px solid #fca5a5; }
  .badge-wait    { background: rgba(148,163,184,0.18); color: #cbd5e1; border: 1px solid #475569; }

  .metrics-main { display: flex; gap: 18px; align-items: baseline; margin-bottom: 10px; }
  .big-val { font-size: 28px; font-weight: 800; font-variant-numeric: tabular-nums; }
  .big-val.temp { color: #fb7185; }
  .big-val.rh   { color: #38bdf8; }
  .big-unit { font-size: 13px; color: var(--muted); font-weight: 600; margin-left: 2px; }

  .stats-row {
    display: grid; grid-template-columns: repeat(4, 1fr); gap: 6px;
    background: #0b1220; border: 1px solid #1e293b; border-radius: 8px; padding: 8px;
    font-size: 11.5px;
  }
  .stat-cell .k { color: var(--muted); font-size: 10.5px; }
  .stat-cell .v { font-weight: 700; font-variant-numeric: tabular-nums; margin-top: 1px; }
  .node-foot {
    display: flex; justify-content: space-between; align-items: center;
    margin-top: 8px; font-size: 11.5px; color: var(--muted);
  }
  .node-alert-line {
    margin-top: 6px; font-size: 11.5px; font-weight: 700; color: #fca5a5;
    background: rgba(220,38,38,0.22); border-radius: 6px; padding: 4px 8px;
  }

  /* Charts Grid */
  .charts-grid {
    display: grid; grid-template-columns: repeat(2, 1fr); gap: 14px; margin-bottom: 14px;
  }
  @media (max-width: 960px) { .charts-grid { grid-template-columns: 1fr; } }
  .panel {
    background: var(--card); border: 1px solid var(--card-border); border-radius: 12px;
    padding: 14px 16px;
  }
  .panel-head {
    display: flex; justify-content: space-between; align-items: center; margin-bottom: 10px;
  }
  .panel-title { font-size: 13px; font-weight: 700; letter-spacing: 0.4px; color: #cbd5e1; text-transform: uppercase; }
  .legend { display: flex; flex-wrap: wrap; gap: 12px; font-size: 11.5px; color: #cbd5e1; }
  .legend-item { display: inline-flex; align-items: center; gap: 5px; }
  canvas.chart { width: 100%; height: 245px; display: block; }
  canvas.chart-sm { width: 100%; height: 185px; display: block; }

  /* Bottom Grid: Recent Packets + Events / Summary */
  .bottom-grid {
    display: grid; grid-template-columns: 1.55fr 1fr; gap: 14px;
  }
  @media (max-width: 1050px) { .bottom-grid { grid-template-columns: 1fr; } }
  .table-wrap { overflow-x: auto; max-height: 280px; overflow-y: auto; }
  table { width: 100%; border-collapse: collapse; font-size: 12px; font-variant-numeric: tabular-nums; }
  th {
    text-align: left; padding: 7px 8px; color: var(--muted); font-size: 11px; text-transform: uppercase;
    border-bottom: 1px solid #1f2937; position: sticky; top: 0; background: var(--card);
  }
  td { padding: 6px 8px; border-bottom: 1px solid rgba(31,41,55,0.65); white-space: nowrap; }
  tr:hover td { background: rgba(59,130,246,0.06); }
  .ev-list { max-height: 280px; overflow-y: auto; display: flex; flex-direction: column; gap: 6px; }
  .ev-item {
    font-size: 12px; padding: 7px 10px; border-radius: 8px; background: #0f172a;
    border-left: 3px solid #3b82f6;
  }
  .ev-item.OFFLINE  { border-left-color: #ef4444; background: rgba(127,29,29,0.28); }
  .ev-item.RECOVERY { border-left-color: #10b981; background: rgba(6,78,59,0.28); }
  .ev-item.SUMMARY  { border-left-color: #f59e0b; background: rgba(120,53,15,0.24); }
  .ev-item.WARN     { border-left-color: #f59e0b; }
  .ev-meta { font-size: 10.5px; color: var(--muted); margin-bottom: 2px; }
</style>
</head>
<body>
<div class="container">
  <!-- TOP HEADER -->
  <div class="topbar">
    <div class="brand">
      <h1>WSN SHT3x Multi-Node Gateway Dashboard</h1>
      <div class="sub" id="subInfo">UDP :5000 • Gateway 192.168.4.1 • NODE_OFFLINE_S = 20.0s (FR-05) • Auto-CSV</div>
    </div>
    <div class="top-actions">
      <div class="pill" id="livePill"><span class="dot"></span><span id="liveText">LIVE UDP</span></div>
      <button class="btn btn-amber" id="simCutBtn" style="display:none" onclick="toggleSimCut()">⚡ Mô phỏng T6: Ngắt Relay 1.1</button>
      <a class="btn btn-primary" href="/download.csv" id="dlCsvBtn">⬇ Download CSV</a>
    </div>
  </div>

  <!-- RED OFFLINE ALERT BANNER (T6 / FR-05) -->
  <div id="alertBanner">
    <div>
      <div class="alert-title" id="alertBannerTitle">🚨 CẢNH BÁO MẤT KẾT NỐI NÚT / RELAY (OFFLINE)</div>
      <div class="alert-sub" id="alertBannerSub">Phát hiện mất tín hiệu vượt ngưỡng 20s (&lt; 30s theo FR-05)</div>
    </div>
    <div style="font-size:13px;font-weight:800;color:#fff" id="alertBannerClock"></div>
  </div>

  <!-- SESSION & CSV RECORDER CONTROLS -->
  <div class="session-bar">
    <div class="session-group">
      <label for="presetSelect">Bài test:</label>
      <select id="presetSelect" onchange="document.getElementById('sessionInput').value = this.value">
      </select>
      <label for="sessionInput">Tên file CSV:</label>
      <input type="text" id="sessionInput" value="T3" style="width:140px" />
      <label for="mInput">M (gói):</label>
      <input type="number" id="mInput" value="50" min="1" max="10000" style="width:72px" />
      <button class="btn btn-success" onclick="startSession()">▶ Bắt đầu phiên mới (Reset & Ghi CSV)</button>
    </div>
    <div class="session-group" style="font-size:12px;color:#94a3b8">
      <span>Đang ghi: <strong style="color:#38bdf8" id="activeCsvLabel">T3.csv</strong></span>
      <span>•</span>
      <span>Tổng gói UDP: <strong style="color:#f8fafc" id="totalRxLabel">0</strong></span>
      <span>•</span>
      <span id="serverClock">--:--:--</span>
    </div>
  </div>

  <!-- 3-NODE STATUS CARDS -->
  <div class="nodes-grid" id="nodesGrid"></div>

  <!-- ROW 1: TEMPERATURE & HUMIDITY 3-LINE CHARTS -->
  <div class="charts-grid">
    <div class="panel">
      <div class="panel-head">
        <span class="panel-title">Biểu đồ Nhiệt độ (°C) — Đa nút thời gian thực</span>
        <div class="legend" id="legendTemp"></div>
      </div>
      <canvas id="chartTemp" class="chart"></canvas>
    </div>
    <div class="panel">
      <div class="panel-head">
        <span class="panel-title">Biểu đồ Độ ẩm (% RH) — Đa nút thời gian thực</span>
        <div class="legend" id="legendRh"></div>
      </div>
      <canvas id="chartRh" class="chart"></canvas>
    </div>
  </div>

  <!-- ROW 2: RSSI & RTT 3-LINE CHARTS (for T4 & T5 monitoring) -->
  <div class="charts-grid">
    <div class="panel">
      <div class="panel-head">
        <span class="panel-title">Cường độ tín hiệu RSSI (dBm) — Theo dõi T5</span>
        <div class="legend" id="legendRssi"></div>
      </div>
      <canvas id="chartRssi" class="chart-sm"></canvas>
    </div>
    <div class="panel">
      <div class="panel-head">
        <span class="panel-title">Độ trễ khứ hồi Prev RTT (ms) — Theo dõi T3 / T4</span>
        <div class="legend" id="legendRtt"></div>
      </div>
      <canvas id="chartRtt" class="chart-sm"></canvas>
    </div>
  </div>

  <!-- ROW 3: RECENT PACKETS & T6 / GW_SUMMARY EVENTS -->
  <div class="bottom-grid">
    <div class="panel">
      <div class="panel-head">
        <span class="panel-title">Gói tin gần nhất (27B DATA / 30B STOP)</span>
        <span style="font-size:11.5px;color:#94a3b8">Hiển thị tối đa 30 gói mới nhất</span>
      </div>
      <div class="table-wrap">
        <table>
          <thead>
            <tr>
              <th>Thời gian</th><th>Loại</th><th>Src</th><th>Sender</th><th>Hop</th>
              <th>Seq</th><th>Nhiệt độ</th><th>Độ ẩm</th><th>RSSI</th><th>RTT</th><th>PDR</th>
            </tr>
          </thead>
          <tbody id="pktBody"></tbody>
        </table>
      </div>
    </div>

    <div class="panel">
      <div class="panel-head">
        <span class="panel-title">Nhật ký Cảnh báo T6 (OFFLINE / Khôi phục) & GW_SUMMARY</span>
      </div>
      <div class="ev-list" id="eventsList"></div>
    </div>
  </div>
</div>

<script>
let presetsLoaded = false;

function drawMultiLineChart(canvasId, nodes, field, unit, fixedMin, fixedMax) {
  const canvas = document.getElementById(canvasId);
  if (!canvas) return;
  const dpr = window.devicePixelRatio || 1;
  const rect = canvas.getBoundingClientRect();
  if (rect.width < 10 || rect.height < 10) return;
  canvas.width = Math.round(rect.width * dpr);
  canvas.height = Math.round(rect.height * dpr);

  const ctx = canvas.getContext("2d");
  ctx.scale(dpr, dpr);
  const W = rect.width;
  const H = rect.height;

  const padL = 52, padR = 16, padT = 14, padB = 26;
  const plotW = W - padL - padR;
  const plotH = H - padT - padB;

  ctx.clearRect(0, 0, W, H);

  // Collect all valid points
  let allVals = [];
  let maxLen = 0;
  const series = [];
  for (const n of nodes) {
    const pts = (n.history || []).filter(p => p[field] !== null && p[field] !== undefined);
    if (pts.length > 0) {
      series.push({ node: n, pts });
      maxLen = Math.max(maxLen, pts.length);
      for (const p of pts) allVals.push(Number(p[field]));
    }
  }

  let yMin = fixedMin, yMax = fixedMax;
  if (allVals.length > 0) {
    const dMin = Math.min(...allVals);
    const dMax = Math.max(...allVals);
    const span = Math.max(dMax - dMin, 1.0);
    yMin = (fixedMin !== null) ? Math.min(fixedMin, dMin - span * 0.1) : dMin - span * 0.15;
    yMax = (fixedMax !== null) ? Math.max(fixedMax, dMax + span * 0.1) : dMax + span * 0.15;
  } else {
    yMin = (fixedMin !== null) ? fixedMin : 0;
    yMax = (fixedMax !== null) ? fixedMax : 100;
  }
  if (Math.abs(yMax - yMin) < 0.01) { yMin -= 1; yMax += 1; }

  // Horizontal gridlines & Y ticks
  const gridSteps = 5;
  ctx.font = "11px sans-serif";
  ctx.textAlign = "right";
  ctx.textBaseline = "middle";
  for (let i = 0; i <= gridSteps; i++) {
    const frac = i / gridSteps;
    const y = padT + plotH * (1 - frac);
    const val = yMin + (yMax - yMin) * frac;
    ctx.strokeStyle = "rgba(148, 163, 184, 0.14)";
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(padL, y);
    ctx.lineTo(W - padR, y);
    ctx.stroke();

    ctx.fillStyle = "#94a3b8";
    ctx.fillText(val.toFixed(1), padL - 7, y);
  }

  if (series.length === 0) {
    ctx.fillStyle = "#64748b";
    ctx.font = "13px sans-serif";
    ctx.textAlign = "center";
    ctx.fillText("Đang chờ dữ liệu UDP từ Gateway / các nút...", padL + plotW / 2, padT + plotH / 2);
    return;
  }

  // Build unified time window
  let minTs = Infinity, maxTs = -Infinity;
  for (const s of series) {
    for (const p of s.pts) {
      if (p.ts < minTs) minTs = p.ts;
      if (p.ts > maxTs) maxTs = p.ts;
    }
  }
  if (maxTs <= minTs) maxTs = minTs + 2;

  // X-axis ticks (elapsed seconds)
  ctx.textAlign = "center";
  ctx.textBaseline = "top";
  const xTicks = 5;
  for (let i = 0; i <= xTicks; i++) {
    const frac = i / xTicks;
    const x = padL + plotW * frac;
    const tSec = minTs + (maxTs - minTs) * frac;
    ctx.fillStyle = "#94a3b8";
    ctx.fillText(tSec.toFixed(0) + "s", x, H - padB + 7);
  }

  // Draw each node trace
  for (const s of series) {
    ctx.strokeStyle = s.node.color;
    ctx.lineWidth = 2.2;
    ctx.lineJoin = "round";
    ctx.beginPath();
    let lastX = 0, lastY = 0;
    s.pts.forEach((p, idx) => {
      const x = padL + ((p.ts - minTs) / (maxTs - minTs)) * plotW;
      const y = padT + (1 - (Number(p[field]) - yMin) / (yMax - yMin)) * plotH;
      if (idx === 0) ctx.moveTo(x, y);
      else ctx.lineTo(x, y);
      lastX = x; lastY = y;
    });
    ctx.stroke();

    // Draw end marker dot
    ctx.fillStyle = s.node.color;
    ctx.beginPath();
    ctx.arc(lastX, lastY, 4, 0, Math.PI * 2);
    ctx.fill();
  }
}

function renderLegend(elId, nodes) {
  const el = document.getElementById(elId);
  if (!el) return;
  el.innerHTML = nodes.map(n =>
    `<span class="legend-item"><span class="swatch" style="background:${n.color}"></span>${n.addr}</span>`
  ).join("");
}

function fmt(val, digits = 2, suffix = "") {
  if (val === null || val === undefined || val === "") return "--";
  return Number(val).toFixed(digits) + suffix;
}

function renderState(data) {
  if (!presetsLoaded && data.presets) {
    const sel = document.getElementById("presetSelect");
    sel.innerHTML = data.presets.map(p => `<option value="${p}">${p}</option>`).join("");
    sel.value = data.session;
    document.getElementById("sessionInput").value = data.session;
    document.getElementById("mInput").value = data.expected_m;
    presetsLoaded = true;
  }

  document.getElementById("subInfo").textContent =
    `UDP :${data.udp_port} • Gateway 192.168.4.1 • NODE_OFFLINE_S = ${data.offline_s.toFixed(1)}s (FR-05 < 30s) • Auto-log: ${data.csv_file}` +
    (data.simulate ? " • [SIMULATION MODE]" : "");
  document.getElementById("activeCsvLabel").textContent = data.csv_file;
  document.getElementById("totalRxLabel").textContent = data.total_udp_rx;
  document.getElementById("serverClock").textContent = data.server_time;

  // Simulation relay cut button
  const simBtn = document.getElementById("simCutBtn");
  if (data.simulate) {
    simBtn.style.display = "inline-flex";
    if (data.sim_relay_cut) {
      simBtn.className = "btn btn-success";
      simBtn.textContent = "🔌 Mô phỏng T6: Cắm lại Relay 1.1";
    } else {
      simBtn.className = "btn btn-danger";
      simBtn.textContent = "⚡ Mô phỏng T6: Ngắt Relay 1.1";
    }
  }

  // Live pill & Alert banner
  const banner = document.getElementById("alertBanner");
  const pill = document.getElementById("livePill");
  const liveText = document.getElementById("liveText");
  if (data.offline_nodes && data.offline_nodes.length > 0) {
    banner.classList.add("show");
    document.getElementById("alertBannerTitle").textContent =
      `🚨 CẢNH BÁO OFFLINE: Mất tín hiệu từ nút ${data.offline_nodes.join(", ")}`;
    document.getElementById("alertBannerSub").textContent =
      `Đã vượt ngưỡng NODE_OFFLINE_S = ${data.offline_s.toFixed(0)}s (đạt yêu cầu FR-05 < 30s). Kiểm tra nguồn Relay 1.1 hoặc liên kết Wi-Fi!`;
    document.getElementById("alertBannerClock").textContent = data.server_time;
    pill.classList.add("warn");
    liveText.textContent = `ALERT: ${data.offline_nodes.length} OFFLINE`;
  } else {
    banner.classList.remove("show");
    pill.classList.remove("warn");
    liveText.textContent = data.simulate ? "SIM UDP LIVE" : "LIVE UDP";
  }

  // Render Node Cards
  const grid = document.getElementById("nodesGrid");
  grid.innerHTML = data.nodes.map(n => {
    const isOff = n.status === "OFFLINE";
    const badgeCls = isOff ? "badge-offline" : (n.status === "ONLINE" ? "badge-online" : "badge-wait");
    const routeTxt = n.hop_count
      ? `src=${n.addr} → sender=${n.sender_addr || "--"} (hop=${n.hop_count})`
      : `${n.role} (${n.hex})`;
    const ageTxt = n.last_seen_age_s !== null ? `${n.last_seen_age_s.toFixed(1)}s trước` : "Chưa có gói";
    const alertHtml = n.alerts && n.alerts.length
      ? `<div class="node-alert-line">⚠ ${n.alerts.join(" • ")}</div>`
      : "";
    const t6Info = (n.last_detect_s !== null || n.last_recover_s !== null)
      ? `<span style="color:#fbbf24">T6: detect=${n.last_detect_s ?? "--"}s | rec=${n.last_recover_s ?? "--"}s</span>`
      : `<span>Run: ${n.run_id || "--"}</span>`;
    return `
      <div class="node-card ${isOff ? "offline" : ""}">
        <div class="node-head">
          <div class="node-title">
            <span class="swatch" style="background:${n.color}"></span>
            <span>${n.label}</span>
          </div>
          <span class="badge ${badgeCls}">${n.status}</span>
        </div>
        <div class="metrics-main">
          <div><span class="big-val temp">${fmt(n.last_temp, 2)}</span><span class="big-unit">°C</span></div>
          <div><span class="big-val rh">${fmt(n.last_rh, 2)}</span><span class="big-unit">%RH</span></div>
        </div>
        <div class="stats-row">
          <div class="stat-cell"><div class="k">PDR / PLR</div><div class="v" style="color:${n.pdr_pct >= 90 ? '#34d399' : '#f87171'}">${fmt(n.pdr_pct, 1, "%")}</div></div>
          <div class="stat-cell"><div class="k">RX / M</div><div class="v">${n.rx_unique}/${n.expected_m}</div></div>
          <div class="stat-cell"><div class="k">RSSI (avg)</div><div class="v">${fmt(n.last_rssi, 0)} (${fmt(n.avg_rssi, 0)})</div></div>
          <div class="stat-cell"><div class="k">RTT ms (avg)</div><div class="v">${fmt(n.last_rtt, 1)} (${fmt(n.avg_rtt, 1)})</div></div>
        </div>
        <div class="node-foot">
          <span>${routeTxt}</span>
          <span>Last seen: <strong style="color:${isOff ? '#f87171' : '#e2e8f0'}">${ageTxt}</strong></span>
        </div>
        <div class="node-foot" style="margin-top:3px">
          <span>DUP: ${n.dup_count} • GAP: ${n.gap_count} • MaxSeq: ${n.max_seq}</span>
          ${t6Info}
        </div>
        ${alertHtml}
      </div>
    `;
  }).join("");

  // Legends & Charts
  renderLegend("legendTemp", data.nodes);
  renderLegend("legendRh", data.nodes);
  renderLegend("legendRssi", data.nodes);
  renderLegend("legendRtt", data.nodes);

  drawMultiLineChart("chartTemp", data.nodes, "temp_c", "°C", null, null);
  drawMultiLineChart("chartRh", data.nodes, "rh_pct", "%", null, null);
  drawMultiLineChart("chartRssi", data.nodes, "rssi_dbm", "dBm", -95, -35);
  drawMultiLineChart("chartRtt", data.nodes, "rtt_ms", "ms", 0, null);

  // Recent packets table
  const tbody = document.getElementById("pktBody");
  tbody.innerHTML = (data.recent_packets || []).map(p => `
    <tr>
      <td>${(p.timestamp || "").split(" ")[1] || p.timestamp}</td>
      <td><strong style="color:${p.pkt_type === 'STOP' ? '#f59e0b' : '#38bdf8'}">${p.pkt_type}</strong></td>
      <td><strong>${p.src_addr}</strong></td>
      <td>${p.sender_addr}</td>
      <td>${p.hop_count}</td>
      <td>${p.seq}${p.is_dup ? ' <span style="color:#f59e0b">(DUP)</span>' : ''}</td>
      <td style="color:#fb7185">${p.temp_c !== "" ? fmt(p.temp_c, 2, " °C") : "--"}</td>
      <td style="color:#38bdf8">${p.rh_pct !== "" ? fmt(p.rh_pct, 2, " %") : "--"}</td>
      <td>${p.rssi_dbm !== "" ? fmt(p.rssi_dbm, 0, " dBm") : "--"}</td>
      <td>${p.prev_rtt_ms !== "" ? fmt(p.prev_rtt_ms, 1, " ms") : "--"}</td>
      <td>${fmt(p.pdr_pct, 1, "%")}</td>
    </tr>
  `).join("");

  // Events list
  const evEl = document.getElementById("eventsList");
  evEl.innerHTML = (data.events || []).map(e => `
    <div class="ev-item ${e.level}">
      <div class="ev-meta">${e.ts} (+${e.elapsed_s}s) • [${e.level}] • Node ${e.node}</div>
      <div>${e.message}</div>
    </div>
  `).join("");
}

async function poll() {
  try {
    const r = await fetch("/api/state", { cache: "no-store" });
    if (r.ok) {
      const data = await r.json();
      renderState(data);
    }
  } catch (e) {}
}

async function startSession() {
  const name = document.getElementById("sessionInput").value.trim() || "T3";
  const m = parseInt(document.getElementById("mInput").value || "50", 10);
  await fetch("/api/session", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ session: name, expected_m: m })
  });
  poll();
}

async function toggleSimCut() {
  await fetch("/api/sim/toggle_relay", { method: "POST" });
  poll();
}

poll();
setInterval(poll, 1000);
</script>
</body>
</html>
"""


# ==============================================================================
# 7. HTTP SERVER
# ==============================================================================
class ThreadingHTTPServer(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def make_handler(store: DashboardStore):
    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            return  # Keep terminal clean for UDP / event logs

        def _send(self, code: int, body: bytes, content_type: str, extra_headers: Optional[Dict[str, str]] = None) -> None:
            self.send_response(code)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            if extra_headers:
                for k, v in extra_headers.items():
                    self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:
            parsed = urllib.parse.urlparse(self.path)
            if parsed.path in ("/", "/index.html"):
                self._send(200, INDEX_HTML.encode("utf-8"), "text/html; charset=utf-8")
            elif parsed.path == "/api/state":
                payload = json.dumps(store.snapshot(), ensure_ascii=False).encode("utf-8")
                self._send(200, payload, "application/json; charset=utf-8")
            elif parsed.path == "/download.csv":
                fname, content = store.read_csv_bytes()
                self._send(
                    200, content, "text/csv; charset=utf-8",
                    extra_headers={"Content-Disposition": f'attachment; filename="{fname}"'}
                )
            else:
                self._send(404, b"Not Found", "text/plain")

        def do_POST(self) -> None:
            parsed = urllib.parse.urlparse(self.path)
            length = int(self.headers.get("Content-Length", "0") or "0")
            raw = self.rfile.read(length) if length > 0 else b"{}"
            try:
                body = json.loads(raw.decode("utf-8")) if raw else {}
            except Exception:
                body = {}

            if parsed.path == "/api/session":
                name = str(body.get("session", "T3"))
                exp_m = body.get("expected_m")
                path = store.start_new_session(name, expected_m=exp_m, overwrite=True)
                resp = json.dumps({"ok": True, "csv_path": path}).encode("utf-8")
                self._send(200, resp, "application/json; charset=utf-8")
            elif parsed.path == "/api/sim/toggle_relay":
                cut = store.toggle_sim_relay_cut()
                resp = json.dumps({"ok": True, "sim_relay_cut": cut}).encode("utf-8")
                self._send(200, resp, "application/json; charset=utf-8")
            else:
                self._send(404, b"Not Found", "text/plain")

    return Handler


def main() -> None:
    parser = argparse.ArgumentParser(description="WSN SHT3x Multi-Node Live Dashboard (SV3 — EE4552)")
    parser.add_argument("--udp-host", default="0.0.0.0", help="UDP bind host (default: 0.0.0.0)")
    parser.add_argument("--udp-port", type=int, default=5000, help="UDP listen port (default: 5000)")
    parser.add_argument("--http-host", default="127.0.0.1", help="HTTP bind host (default: 127.0.0.1)")
    parser.add_argument("--http-port", type=int, default=8888, help="HTTP dashboard port (default: 8888)")
    parser.add_argument("--data-dir", default="./data", help="Directory for auto-logged CSV files")
    parser.add_argument("--session", default="T3", help="Initial CSV session name (default: T3)")
    parser.add_argument("--offline-sec", type=float, default=NODE_OFFLINE_S, help="NODE_OFFLINE_S timeout (default: 20.0)")
    parser.add_argument("--expected-m", type=int, default=DEFAULT_EXPECTED_M, help="Expected packets M per run (default: 50)")
    parser.add_argument("--simulate", action="store_true", help="Run built-in 3-node 27B/30B UDP simulator")
    args = parser.parse_args()

    store = DashboardStore(
        data_dir=args.data_dir,
        offline_s=args.offline_sec,
        expected_m=args.expected_m,
        udp_port=args.udp_port,
        simulate=args.simulate,
    )
    store.start_new_session(args.session, expected_m=args.expected_m, overwrite=False)

    threading.Thread(target=udp_listener_loop, args=(store, args.udp_host, args.udp_port), daemon=True).start()
    threading.Thread(target=watchdog_loop, args=(store,), daemon=True).start()
    if args.simulate:
        threading.Thread(target=simulator_loop, args=(store, args.udp_port), daemon=True).start()

    server = ThreadingHTTPServer((args.http_host, args.http_port), make_handler(store))
    print(f"[HTTP] Dashboard ready at http://{args.http_host}:{args.http_port}")
    print(f"[CFG]  NODE_OFFLINE_S = {args.offline_sec}s | Data dir = {store.data_dir}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n[EXIT] Stopping dashboard.")
        server.shutdown()


if __name__ == "__main__":
    main()

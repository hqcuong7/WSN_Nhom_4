#!/usr/bin/env python3
"""
WSN SHT3x Multi-Node Live Dashboard (2-Hop Tree) — EE4552 (Nhóm 04)
===================================================================
- 100% Offline (zero external Python packages, zero browser CDN dependencies)
  so it works seamlessly when the laptop connects to ESP32 SoftAP `WSN-GW`.
- Full protocol compatibility with ESP-IDF firmware (`common/wsn_link/wsn_link.h`
  & `gateway/main/gateway.c`):
  * Active `HELLO_DASHBOARD` handshake every 5 s to Gateway `192.168.4.1:5000`
    from the same bound UDP socket (default PC port 5001, with ephemeral fallback).
  * Big-Endian binary 27B DATA (`0xD1`), 30B STOP (`0xE1`), plus backward
    compatibility for 22B / 13B DATA, JSON, and key=value text packets.
- 3 colored real-time traces: Relay `1.1` (0x10), Leaf `1.1.1` (0x11),
  Leaf `1.1.2` (0x12) + auto-color for extra nodes (e.g., `1.2` in Scenario B).
- NODE_OFFLINE_S = 20.0 s (< 30 s per FR-05 & Test T6) with automatic T6
  fault-detection and recovery timing log.
- Per-test CSV session manager: T3, T6, T4_1node, T4_2node, T4_3node,
  T5_pos1, T5_pos2, T5_pos3_2hop, T5_pos3_1hop, T3_kbB, T8 + Download CSV.
- Built-in `--simulate` mode sending real Big-Endian 27B/30B firmware packets
  with a T6 Relay-cut toggle button.

Usage:
  Live with Gateway (connect laptop Wi-Fi to `WSN-GW`):
      python dashboard.py

  Rehearse / Test offline at home (includes T6 Relay Cut button):
      python dashboard.py --simulate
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
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

# ==============================================================================
# 1. CONFIGURATION & THRESHOLDS
# ==============================================================================
GATEWAY_IP: str = "192.168.4.1"
GATEWAY_LISTEN_PORT: int = 5000
PC_LISTEN_PORT: int = 5001
PING_INTERVAL_S: float = 5.0
WSN_DASHBOARD_HELLO: bytes = b"HELLO_DASHBOARD"

NODE_OFFLINE_S: float = 20.0      # < 30s per FR-05 so T6 red alert triggers reliably
DEFAULT_EXPECTED_M: int = 100     # M = 100 packets/run for all test cases
SAMPLE_PERIOD_S: float = 2.0      # Used by --simulate mode
MAX_CHART_POINTS: int = 120       # Sliding window points per node on charts
MAX_RECENT_PACKETS: int = 80      # Recent packets table rows

THRESHOLDS = {
    "temp_high": 35.0,   # °C
    "temp_low": 15.0,    # °C
    "rh_high": 80.0,     # %RH
    "rh_low": 30.0,      # %RH
    "rssi_low": -80.0,   # dBm warning
}

# ==============================================================================
# 2. FIRMWARE PROTOCOL DEFINITIONS (MATCHES common/wsn_link/wsn_link.h)
# ==============================================================================
# All multi-byte fields in ESP-IDF firmware are BIG-ENDIAN (`>`).
#   DATA (27B): type(0xD1) + src(1) + sender(1) + dest(1) + hop(1)
#               + run(4) + seq(4) + ts_ms(4) + payload_len(1)
#               + t_raw(2) + rh_raw(2) + rssi_dbm(1, int8) + prev_rtt_us(4)
#   STOP (30B): type(0xE1) + src(1) + sender(1) + dest(1) + hop(1)
#               + run(4) + tx_total(4) + ack_ok(4)
#               + rtt_avg_us(4) + rtt_min_us(4) + rtt_max_us(4) + rssi_avg(1, int8)
PKT_TYPE_DATA = 0xD1
PKT_TYPE_STOP = 0xE1
WSN_SAMPLE_SIZE = 4
WSN_RSSI_NA = -128

DATA_PKT_SIZE = 27
DATA_STRUCT_FMT = ">BBBBBIIIBHHbI"

DATA_V2_PKT_SIZE = 22
DATA_V2_STRUCT_FMT = ">BBBBBIIIBHH"

DATA_LEGACY_PKT_SIZE = 13
DATA_LEGACY_STRUCT_FMT = ">BIIHH"

STOP_PKT_SIZE = 30
STOP_STRUCT_FMT = ">BBBBBIIIIIIb"

assert struct.calcsize(DATA_STRUCT_FMT) == DATA_PKT_SIZE
assert struct.calcsize(DATA_V2_STRUCT_FMT) == DATA_V2_PKT_SIZE
assert struct.calcsize(DATA_LEGACY_STRUCT_FMT) == DATA_LEGACY_PKT_SIZE
assert struct.calcsize(STOP_STRUCT_FMT) == STOP_PKT_SIZE

NODE_META: Dict[str, Dict[str, str]] = {
    "1.1":   {"label": "Relay R (1.1)",   "role": "Relay (1-hop)",  "color": "#F59E0B", "hex": "0x10"},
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
    "T8",
]


def decode_node_addr(val: int) -> str:
    """Decode 1-byte hierarchical logic address (4-bit relay, 4-bit leaf):
    0x00 -> '1', 0x10 -> '1.1', 0x11 -> '1.1.1', 0x12 -> '1.1.2', 0x20 -> '1.2'.
    """
    val = int(val) & 0xFF
    if val == 0x00:
        return "1"
    branch = (val >> 4) & 0x0F
    leaf = val & 0x0F
    if branch > 0 and leaf == 0:
        return f"1.{branch}"
    if branch > 0 and leaf > 0:
        return f"1.{branch}.{leaf}"
    return f"1.{leaf}"


def encode_node_addr(addr: str) -> int:
    """Encode '1.x.y' string into 1-byte address."""
    parts = [int(p) for p in addr.strip().split(".") if p.isdigit()]
    if len(parts) <= 1:
        return 0x00
    if len(parts) == 2:
        return (parts[1] & 0x0F) << 4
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
# 3. PACKET PARSER (BIG-ENDIAN 27B/22B/13B DATA + 30B STOP + JSON + KEY=VALUE)
# ==============================================================================
def parse_udp_payload(data: bytes) -> Optional[Dict[str, Any]]:
    """Parse incoming UDP bytes from ESP32 Gateway into a normalized dict."""
    if not data:
        return None

    # A. Binary 27-byte DATA packet (current 2-hop & 1-hop firmware)
    if len(data) == DATA_PKT_SIZE and data[0] == PKT_TYPE_DATA:
        (
            _pkt_type, src_id, sender_id, dst_id, hop_count,
            run_id, seq, ts_ms, payload_len, t_raw, rh_raw, rssi_dbm, prev_rtt_us
        ) = struct.unpack(DATA_STRUCT_FMT, data)
        if payload_len != WSN_SAMPLE_SIZE:
            return None
        src_addr, src_hex = normalize_addr(src_id)
        sender_addr, sender_hex = normalize_addr(sender_id)
        dst_addr, _ = normalize_addr(dst_id)
        temp_c = round(-45.0 + 175.0 * t_raw / 65535.0, 2)
        rh_pct = round(100.0 * rh_raw / 65535.0, 2)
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
            "temp_c": temp_c,
            "rh_pct": rh_pct,
            "prev_rtt_ms": round(prev_rtt_us / 1000.0, 3) if prev_rtt_us > 0 else None,
            "rssi_dbm": None if rssi_dbm == WSN_RSSI_NA else int(rssi_dbm),
        }

    # B. Binary 30-byte STOP packet (current firmware)
    if len(data) == STOP_PKT_SIZE and data[0] == PKT_TYPE_STOP:
        (
            _pkt_type, src_id, sender_id, dst_id, hop_count,
            run_id, tx_total, ack_ok, rtt_avg_us, rtt_min_us, rtt_max_us, rssi_avg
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
            "seq": int(tx_total),
            "node_ts_ms": 0,
            "total_sent_m": int(tx_total),
            "ack_rx_count": int(ack_ok),
            "rtt_min_ms": round(rtt_min_us / 1000.0, 3),
            "rtt_avg_ms": round(rtt_avg_us / 1000.0, 3),
            "rtt_max_ms": round(rtt_max_us / 1000.0, 3),
            "rssi_avg_dbm": None if rssi_avg == WSN_RSSI_NA else int(rssi_avg),
        }

    # C. Backward compatibility: 22-byte DATA (without RSSI/RTT)
    if len(data) == DATA_V2_PKT_SIZE and data[0] == PKT_TYPE_DATA:
        (
            _pkt_type, src_id, sender_id, dst_id, hop_count,
            run_id, seq, ts_ms, payload_len, t_raw, rh_raw
        ) = struct.unpack(DATA_V2_STRUCT_FMT, data)
        if payload_len != WSN_SAMPLE_SIZE:
            return None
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
            "temp_c": round(-45.0 + 175.0 * t_raw / 65535.0, 2),
            "rh_pct": round(100.0 * rh_raw / 65535.0, 2),
            "prev_rtt_ms": None,
            "rssi_dbm": None,
        }

    # D. Backward compatibility: 13-byte legacy T2 DATA
    if len(data) == DATA_LEGACY_PKT_SIZE and data[0] == PKT_TYPE_DATA:
        _pkt_type, run_id, seq, t_raw, rh_raw = struct.unpack(DATA_LEGACY_STRUCT_FMT, data)
        return {
            "pkt_type": "DATA",
            "src_addr": "1.1",
            "src_hex": "0x10",
            "sender_addr": "1.1",
            "sender_hex": "0x10",
            "dst_addr": "1",
            "hop_count": 1,
            "run_id": f"{run_id:08x}",
            "seq": int(seq),
            "node_ts_ms": 0,
            "temp_c": round(-45.0 + 175.0 * t_raw / 65535.0, 2),
            "rh_pct": round(100.0 * rh_raw / 65535.0, 2),
            "prev_rtt_ms": None,
            "rssi_dbm": None,
        }

    # E. UTF-8 JSON or Key=Value text fallback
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
            res: Dict[str, Any] = {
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
                    "rssi_avg_dbm": obj.get("rssi_avg", obj.get("rssi_dbm")),
                })
            else:
                rtt_v = obj.get("prev_rtt_ms", obj.get("rtt_ms"))
                res.update({
                    "temp_c": round(float(obj.get("temp_c", obj.get("T", obj.get("temp", 0.0)))), 2),
                    "rh_pct": round(float(obj.get("rh_pct", obj.get("RH", obj.get("humidity", 0.0)))), 2),
                    "prev_rtt_ms": round(float(rtt_v), 3) if rtt_v is not None and float(rtt_v) > 0 else None,
                    "rssi_dbm": float(obj["rssi_dbm"]) if "rssi_dbm" in obj else (float(obj["rssi"]) if "rssi" in obj else None),
                })
            return res
        except Exception:
            return None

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
                "rssi_avg_dbm": float(kv["rssi"]) if "rssi" in kv else (float(kv["rssi_avg"]) if "rssi_avg" in kv else None),
            })
        else:
            rtt_val: Optional[float] = None
            if "prev_rtt_us" in kv and float(kv["prev_rtt_us"]) > 0:
                rtt_val = round(float(kv["prev_rtt_us"]) / 1000.0, 3)
            elif "rtt_us" in kv and float(kv["rtt_us"]) > 0:
                rtt_val = round(float(kv["rtt_us"]) / 1000.0, 3)
            elif "rtt" in kv and float(kv["rtt"]) > 0:
                rtt_val = round(float(kv["rtt"]), 3)
            elif "prev_rtt_ms" in kv and float(kv["prev_rtt_ms"]) > 0:
                rtt_val = round(float(kv["prev_rtt_ms"]), 3)
            rssi_val = float(kv["rssi"]) if "rssi" in kv else (float(kv["rssi_dbm"]) if "rssi_dbm" in kv else None)
            res.update({
                "temp_c": round(float(kv.get("T", kv.get("temp_c", 0.0))), 2),
                "rh_pct": round(float(kv.get("RH", kv.get("rh_pct", 0.0))), 2),
                "prev_rtt_ms": rtt_val,
                "rssi_dbm": rssi_val,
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

    def reset_for_new_run(self, new_run_id: str) -> None:
        self.run_id = new_run_id
        self.rx_unique = 0
        self.dup_count = 0
        self.gap_count = 0
        self.seen_seqs.clear()
        self.min_seq = None
        self.max_seq = 0
        self.rssi_vals.clear()
        self.rtt_vals.clear()
        self.stop_summary = None

    def denom_m(self) -> int:
        if self.stop_summary and self.stop_summary.get("total_sent_m", 0) > 0:
            if self.min_seq is None or self.min_seq <= 1:
                return int(self.stop_summary["total_sent_m"])
        if self.max_seq > 0 and self.min_seq is not None:
            return max(self.max_seq - self.min_seq + 1, self.rx_unique)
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
            if self.stop_summary is not None:
                status = "STOPPED"
            else:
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
        rssi_warn = status == "ONLINE" and self.last_rssi is not None and self.last_rssi < THRESHOLDS["rssi_low"]
        if rssi_warn:
            alerts.append(f"RSSI YẾU ({self.last_rssi:.0f} dBm)")

        return {
            "addr": self.addr,
            "hex": self.hex,
            "label": self.label,
            "role": self.role,
            "color": self.color,
            "status": status,
            "alerts": alerts,
            "rssi_warn": rssi_warn,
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
    def __init__(
        self,
        data_dir: str,
        offline_s: float,
        expected_m: int,
        udp_port: int,
        gateway_target: str,
        simulate: bool,
    ):
        self.lock = threading.RLock()
        self.data_dir = os.path.abspath(data_dir)
        os.makedirs(self.data_dir, exist_ok=True)

        self.offline_s = offline_s
        self.expected_m = expected_m
        self.udp_port = udp_port
        self.gateway_target = gateway_target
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
        self._log_path = ""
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
        self._log_path = os.path.join(self.data_dir, f"{self.session_name}.log")
        if not os.path.exists(self._csv_path):
            with open(self._csv_path, "w", newline="", encoding="utf-8-sig") as f:
                csv.writer(f).writerow(CSV_HEADERS)
        if not os.path.exists(self._events_csv_path):
            with open(self._events_csv_path, "w", newline="", encoding="utf-8-sig") as f:
                csv.writer(f).writerow(["timestamp", "elapsed_s", "session", "level", "node", "message"])
        if not os.path.exists(self._log_path):
            with open(self._log_path, "w", encoding="utf-8") as f:
                f.write(
                    f"# WSN 2-Hop Session Log | session={self.session_name} | "
                    f"M={self.expected_m} | NODE_OFFLINE_S={self.offline_s}s\n"
                )

    def _append_log(self, line: str) -> None:
        try:
            with open(self._log_path, "a", encoding="utf-8") as f:
                f.write(line + "\n")
        except OSError:
            pass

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
            self._log_path = os.path.join(self.data_dir, f"{self.session_name}.log")
            if overwrite:
                with open(self._csv_path, "w", newline="", encoding="utf-8-sig") as f:
                    csv.writer(f).writerow(CSV_HEADERS)
                with open(self._events_csv_path, "w", newline="", encoding="utf-8-sig") as f:
                    csv.writer(f).writerow(["timestamp", "elapsed_s", "session", "level", "node", "message"])
                with open(self._log_path, "w", encoding="utf-8") as f:
                    f.write(
                        f"# WSN 2-Hop Session Log | session={self.session_name} | "
                        f"M={self.expected_m} | NODE_OFFLINE_S={self.offline_s}s\n"
                    )
            else:
                self._prepare_csv_files()
            self._log_event(
                "INFO", "SYS",
                f"Bắt đầu phiên đo '{self.session_name}' (M={self.expected_m}, NODE_OFFLINE_S={self.offline_s}s)"
            )
            return self._csv_path

    def _log_event(self, level: str, node: str, message: str) -> None:
        now = time.time()
        ts_str = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]
        elapsed = round(now - self.session_start_ts, 2)
        ev = {"ts": ts_str, "elapsed_s": elapsed, "level": level, "node": node, "message": message}
        self.events.appendleft(ev)
        self._append_log(f"[{ts_str}] (+{elapsed:>7.2f}s) [{level}] [{node}] {message}")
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
            pkt_run = str(pkt.get("run_id", ""))

            # Detect node reboot / new test run
            if pkt["pkt_type"] == "DATA" and pkt_run and node.run_id and pkt_run != node.run_id:
                old_run = node.run_id
                node.reset_for_new_run(pkt_run)
                self._log_event("INFO", addr, f"Nút {addr} khởi động lượt đo mới (run {old_run} → {pkt_run})")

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
            if pkt_run:
                node.run_id = pkt_run

            is_dup = 0
            if pkt["pkt_type"] == "STOP":
                m_val = int(pkt.get("total_sent_m", self.expected_m))
                pdr = round(min(100.0, (node.rx_unique / max(m_val, 1)) * 100.0), 2)
                plr = round(max(0.0, 100.0 - pdr), 2)
                rssi_avg = pkt.get("rssi_avg_dbm")
                if rssi_avg is None:
                    rssi_avg = node.avg_rssi()
                node.stop_summary = {
                    "ts": ts_str,
                    "run_id": pkt_run,
                    "total_sent_m": m_val,
                    "count_rx": node.rx_unique,
                    "ack_rx_count": pkt.get("ack_rx_count", 0),
                    "pdr_pct": pdr,
                    "plr_pct": plr,
                    "rtt_min_ms": pkt.get("rtt_min_ms", 0.0),
                    "rtt_avg_ms": pkt.get("rtt_avg_ms", node.avg_rtt() or 0.0),
                    "rtt_max_ms": pkt.get("rtt_max_ms", 0.0),
                    "rssi_avg_dbm": rssi_avg,
                }
                self._log_event(
                    "SUMMARY", addr,
                    f"GW_SUMMARY {addr}: M={m_val}, RX={node.rx_unique}, PDR={pdr}%, "
                    f"PLR={plr}%, ACK_OK={pkt.get('ack_rx_count', 0)}, "
                    f"RTT(min/avg/max)={node.stop_summary['rtt_min_ms']}/{node.stop_summary['rtt_avg_ms']}/{node.stop_summary['rtt_max_ms']}ms, "
                    f"RSSI_avg={rssi_avg if rssi_avg is not None else 'NA'}dBm"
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
                    if float(rssi) < THRESHOLDS["rssi_low"] and (
                        node.last_rssi is None or node.last_rssi >= THRESHOLDS["rssi_low"]
                    ):
                        self._log_event("WARN", addr, f"RSSI yếu: {float(rssi):.0f} dBm")
                    node.last_rssi = float(rssi)
                    node.rssi_vals.append(float(rssi))
                if rtt is not None and float(rtt) > 0:
                    node.last_rtt = float(rtt)
                    node.rtt_vals.append(float(rtt))

                node.history.append({
                    "t": time_hms,
                    "ts": round(elapsed, 1),
                    "seq": seq,
                    "temp_c": node.last_temp,
                    "rh_pct": node.last_rh,
                    "rssi_dbm": rssi if rssi is not None else node.last_rssi,
                    "rtt_ms": float(rtt) if (rtt is not None and float(rtt) > 0) else None,
                })

            row = {
                "timestamp": ts_str,
                "elapsed_s": elapsed,
                "session": self.session_name,
                "pkt_type": pkt["pkt_type"],
                "run_id": pkt_run,
                "src_addr": addr,
                "src_hex": pkt.get("src_hex", node.hex),
                "sender_addr": pkt.get("sender_addr", ""),
                "sender_hex": pkt.get("sender_hex", ""),
                "dst_addr": pkt.get("dst_addr", "1"),
                "hop_count": pkt.get("hop_count", 0),
                "seq": pkt.get("seq", 0),
                "temp_c": pkt.get("temp_c", "") if pkt.get("temp_c") is not None else "",
                "rh_pct": pkt.get("rh_pct", "") if pkt.get("rh_pct") is not None else "",
                "rssi_dbm": (
                    pkt.get("rssi_dbm") if pkt.get("rssi_dbm") is not None
                    else (pkt.get("rssi_avg_dbm") if pkt.get("rssi_avg_dbm") is not None else "")
                ),
                "prev_rtt_ms": (
                    pkt.get("prev_rtt_ms") if pkt.get("prev_rtt_ms") is not None
                    else (pkt.get("rtt_avg_ms") if pkt.get("rtt_avg_ms") is not None else "")
                ),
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

            if pkt["pkt_type"] == "DATA":
                dup_tag = " [DUP]" if is_dup else ""
                t_txt = f"{row['temp_c']}C" if row["temp_c"] != "" else "NA"
                rh_txt = f"{row['rh_pct']}%" if row["rh_pct"] != "" else "NA"
                rssi_txt = f"{row['rssi_dbm']}dBm" if row["rssi_dbm"] != "" else "NA"
                rtt_txt = f"{row['prev_rtt_ms']}ms" if row["prev_rtt_ms"] != "" else "NA"
                self._append_log(
                    f"[{ts_str}] (+{elapsed:>7.2f}s) [DATA]{dup_tag} "
                    f"src={addr} sender={row['sender_addr']} hop={row['hop_count']} "
                    f"run={pkt_run} seq={row['seq']} | T={t_txt} RH={rh_txt} "
                    f"RSSI={rssi_txt} RTT={rtt_txt} | RX={row['rx_count']}/{row['expected_m']} "
                    f"PDR={row['pdr_pct']}%"
                )

    def check_offline_watchdog(self) -> None:
        """Called every 0.5s to trigger T6 OFFLINE alerts at exact NODE_OFFLINE_S."""
        with self.lock:
            now = time.time()
            for addr, node in self.nodes.items():
                if node.last_seen_ts is None or node.stop_summary is not None:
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
                "log_file": os.path.basename(self._log_path),
                "udp_port": self.udp_port,
                "gateway_target": self.gateway_target,
                "offline_s": self.offline_s,
                "expected_m": self.expected_m,
                "simulate": self.simulate,
                "sim_relay_cut": self.sim_relay_cut,
                "total_udp_rx": self.total_udp_rx,
                "unknown_udp_rx": self.unknown_udp_rx,
                "offline_nodes": offline_nodes,
                "weak_rssi_nodes": [n["addr"] for n in nodes_out if n["rssi_warn"]],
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

    def read_log_bytes(self) -> Tuple[str, bytes]:
        with self.lock:
            fname = os.path.basename(self._log_path)
            if os.path.exists(self._log_path):
                with open(self._log_path, "rb") as f:
                    return fname, f.read()
            return fname, b""


# ==============================================================================
# 5. BACKGROUND THREADS (UDP LISTENER, HELLO KEEPALIVE, WATCHDOG, SIMULATOR)
# ==============================================================================
def bind_udp_socket(host: str, preferred_port: int) -> Tuple[socket.socket, int]:
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        sock.bind((host, preferred_port))
    except OSError as exc:
        print(f"[UDP][WARN] Port {preferred_port} busy ({exc}); falling back to ephemeral port.")
        sock.bind((host, 0))
    actual_port = sock.getsockname()[1]
    return sock, actual_port


def hello_keepalive_loop(sock: socket.socket, gateway_ip: str, gateway_port: int) -> None:
    """Periodically registers this PC's UDP IP:Port with ESP32 Gateway."""
    target = (gateway_ip, gateway_port)
    while True:
        try:
            sock.sendto(WSN_DASHBOARD_HELLO, target)
        except OSError:
            pass
        time.sleep(PING_INTERVAL_S)


def udp_listener_loop(store: DashboardStore, sock: socket.socket) -> None:
    print(f"[UDP] Listening on 0.0.0.0:{store.udp_port} <-> Gateway {store.gateway_target}")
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
    """Sends real Big-Endian 27B DATA (0xD1) & 30B STOP (0xE1) packets over UDP."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    run_id = 0xEE455204
    seq_map = {"1.1": 0, "1.1.1": 0, "1.1.2": 0}
    prev_rtt_map = {"1.1": 0, "1.1.1": 0, "1.1.2": 0}
    base_temp = {"1.1": 27.4, "1.1.1": 25.8, "1.1.2": 26.5}
    base_rh = {"1.1": 64.0, "1.1.1": 68.5, "1.1.2": 66.2}
    base_rssi = {"1.1": -56, "1.1.1": -65, "1.1.2": -69}
    base_rtt = {"1.1": 9.5, "1.1.1": 18.2, "1.1.2": 20.6}
    t0 = time.time()

    print(f"[SIM] Sending Big-Endian 27B/30B firmware packets every {SAMPLE_PERIOD_S}s to 127.0.0.1:{target_port}")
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
                if hop == 2 and random.random() < 0.02:
                    continue
                temp = base_temp[addr] + 0.6 * math.sin(elapsed / 25.0) + random.uniform(-0.12, 0.12)
                rh = base_rh[addr] + 1.5 * math.cos(elapsed / 30.0) + random.uniform(-0.35, 0.35)
                t_raw = max(0, min(65535, int(round((temp + 45.0) * 65535.0 / 175.0))))
                rh_raw = max(0, min(65535, int(round(rh * 65535.0 / 100.0))))
                rssi = int(base_rssi[addr] + random.randint(-3, 3))
                prev_rtt_us = prev_rtt_map[addr]
                next_rtt_ms = max(3.0, base_rtt[addr] + random.uniform(-2.5, 4.0))
                prev_rtt_map[addr] = int(round(next_rtt_ms * 1000.0))

                payload = struct.pack(
                    DATA_STRUCT_FMT,
                    PKT_TYPE_DATA, src_b, sender_b, 0x00, hop,
                    run_id, seq, int(elapsed * 1000), WSN_SAMPLE_SIZE,
                    t_raw, rh_raw, rssi, prev_rtt_us
                )
                sock.sendto(payload, ("127.0.0.1", target_port))

                if hop == 2 and seq % store.expected_m == 0:
                    stop_pkt = struct.pack(
                        STOP_STRUCT_FMT,
                        PKT_TYPE_STOP, src_b, sender_b, 0x00, hop,
                        run_id, store.expected_m, seq,
                        int(round(base_rtt[addr] * 1000.0)),
                        int(round((base_rtt[addr] - 2.0) * 1000.0)),
                        int(round((base_rtt[addr] + 6.0) * 1000.0)),
                        base_rssi[addr],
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
<title>WSN SHT3x Telemetry — Nhiệt độ & Độ ẩm</title>
<style>
  :root {
    --bg-page: #F8FAFC;
    --bg-surface: #FFFFFF;
    --bg-subtle: #F1F5F9;
    --border: #E2E8F0;
    --border-strong: #CBD5E1;
    --ink-primary: #0F172A;
    --ink-secondary: #475569;
    --ink-muted: #64748B;
    --brand-deep: #1E40AF;
    --brand-blue: #3B82F6;
    --brand-soft: #EFF6FF;
    --brand-border: #BFDBFE;
    --ok-bg: #ECFDF5;
    --ok-ink: #047857;
    --ok-border: #A7F3D0;
    --warn-bg: #FFFBEB;
    --warn-ink: #B45309;
    --warn-border: #FDE68A;
    --err-bg: #FEF2F2;
    --err-ink: #B91C1C;
    --err-border: #FECACA;
    --shadow-sm: 0 1px 2px 0 rgba(15, 23, 42, 0.05);
    --shadow-md: 0 4px 6px -1px rgba(15, 23, 42, 0.06), 0 2px 4px -2px rgba(15, 23, 42, 0.04);
  }

  * { box-sizing: border-box; margin: 0; padding: 0; }

  body {
    font-family: -apple-system, BlinkMacSystemFont, "Inter", "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif;
    background-color: var(--bg-page);
    color: var(--ink-primary);
    line-height: 1.5;
    -webkit-font-smoothing: antialiased;
  }

  /* Top SaaS Navigation Bar */
  .navbar {
    background: var(--bg-surface);
    border-bottom: 1px solid var(--border);
    position: sticky;
    top: 0;
    z-index: 30;
    box-shadow: var(--shadow-sm);
  }
  .navbar-inner {
    max-width: 1440px;
    margin: 0 auto;
    padding: 12px 24px;
    display: flex;
    flex-wrap: wrap;
    justify-content: space-between;
    align-items: center;
    gap: 12px;
  }
  .brand {
    display: flex;
    align-items: center;
    gap: 12px;
  }
  .brand-logo {
    width: 38px;
    height: 38px;
    border-radius: 10px;
    background: linear-gradient(135deg, var(--brand-deep), var(--brand-blue));
    color: #FFFFFF;
    display: flex;
    align-items: center;
    justify-content: center;
    font-weight: 800;
    font-size: 15px;
    letter-spacing: -0.5px;
    box-shadow: 0 2px 6px rgba(30, 64, 175, 0.25);
  }
  .brand-text h1 {
    font-size: 17px;
    font-weight: 700;
    color: var(--ink-primary);
    letter-spacing: -0.02em;
  }
  .brand-text .sub {
    font-size: 12px;
    color: var(--ink-muted);
  }

  .nav-actions {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 10px;
  }

  .status-pill {
    display: inline-flex;
    align-items: center;
    gap: 7px;
    padding: 6px 12px;
    border-radius: 999px;
    font-size: 12px;
    font-weight: 600;
    background: var(--brand-soft);
    color: var(--brand-deep);
    border: 1px solid var(--brand-border);
  }
  .status-pill .dot {
    width: 8px;
    height: 8px;
    border-radius: 50%;
    background: var(--brand-blue);
    animation: pulse 1.8s infinite;
  }
  .status-pill.danger {
    background: var(--err-bg);
    color: var(--err-ink);
    border-color: var(--err-border);
  }
  .status-pill.danger .dot {
    background: #DC2626;
  }
  @keyframes pulse {
    0%, 100% { opacity: 1; transform: scale(1); }
    50% { opacity: 0.4; transform: scale(0.85); }
  }

  .btn {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    padding: 7px 14px;
    border-radius: 8px;
    font-size: 13px;
    font-weight: 600;
    cursor: pointer;
    text-decoration: none;
    border: 1px solid transparent;
    transition: all 0.15s ease;
  }
  .btn:active { transform: translateY(1px); }
  .btn-primary {
    background: var(--brand-deep);
    color: #FFFFFF;
    box-shadow: 0 1px 2px rgba(30, 64, 175, 0.25);
  }
  .btn-primary:hover { background: #1D4ED8; }
  .btn-outline {
    background: var(--bg-surface);
    color: var(--ink-primary);
    border-color: var(--border-strong);
  }
  .btn-outline:hover { background: var(--bg-subtle); border-color: var(--brand-blue); color: var(--brand-deep); }
  .btn-danger {
    background: #DC2626;
    color: #FFFFFF;
  }
  .btn-danger:hover { background: #B91C1C; }
  .btn-success {
    background: #059669;
    color: #FFFFFF;
  }
  .btn-success:hover { background: #047857; }

  /* Main Container */
  .container {
    max-width: 1440px;
    margin: 0 auto;
    padding: 20px 24px 36px;
  }

  /* Alert Banners */
  #alertBanner {
    display: none;
    background: var(--err-bg);
    border: 1px solid #F87171;
    border-left: 5px solid #DC2626;
    border-radius: 10px;
    padding: 13px 18px;
    margin-bottom: 16px;
    align-items: center;
    justify-content: space-between;
    box-shadow: var(--shadow-md);
  }
  #alertBanner.show { display: flex; }
  .alert-title { font-size: 14.5px; font-weight: 700; color: #991B1B; }
  .alert-sub { font-size: 12.5px; color: #B91C1C; margin-top: 2px; }
  .alert-clock {
    font-size: 12px; font-weight: 700; color: #991B1B;
    background: #FEE2E2; padding: 4px 10px; border-radius: 6px;
  }

  #rssiBanner {
    display: none;
    background: var(--warn-bg);
    border: 1px solid var(--warn-border);
    border-left: 5px solid #D97706;
    border-radius: 10px;
    padding: 10px 16px;
    margin-bottom: 16px;
    font-size: 13px;
    font-weight: 600;
    color: #92400E;
    box-shadow: var(--shadow-sm);
  }
  #rssiBanner.show { display: block; }

  /* Control / Session Toolbar */
  .toolbar {
    background: var(--bg-surface);
    border: 1px solid var(--border);
    border-radius: 12px;
    padding: 12px 16px;
    margin-bottom: 18px;
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
    box-shadow: var(--shadow-sm);
  }
  .toolbar-group {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 10px;
  }
  .toolbar-group label {
    font-size: 12.5px;
    font-weight: 600;
    color: var(--ink-secondary);
  }
  select, input[type="text"] {
    background: var(--bg-page);
    color: var(--ink-primary);
    border: 1px solid var(--border-strong);
    border-radius: 8px;
    padding: 6px 11px;
    font-size: 13px;
    font-weight: 500;
    outline: none;
    transition: border-color 0.15s, box-shadow 0.15s;
  }
  select:focus, input[type="text"]:focus {
    background: #FFFFFF;
    border-color: var(--brand-blue);
    box-shadow: 0 0 0 3px rgba(59, 130, 246, 0.15);
  }
  .meta-chip {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    background: var(--bg-subtle);
    border: 1px solid var(--border);
    padding: 5px 10px;
    border-radius: 7px;
    font-size: 12px;
    color: var(--ink-secondary);
  }
  .meta-chip strong { color: var(--brand-deep); font-weight: 700; }

  /* Node Cards Grid */
  .nodes-grid {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(300px, 1fr));
    gap: 16px;
    margin-bottom: 18px;
  }
  .node-card {
    background: var(--bg-surface);
    border: 1px solid var(--border);
    border-radius: 12px;
    padding: 18px;
    box-shadow: var(--shadow-sm);
    transition: transform 0.15s ease, box-shadow 0.15s ease, border-color 0.2s ease;
  }
  .node-card:hover {
    box-shadow: var(--shadow-md);
    border-color: var(--brand-border);
  }
  .node-card.offline {
    border: 1.5px solid #EF4444;
    background: linear-gradient(180deg, #FEF2F2 0%, #FFFFFF 45%);
    box-shadow: 0 4px 14px rgba(220, 38, 38, 0.12);
  }
  .node-card.rssi-warn {
    border: 1.5px solid #F59E0B;
  }

  .node-head {
    display: flex;
    justify-content: space-between;
    align-items: flex-start;
    margin-bottom: 14px;
  }
  .node-title-wrap {
    display: flex;
    align-items: center;
    gap: 9px;
  }
  .node-dot {
    width: 11px;
    height: 11px;
    border-radius: 50%;
    flex-shrink: 0;
  }
  .node-name {
    font-size: 15px;
    font-weight: 700;
    color: var(--ink-primary);
    line-height: 1.2;
  }
  .node-role {
    font-size: 11.5px;
    color: var(--ink-muted);
    margin-top: 2px;
  }

  .badge {
    padding: 3px 9px;
    border-radius: 999px;
    font-size: 11px;
    font-weight: 700;
    letter-spacing: 0.03em;
    text-transform: uppercase;
  }
  .badge-online  { background: var(--ok-bg); color: var(--ok-ink); border: 1px solid var(--ok-border); }
  .badge-offline { background: #DC2626; color: #FFFFFF; }
  .badge-stopped { background: var(--warn-bg); color: var(--warn-ink); border: 1px solid var(--warn-border); }
  .badge-wait    { background: var(--bg-subtle); color: var(--ink-muted); border: 1px solid var(--border); }

  .kpi-grid {
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: 12px;
    margin-bottom: 12px;
  }
  .kpi-box {
    background: var(--bg-page);
    border: 1px solid var(--border);
    border-radius: 10px;
    padding: 12px 14px;
  }
  .kpi-label {
    font-size: 11.5px;
    font-weight: 600;
    color: var(--ink-muted);
    text-transform: uppercase;
    letter-spacing: 0.03em;
    margin-bottom: 4px;
  }
  .kpi-value {
    font-size: 28px;
    font-weight: 800;
    font-variant-numeric: tabular-nums;
    letter-spacing: -0.02em;
    line-height: 1.1;
  }
  .kpi-value.temp { color: var(--ink-primary); }
  .kpi-value.rh   { color: var(--brand-deep); }
  .kpi-unit {
    font-size: 13px;
    font-weight: 600;
    color: var(--ink-muted);
    margin-left: 2px;
  }

  .node-foot {
    display: flex;
    justify-content: space-between;
    align-items: center;
    font-size: 12px;
    color: var(--ink-muted);
    padding-top: 8px;
    border-top: 1px solid var(--bg-subtle);
  }
  .node-alert-tag {
    margin-top: 10px;
    font-size: 12px;
    font-weight: 600;
    padding: 6px 10px;
    border-radius: 7px;
    background: var(--warn-bg);
    color: var(--warn-ink);
    border: 1px solid var(--warn-border);
  }
  .node-card.offline .node-alert-tag {
    background: #FEE2E2;
    color: #991B1B;
    border-color: #FCA5A5;
  }

  /* Charts Section */
  .charts-grid {
    display: grid;
    grid-template-columns: repeat(2, 1fr);
    gap: 16px;
    margin-bottom: 18px;
  }
  @media (max-width: 960px) { .charts-grid { grid-template-columns: 1fr; } }

  .card {
    background: var(--bg-surface);
    border: 1px solid var(--border);
    border-radius: 12px;
    padding: 18px;
    box-shadow: var(--shadow-sm);
  }
  .card-head {
    display: flex;
    flex-wrap: wrap;
    justify-content: space-between;
    align-items: center;
    gap: 8px;
    margin-bottom: 14px;
    padding-bottom: 10px;
    border-bottom: 1px solid var(--bg-subtle);
  }
  .card-title {
    font-size: 14px;
    font-weight: 700;
    color: var(--ink-primary);
    display: flex;
    align-items: center;
    gap: 8px;
  }
  .card-title::before {
    content: "";
    width: 4px;
    height: 15px;
    border-radius: 2px;
    background: var(--brand-blue);
    display: inline-block;
  }
  .legend {
    display: flex;
    flex-wrap: wrap;
    gap: 12px;
    font-size: 12px;
    font-weight: 500;
    color: var(--ink-secondary);
  }
  .legend-item {
    display: inline-flex;
    align-items: center;
    gap: 6px;
  }
  canvas.chart {
    width: 100%;
    height: 280px;
    display: block;
  }

  /* Bottom Grid: Table & Event Log */
  .bottom-grid {
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: 16px;
  }
  @media (max-width: 960px) { .bottom-grid { grid-template-columns: 1fr; } }

  .table-wrap {
    overflow-x: auto;
    max-height: 280px;
    overflow-y: auto;
    border: 1px solid var(--border);
    border-radius: 8px;
  }
  table {
    width: 100%;
    border-collapse: collapse;
    font-size: 13px;
    font-variant-numeric: tabular-nums;
  }
  th {
    text-align: left;
    padding: 9px 12px;
    background: var(--bg-page);
    color: var(--ink-secondary);
    font-size: 11.5px;
    font-weight: 700;
    text-transform: uppercase;
    letter-spacing: 0.03em;
    border-bottom: 1px solid var(--border);
    position: sticky;
    top: 0;
  }
  td {
    padding: 8px 12px;
    border-bottom: 1px solid var(--bg-subtle);
    color: var(--ink-primary);
    white-space: nowrap;
  }
  tbody tr:hover td {
    background: var(--brand-soft);
  }

  .ev-list {
    max-height: 280px;
    overflow-y: auto;
    display: flex;
    flex-direction: column;
    gap: 8px;
  }
  .ev-item {
    font-size: 12.5px;
    padding: 9px 12px;
    border-radius: 8px;
    background: var(--bg-page);
    border: 1px solid var(--border);
    border-left: 4px solid var(--brand-blue);
    color: var(--ink-primary);
  }
  .ev-item.OFFLINE {
    background: var(--err-bg);
    border-color: var(--err-border);
    border-left-color: #DC2626;
    color: #991B1B;
  }
  .ev-item.RECOVERY {
    background: var(--ok-bg);
    border-color: var(--ok-border);
    border-left-color: #059669;
    color: #065F46;
  }
  .ev-item.WARN {
    background: var(--warn-bg);
    border-color: var(--warn-border);
    border-left-color: #D97706;
    color: #92400E;
  }
  .ev-meta {
    font-size: 11px;
    color: var(--ink-muted);
    margin-bottom: 2px;
    font-weight: 500;
  }
</style>
</head>
<body>

<header class="navbar">
  <div class="navbar-inner">
    <div class="brand">
      <div class="brand-logo">WSN</div>
      <div class="brand-text">
        <h1>WSN</h1>
        <div class="sub">Giám sát Nhiệt độ &amp; Độ ẩm đa nút </div>
      </div>
    </div>
    <div class="nav-actions">
      <div class="status-pill" id="livePill"><span class="dot"></span><span id="liveText">LIVE UDP</span></div>
      <button class="btn btn-danger" id="simCutBtn" style="display:none" onclick="toggleSimCut()">⚡ Mô phỏng: Ngắt Relay 1.1</button>
      <a class="btn btn-outline" href="/download.log">Tải log</a>
      <a class="btn btn-outline" href="/download.csv" id="dlCsvBtn">⬇ Xuất CSV</a>
    </div>
  </div>
</header>

<main class="container">
  <div id="alertBanner">
    <div>
      <div class="alert-title" id="alertBannerTitle"> CẢNH BÁO MẤT KẾT NỐI NÚT (OFFLINE)</div>
      <div class="alert-sub" id="alertBannerSub">Phát hiện mất tín hiệu vượt ngưỡng 20s</div>
    </div>
    <div class="alert-clock" id="alertBannerClock"></div>
  </div>

  <div id="rssiBanner"></div>

  <div class="toolbar">
    <div class="toolbar-group">
      <label for="presetSelect">Phiên đo:</label>
      <select id="presetSelect" onchange="document.getElementById('sessionInput').value = this.value"></select>
      <label for="sessionInput">Tên file CSV:</label>
      <input type="text" id="sessionInput" value="T3" style="width:150px" />
      <label for="mInput">M (gói)</label>
      <input type="number" id="mInput" value="100" min="1" max="10000" style="width:82px;padding:8px" />
      <button class="btn btn-primary" onclick="startSession()">▶ Bắt đầu phiên mới</button>
    </div>
    <div class="toolbar-group">
      <span class="meta-chip">File lưu trữ: <strong id="activeCsvLabel">T3.csv</strong></span>
      <span class="meta-chip">Cập nhật: <strong id="serverClock">--:--:--</strong></span>
    </div>
  </div>

  <section class="nodes-grid" id="nodesGrid"></section>

  <section class="charts-grid">
    <div class="card">
      <div class="card-head">
        <span class="card-title">Biểu đồ Nhiệt độ (°C)</span>
        <div class="legend" id="legendTemp"></div>
      </div>
      <canvas id="chartTemp" class="chart"></canvas>
    </div>
    <div class="card">
      <div class="card-head">
        <span class="card-title">Biểu đồ Độ ẩm (% RH)</span>
        <div class="legend" id="legendRh"></div>
      </div>
      <canvas id="chartRh" class="chart"></canvas>
    </div>
  </section>

  <details id="network" class="card" style="margin-bottom:20px">
    <summary style="cursor:pointer;font-weight:700">Thông số mạng · PDR, PLR, RSSI và RTT</summary>
    <div class="table-wrap"><table>
      <thead><tr><th>Nút</th><th>Qua</th><th>Hop</th><th>RX/M</th><th>Trùng</th><th>PDR</th><th>PLR</th><th>RSSI TB</th><th>RTT TB</th></tr></thead>
      <tbody id="metrics"></tbody>
    </table></div>
    <div class="charts-grid">
      <div><strong>RSSI (dBm)</strong><div class="legend" id="legendRssi"></div><canvas class="chart" id="chartRssi"></canvas></div>
      <div><strong>RTT (ms)</strong><div class="legend" id="legendRtt"></div><canvas class="chart" id="chartRtt"></canvas></div>
    </div>
  </details>
  <section class="bottom-grid">
    <div class="card">
      <div class="card-head">
        <span class="card-title">Dữ liệu đo gần nhất</span>
        <span style="font-size:12px;color:var(--ink-muted)">30 gói gần nhất</span>
      </div>
      <div class="table-wrap">
        <table>
          <thead>
            <tr>
              <th>Thời gian</th>
              <th>Nút cảm biến</th>
              <th>Nhiệt độ</th>
              <th>Độ ẩm</th>
            </tr>
          </thead>
          <tbody id="pktBody"></tbody>
        </table>
      </div>
    </div>

    <div class="card">
      <div class="card-head">
        <span class="card-title">Nhật ký Cảnh báo &amp; Sự kiện</span>
      </div>
      <div class="ev-list" id="eventsList"></div>
    </div>
  </section>
</main>

<script>
let presetsLoaded = false;

// Bảng màu line chart tinh chỉnh hài hòa trên nền trắng #FFFFFF
const CHART_COLORS = {
  "1.1":   "#1E40AF", // Deep Blue
  "1.1.1": "#3B82F6", // Bright SaaS Blue
  "1.1.2": "#0D9488", // Teal
  "1.2":   "#6366F1"  // Indigo
};

function getNodeColor(n) {
  return CHART_COLORS[n.addr] || n.color || "#3B82F6";
}

function drawMultiLineChart(canvasId, nodes, field, fixedMin, fixedMax, thresholdVal) {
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

  const padL = 50, padR = 16, padT = 14, padB = 26;
  const plotW = W - padL - padR;
  const plotH = H - padT - padB;

  ctx.clearRect(0, 0, W, H);

  let allVals = [];
  const series = [];
  for (const n of nodes) {
    const pts = (n.history || []).filter(p => p[field] !== null && p[field] !== undefined);
    if (pts.length > 0) {
      series.push({ node: n, color: getNodeColor(n), pts });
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

  const gridSteps = 5;
  ctx.font = "11px -apple-system, BlinkMacSystemFont, sans-serif";
  ctx.textAlign = "right";
  ctx.textBaseline = "middle";
  for (let i = 0; i <= gridSteps; i++) {
    const frac = i / gridSteps;
    const y = padT + plotH * (1 - frac);
    const val = yMin + (yMax - yMin) * frac;
    ctx.strokeStyle = "#E2E8F0";
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(padL, y);
    ctx.lineTo(W - padR, y);
    ctx.stroke();

    ctx.fillStyle = "#64748B";
    ctx.fillText(val.toFixed(1), padL - 8, y);
  }

  if (thresholdVal !== null && thresholdVal !== undefined && thresholdVal >= yMin && thresholdVal <= yMax) {
    const ty = padT + (1 - (thresholdVal - yMin) / (yMax - yMin)) * plotH;
    ctx.save();
    ctx.setLineDash([5, 4]);
    ctx.strokeStyle = "rgba(220, 38, 38, 0.55)";
    ctx.lineWidth = 1.3;
    ctx.beginPath();
    ctx.moveTo(padL, ty);
    ctx.lineTo(W - padR, ty);
    ctx.stroke();
    ctx.restore();
  }

  if (series.length === 0) {
    ctx.fillStyle = "#94A3B8";
    ctx.font = "13px -apple-system, BlinkMacSystemFont, sans-serif";
    ctx.textAlign = "center";
    ctx.fillText("Đang chờ dữ liệu…", padL + plotW / 2, padT + plotH / 2);
    return;
  }

  let minTs = Infinity, maxTs = -Infinity;
  for (const s of series) {
    for (const p of s.pts) {
      if (p.ts < minTs) minTs = p.ts;
      if (p.ts > maxTs) maxTs = p.ts;
    }
  }
  if (maxTs <= minTs) maxTs = minTs + 2;

  ctx.textAlign = "center";
  ctx.textBaseline = "top";
  const xTicks = 5;
  for (let i = 0; i <= xTicks; i++) {
    const frac = i / xTicks;
    const x = padL + plotW * frac;
    const tSec = minTs + (maxTs - minTs) * frac;
    ctx.fillStyle = "#64748B";
    ctx.fillText(tSec.toFixed(0) + "s", x, H - padB + 8);
  }

  for (const s of series) {
    ctx.strokeStyle = s.color;
    ctx.lineWidth = 2.4;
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

    ctx.fillStyle = "#FFFFFF";
    ctx.strokeStyle = s.color;
    ctx.lineWidth = 2;
    ctx.beginPath();
    ctx.arc(lastX, lastY, 4, 0, Math.PI * 2);
    ctx.fill();
    ctx.stroke();
  }
}

function renderLegend(elId, nodes) {
  const el = document.getElementById(elId);
  if (!el) return;
  el.innerHTML = nodes.map(n =>
    `<span class="legend-item"><span class="node-dot" style="background:${getNodeColor(n)};width:9px;height:9px"></span>${n.addr}</span>`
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

  document.getElementById("activeCsvLabel").textContent = data.csv_file;
  document.getElementById("serverClock").textContent = data.server_time;

  const simBtn = document.getElementById("simCutBtn");
  if (data.simulate) {
    simBtn.style.display = "inline-flex";
    if (data.sim_relay_cut) {
      simBtn.className = "btn btn-success";
      simBtn.textContent = "🔌 Mô phỏng: Cắm lại Relay 1.1";
    } else {
      simBtn.className = "btn btn-danger";
      simBtn.textContent = "⚡ Mô phỏng: Ngắt Relay 1.1";
    }
  }

  // Banner cảnh báo mất nút (OFFLINE)
  const banner = document.getElementById("alertBanner");
  const pill = document.getElementById("livePill");
  const liveText = document.getElementById("liveText");
  if (data.offline_nodes && data.offline_nodes.length > 0) {
    banner.classList.add("show");
    document.getElementById("alertBannerTitle").textContent =
      `🚨 CẢNH BÁO OFFLINE: Mất tín hiệu từ nút ${data.offline_nodes.join(", ")}`;
    document.getElementById("alertBannerSub").textContent =
      `Đã vượt ngưỡng ${data.offline_s.toFixed(0)}s. Vui lòng kiểm tra nguồn hoặc kết nối của nút!`;
    document.getElementById("alertBannerClock").textContent = data.server_time;
    pill.classList.add("danger");
    liveText.textContent = `ALERT: ${data.offline_nodes.length} OFFLINE`;
  } else {
    banner.classList.remove("show");
    pill.classList.remove("danger");
    liveText.textContent = data.simulate ? "SIMULATION LIVE" : (data.total_udp_rx ? "Đã nhận UDP" : "Chờ dữ liệu UDP");
  }

  // Banner cảnh báo RSSI yếu
  const rssiBanner = document.getElementById("rssiBanner");
  if (data.weak_rssi_nodes && data.weak_rssi_nodes.length > 0) {
    rssiBanner.classList.add("show");
    rssiBanner.textContent =
      `⚠ CẢNH BÁO TÍN HIỆU RSSI YẾU (< ${data.thresholds.rssi_low} dBm): ${data.weak_rssi_nodes.join(" • ")}`;
  } else {
    rssiBanner.classList.remove("show");
  }

  // Thẻ Node
  const grid = document.getElementById("nodesGrid");
  grid.innerHTML = data.nodes.map(n => {
    const isOff = n.status === "OFFLINE";
    const isRssiWarn = !isOff && n.rssi_warn;
    const badgeCls = isOff ? "badge-offline"
      : (n.status === "ONLINE" ? "badge-online"
      : (n.status === "STOPPED" ? "badge-stopped" : "badge-wait"));
    const ageTxt = n.last_seen_age_s !== null ? `${n.last_seen_age_s.toFixed(1)}s trước` : "Chưa có dữ liệu";
    const alertHtml = n.alerts && n.alerts.length
      ? `<div class="node-alert-tag">⚠ ${n.alerts.join(" • ")}</div>`
      : "";
    const dotColor = getNodeColor(n);
    return `
      <div class="node-card ${isOff ? "offline" : (isRssiWarn ? "rssi-warn" : "")}">
        <div class="node-head">
          <div class="node-title-wrap">
            <span class="node-dot" style="background:${dotColor}"></span>
            <div>
              <div class="node-name">${n.label}</div>
              <div class="node-role">${n.role}</div>
            </div>
          </div>
          <span class="badge ${badgeCls}">${n.status}</span>
        </div>
        <div class="kpi-grid">
          <div class="kpi-box">
            <div class="kpi-label">Nhiệt độ</div>
            <div><span class="kpi-value temp">${fmt(n.last_temp, 2)}</span><span class="kpi-unit">°C</span></div>
          </div>
          <div class="kpi-box">
            <div class="kpi-label">Độ ẩm</div>
            <div><span class="kpi-value rh">${fmt(n.last_rh, 2)}</span><span class="kpi-unit">%RH</span></div>
          </div>
        </div>
        <div class="node-foot">
          <span>Trạng thái truyền</span>
          <span>Cập nhật: <strong style="color:${isOff ? '#DC2626' : '#0F172A'}">${ageTxt}</strong></span>
        </div>
        ${alertHtml}
      </div>
    `;
  }).join("");

  renderLegend("legendTemp", data.nodes);
  renderLegend("legendRh", data.nodes);

  drawMultiLineChart("chartTemp", data.nodes, "temp_c", null, null, data.thresholds.temp_high);
  drawMultiLineChart("chartRh", data.nodes, "rh_pct", null, null, data.thresholds.rh_high);

  if (document.getElementById("network").open) {
    document.getElementById("metrics").innerHTML = data.nodes.map(n => `
      <tr><td>${n.addr}</td><td>${n.sender_addr || "—"}</td><td>${n.hop_count || "—"}</td>
      <td>${n.rx_unique}/${n.expected_m}</td><td>${n.dup_count}</td>
      <td>${fmt(n.pdr_pct,2,"%")}</td><td>${fmt(n.plr_pct,2,"%")}</td>
      <td>${fmt(n.avg_rssi,1," dBm")}</td><td>${fmt(n.avg_rtt,2," ms")}</td></tr>`).join("");
    renderLegend("legendRssi", data.nodes);
    renderLegend("legendRtt", data.nodes);
    drawMultiLineChart("chartRssi", data.nodes, "rssi_dbm", null, null, data.thresholds.rssi_low);
    drawMultiLineChart("chartRtt", data.nodes, "rtt_ms", 0, null, null);
  }
  const tbody = document.getElementById("pktBody");
  tbody.innerHTML = (data.recent_packets || []).map(p => `
    <tr>
      <td>${(p.timestamp || "").split(" ")[1] || p.timestamp}</td>
      <td><strong style="color:var(--brand-deep)">${p.src_addr}</strong></td>
      <td style="font-weight:700">${p.temp_c !== "" ? fmt(p.temp_c, 2, " °C") : "--"}</td>
      <td style="color:var(--brand-blue);font-weight:700">${p.rh_pct !== "" ? fmt(p.rh_pct, 2, " %") : "--"}</td>
    </tr>
  `).join("");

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
    if (!r.ok) throw Error(r.status);
    renderState(await r.json());
  } catch (e) {
    document.getElementById("liveText").textContent = "Mất kết nối Dashboard";
    console.error(e);
  }
}

async function startSession() {
  const name = document.getElementById("sessionInput").value.trim() || "T3";
  const input = document.getElementById("mInput");
  if (!input.reportValidity() || !input.value) return;
  if (!confirm("Bắt đầu phiên " + name + "? Nếu trùng tên, CSV và log cũ sẽ bị ghi đè.")) return;
  const response = await fetch("/api/session", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ session: name, expected_m: input.valueAsNumber })
  });
  if (!response.ok) return alert("Không thể bắt đầu phiên đo.");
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
            return

        def _send(
            self,
            code: int,
            body: bytes,
            content_type: str,
            extra_headers: Optional[Dict[str, str]] = None,
        ) -> None:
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
                    200,
                    content,
                    "text/csv; charset=utf-8",
                    extra_headers={"Content-Disposition": f'attachment; filename="{fname}"'},
                )
            elif parsed.path == "/download.log":
                fname, content = store.read_log_bytes()
                self._send(
                    200,
                    content,
                    "text/plain; charset=utf-8",
                    extra_headers={"Content-Disposition": f'attachment; filename="{fname}"'},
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
    default_data_dir = str(Path(__file__).resolve().parent / "data")
    parser = argparse.ArgumentParser(description="WSN SHT3x Multi-Node Live Dashboard (2-Hop Tree)")
    parser.add_argument("--udp-host", default="0.0.0.0", help="UDP bind host (default: 0.0.0.0)")
    parser.add_argument("--udp-port", type=int, default=PC_LISTEN_PORT, help=f"PC UDP listen port (default: {PC_LISTEN_PORT})")
    parser.add_argument("--gateway-ip", default=GATEWAY_IP, help=f"Gateway SoftAP IP (default: {GATEWAY_IP})")
    parser.add_argument("--gateway-port", type=int, default=GATEWAY_LISTEN_PORT, help=f"Gateway UDP port (default: {GATEWAY_LISTEN_PORT})")
    parser.add_argument("--http-host", default="127.0.0.1", help="HTTP bind host (default: 127.0.0.1)")
    parser.add_argument("--http-port", type=int, default=8888, help="HTTP dashboard port (default: 8888)")
    parser.add_argument("--data-dir", default=default_data_dir, help="Directory for auto-logged CSV files")
    parser.add_argument("--session", default="T3", help="Initial CSV session name (default: T3)")
    parser.add_argument("--offline-sec", type=float, default=NODE_OFFLINE_S, help=f"NODE_OFFLINE_S timeout (default: {NODE_OFFLINE_S})")
    parser.add_argument("--expected-m", type=int, default=DEFAULT_EXPECTED_M, help=f"Expected packets M per run (default: {DEFAULT_EXPECTED_M})")
    parser.add_argument("--simulate", action="store_true", help="Run built-in 3-node Big-Endian 27B/30B UDP simulator")
    args = parser.parse_args()

    udp_sock, actual_udp_port = bind_udp_socket(args.udp_host, args.udp_port)
    store = DashboardStore(
        data_dir=args.data_dir,
        offline_s=args.offline_sec,
        expected_m=args.expected_m,
        udp_port=actual_udp_port,
        gateway_target=f"{args.gateway_ip}:{args.gateway_port}",
        simulate=args.simulate,
    )
    store.start_new_session(args.session, expected_m=args.expected_m, overwrite=False)

    threading.Thread(target=udp_listener_loop, args=(store, udp_sock), daemon=True).start()
    threading.Thread(target=watchdog_loop, args=(store,), daemon=True).start()
    if args.simulate:
        threading.Thread(target=simulator_loop, args=(store, actual_udp_port), daemon=True).start()
    else:
        threading.Thread(
            target=hello_keepalive_loop,
            args=(udp_sock, args.gateway_ip, args.gateway_port),
            daemon=True,
        ).start()

    server = ThreadingHTTPServer((args.http_host, args.http_port), make_handler(store))
    print(f"[WEB] Dashboard running at http://{args.http_host}:{args.http_port} (Press Ctrl+C to stop)")
    print(f"[CFG] NODE_OFFLINE_S = {args.offline_sec}s | Data dir = {store.data_dir}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n[EXIT] Stopping dashboard.")
        server.shutdown()


if __name__ == "__main__":
    main()

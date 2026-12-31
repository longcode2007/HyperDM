"""
HyperNet — Home Connected Device Manager & Two-Way Access Permission Hub.
100% Safe, Legitimate & Local-Only:
- Automatically scans and discovers devices across multiple connection channels in your home:
  1) Wi-Fi / LAN (local private RFC1918 subnet ARP + fast parallel ping + hostname + MAC OUI vendor)
  2) USB / Direct Cable peripherals connected to this PC
  3) Bluetooth paired & connected devices on this PC
  4) Active Network Interfaces & Links (Wi-Fi SSID, band 2.4/5GHz, signal %, link speed Mbps, Gateway IP)
- Per-device management & two-way consent permissions (PC-side + Device-side):
  - Trust states: trusted | pending | restricted | blocked
  - Per-device permissions: allow_pc_access, allow_download_send, allow_notes_view, bandwidth_tier
  - Built-in optional LAN Two-Way Pairing Hub (port 8768, off/on by user) with 6-digit PIN + QR code so
    phones/tablets/laptops in the home can explicitly confirm & grant/revoke pairing on the device itself!
  - Legitimate diagnostics: Ping latency test, Wake-on-LAN (Magic Packet), Router Admin shortcut,
    Auto-Scan new-device alerts & full connection event log.
"""
from __future__ import annotations

import asyncio
import datetime
import http.server
import ipaddress
import json
import os
import re
import secrets
import socket
import subprocess
import sys
import threading
import time
import urllib.parse
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable, Optional

from .config import DATA_DIR

NET_DIR = DATA_DIR / "home_devices"
NET_DIR.mkdir(parents=True, exist_ok=True)
NET_DB_FILE = NET_DIR / "devices_db.json"

PAIRING_HUB_PORT = 8768

DEFAULT_NET_CONFIG: dict[str, Any] = {
    "auto_scan_enabled": True,
    "auto_scan_interval_sec": 60,
    "alert_on_new_device": True,
    "default_new_device_policy": "pending",  # pending | trusted | restricted
    "pairing_hub_enabled": False,
    "pairing_hub_port": PAIRING_HUB_PORT,
    "require_pin": True,
}

# Compact OUI (first 3 MAC octets) -> Vendor & Device Hint
OUI_VENDORS: dict[str, tuple[str, str]] = {
    "00:1A:2B": ("Ayecom / Router", "router"),
    "B0:BE:76": ("TP-Link", "router"),
    "50:C7:BF": ("TP-Link", "router"),
    "C0:25:E9": ("TP-Link", "router"),
    "98:DA:C4": ("TP-Link", "router"),
    "14:EB:B6": ("TP-Link", "router"),
    "E8:DE:27": ("TP-Link", "router"),
    "F4:F2:6D": ("TP-Link", "router"),
    "04:95:E6": ("Tenda", "router"),
    "C8:3A:35": ("Tenda", "router"),
    "D8:32:14": ("Tenda", "router"),
    "00:1E:58": ("D-Link", "router"),
    "1C:7E:E5": ("D-Link", "router"),
    "2C:B0:5D": ("Netgear", "router"),
    "A0:40:A0": ("Netgear", "router"),
    "04:D4:C4": ("ASUS", "router"),
    "1C:87:2C": ("ASUS", "router"),
    "F0:2F:74": ("ASUS", "pc"),
    "28:6C:07": ("Xiaomi", "phone"),
    "64:09:80": ("Xiaomi", "iot"),
    "78:11:DC": ("Xiaomi", "iot"),
    "34:CE:00": ("Xiaomi", "phone"),
    "50:8F:4C": ("Xiaomi", "phone"),
    "7C:1D:D9": ("Huawei", "router"),
    "48:46:FB": ("Huawei", "router"),
    "00:E0:FC": ("Huawei", "router"),
    "E0:24:7F": ("Huawei / ZTE", "router"),
    "54:22:F8": ("ZTE / VNPT / Viettel", "router"),
    "70:9F:2D": ("ZTE Router", "router"),
    "F8:E9:03": ("FPT / DZS Router", "router"),
    "00:1C:B3": ("Apple", "phone"),
    "3C:15:C2": ("Apple", "pc"),
    "F0:18:98": ("Apple", "phone"),
    "A4:83:E7": ("Apple", "pc"),
    "D0:25:98": ("Apple", "phone"),
    "28:CF:E9": ("Apple", "phone"),
    "AC:BC:32": ("Apple", "phone"),
    "00:26:37": ("Samsung", "phone"),
    "38:AA:3C": ("Samsung", "phone"),
    "5C:0A:5B": ("Samsung", "phone"),
    "94:35:0A": ("Samsung", "tv"),
    "CC:07:AB": ("Samsung", "phone"),
    "D0:22:BE": ("Samsung", "phone"),
    "A0:39:F7": ("LG Electronics", "tv"),
    "14:C9:13": ("LG Smart TV", "tv"),
    "00:1D:BA": ("Sony", "tv"),
    "AC:9B:0A": ("Sony", "tv"),
    "2C:8A:72": ("OPPO / Realme", "phone"),
    "A4:3B:FA": ("OPPO", "phone"),
    "10:2A:B3": ("Vivo", "phone"),
    "D4:6E:0E": ("TP-Link", "router"),
    "B8:27:EB": ("Raspberry Pi", "iot"),
    "DC:A6:32": ("Raspberry Pi", "iot"),
    "24:0A:C4": ("Espressif IoT", "iot"),
    "30:AE:A4": ("Espressif IoT", "iot"),
    "A4:CF:12": ("Espressif IoT", "iot"),
    "5C:CF:7F": ("Espressif SmartHome", "iot"),
    "D8:F1:5B": ("Tuya / SmartHome", "iot"),
    "00:50:56": ("VMware Virtual", "pc"),
    "08:00:27": ("VirtualBox", "pc"),
    "00:15:5D": ("Microsoft Hyper-V", "pc"),
    "3C:97:0E": ("Intel / Lenovo", "pc"),
    "A4:4C:C8": ("Dell", "pc"),
    "18:03:73": ("Dell", "pc"),
    "3C:D9:2B": ("HP", "pc"),
    "00:21:6A": ("Intel Wi-Fi", "pc"),
    "80:86:F2": ("Intel Wi-Fi", "pc"),
    "E8:6A:64": ("Realtek / Laptop", "pc"),
    "00:E0:4C": ("Realtek NIC", "pc"),
    "4C:CC:6A": ("MSI / PC", "pc"),
    "70:85:C2": ("ASRock / PC", "pc"),
}

BANDWIDTH_TIERS = [
    {"id": "high", "name": "🚀 Ưu tiên cao (5GHz / LAN tốc độ cao)"},
    {"id": "standard", "name": "⚖️ Tiêu chuẩn (Mặc định gia đình)"},
    {"id": "eco", "name": "🐢 Tiết kiệm (IoT / SmartHome / 2.4GHz)"},
]


def _run_silent(cmd: list[str], timeout: int = 8) -> str:
    flags = 0x08000000 if sys.platform == "win32" else 0
    try:
        r = subprocess.run(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            errors="ignore",
            timeout=timeout,
            creationflags=flags,
        )
        return r.stdout or ""
    except Exception:
        return ""


def _normalize_mac(mac: str) -> str:
    clean = re.sub(r"[^0-9a-fA-F]", "", mac or "").upper()
    if len(clean) != 12:
        return ""
    return ":".join(clean[i : i + 2] for i in range(0, 12, 2))


def _lookup_vendor(mac: str) -> tuple[str, str]:
    m = _normalize_mac(mac)
    if not m:
        return ("Không rõ hãng", "unknown")
    prefix = m[:8]
    if prefix in OUI_VENDORS:
        return OUI_VENDORS[prefix]
    # Locally-administered randomized MAC (common on modern iOS/Android phones!)
    try:
        first_octet = int(m[:2], 16)
        if (first_octet & 0x02) and not (first_octet & 0x01):
            return ("MAC ngẫu nhiên (Điện thoại mới)", "phone")
    except Exception:
        pass
    return ("Thiết bị mạng", "unknown")


def _get_local_network_info() -> dict[str, Any]:
    """Detect active local LAN IPv4, gateway, subnet, and Windows Wi-Fi/Ethernet link metrics."""
    local_ip = "127.0.0.1"
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        local_ip = s.getsockname()[0]
        s.close()
    except Exception:
        try:
            local_ip = socket.gethostbyname(socket.gethostname())
        except Exception:
            pass

    gateway = ""
    subnet_mask = "255.255.255.0"
    active_channel = "LAN / Ethernet"
    adapters: list[dict[str, Any]] = []

    ipcfg = _run_silent(["ipconfig", "/all"], timeout=5)
    cur_name = ""
    cur_info: dict[str, Any] = {}
    for raw in ipcfg.splitlines():
        line = raw.rstrip()
        if line and not line.startswith(" ") and line.endswith(":"):
            if cur_name and cur_info.get("ip"):
                adapters.append(cur_info)
            cur_name = line[:-1].strip()
            cur_info = {
                "name": cur_name,
                "channel": "Wi-Fi" if ("wi-fi" in cur_name.lower() or "wireless" in cur_name.lower() or "wlan" in cur_name.lower()) else "Ethernet",
                "ip": "",
                "mac": "",
                "gateway": "",
                "mask": "255.255.255.0",
            }
            continue
        if not cur_name:
            continue
        if "IPv4 Address" in line or "IPv4" in line:
            m = re.search(r"(\d+\.\d+\.\d+\.\d+)", line)
            if m:
                cur_info["ip"] = m.group(1)
        elif "Subnet Mask" in line:
            m = re.search(r"(\d+\.\d+\.\d+\.\d+)", line)
            if m:
                cur_info["mask"] = m.group(1)
        elif "Default Gateway" in line:
            m = re.search(r"(\d+\.\d+\.\d+\.\d+)", line)
            if m:
                cur_info["gateway"] = m.group(1)
        elif "Physical Address" in line:
            m = re.search(r"([0-9A-Fa-f]{2}(?:-[0-9A-Fa-f]{2}){5})", line)
            if m:
                cur_info["mac"] = _normalize_mac(m.group(1))
    if cur_name and cur_info.get("ip"):
        adapters.append(cur_info)

    local_mac = ""
    for ad in adapters:
        if ad.get("ip") == local_ip:
            gateway = ad.get("gateway") or gateway
            subnet_mask = ad.get("mask") or subnet_mask
            active_channel = ad.get("channel") or active_channel
            local_mac = ad.get("mac") or ""
            break
    if not gateway and adapters:
        for ad in adapters:
            if ad.get("gateway"):
                gateway = ad["gateway"]
                break

    # Wi-Fi link details (SSID, band, speed, signal %) via netsh (read-only status!)
    wifi_info: dict[str, Any] = {}
    if sys.platform == "win32":
        wlan = _run_silent(["netsh", "wlan", "show", "interfaces"], timeout=4)
        for line in wlan.splitlines():
            if ":" not in line:
                continue
            k, v = [p.strip() for p in line.split(":", 1)]
            kl = k.lower()
            if kl == "ssid" and v:
                wifi_info["ssid"] = v
            elif kl == "radio type":
                wifi_info["radio"] = v
            elif kl == "band":
                wifi_info["band"] = v
            elif kl == "channel":
                wifi_info["wifi_channel"] = v
            elif kl.startswith("receive rate"):
                wifi_info["rx_mbps"] = v
            elif kl.startswith("transmit rate"):
                wifi_info["tx_mbps"] = v
            elif kl == "signal":
                wifi_info["signal"] = v
            elif kl == "state":
                wifi_info["state"] = v

    cidr = ""
    try:
        net = ipaddress.IPv4Network(f"{local_ip}/{subnet_mask}", strict=False)
        if net.is_private:
            cidr = str(net)
    except Exception:
        pass

    return {
        "hostname": socket.gethostname(),
        "local_ip": local_ip,
        "local_mac": local_mac,
        "gateway_ip": gateway,
        "subnet_mask": subnet_mask,
        "cidr": cidr,
        "active_channel": active_channel,
        "wifi": wifi_info,
        "adapters": adapters,
    }


def _ping_once(ip: str, timeout_ms: int = 350) -> Optional[float]:
    """Ping a single private LAN host and return latency in ms, or None if unreachable."""
    flags = 0x08000000 if sys.platform == "win32" else 0
    cmd = ["ping", "-n", "1", "-w", str(timeout_ms), ip] if sys.platform == "win32" else ["ping", "-c", "1", "-W", "1", ip]
    try:
        t0 = time.perf_counter()
        r = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, encoding="utf-8", errors="ignore", timeout=2, creationflags=flags)
        if r.returncode == 0 and ("TTL=" in r.stdout or "ttl=" in r.stdout):
            m = re.search(r"time[=<]\s*(\d+(?:\.\d+)?)\s*ms", r.stdout, re.IGNORECASE)
            if m:
                return float(m.group(1))
            return round((time.perf_counter() - t0) * 1000, 1)
    except Exception:
        pass
    return None


def _read_arp_table(local_cidr: str) -> list[dict[str, Any]]:
    """Read local ARP cache filtered strictly to private RFC1918 unicast devices in the home LAN."""
    out = _run_silent(["arp", "-a"], timeout=4)
    net = None
    try:
        if local_cidr:
            net = ipaddress.IPv4Network(local_cidr, strict=False)
    except Exception:
        pass

    found: dict[str, dict[str, Any]] = {}
    for line in out.splitlines():
        m = re.search(r"(\d+\.\d+\.\d+\.\d+)\s+([0-9a-fA-F]{2}(?:-[0-9a-fA-F]{2}){5})\s+(\w+)", line)
        if not m:
            continue
        ip_s, mac_raw, kind = m.group(1), m.group(2), m.group(3).lower()
        mac = _normalize_mac(mac_raw)
        if not mac or mac == "FF:FF:FF:FF:FF:FF" or mac.startswith("01:00:5E") or mac.startswith("33:33"):
            continue
        try:
            ip_obj = ipaddress.IPv4Address(ip_s)
            if not ip_obj.is_private or ip_obj.is_multicast or ip_obj.is_loopback:
                continue
            if net is not None:
                if ip_obj not in net or ip_obj == net.broadcast_address or ip_obj == net.network_address:
                    continue
        except Exception:
            continue
        found[ip_s] = {"ip": ip_s, "mac": mac, "arp_type": kind}
    return list(found.values())


def _scan_local_lan(net_info: dict[str, Any], quick: bool = False) -> list[dict[str, Any]]:
    """Discover active devices in the home LAN (RFC1918 private subnet only)."""
    cidr = net_info.get("cidr") or ""
    local_ip = net_info.get("local_ip") or ""
    gateway_ip = net_info.get("gateway_ip") or ""

    # Fast local subnet sweep (capped to /24 = max 254 private hosts so scan completes in ~2-3 seconds!)
    if not quick and cidr:
        try:
            net = ipaddress.IPv4Network(cidr, strict=False)
            if net.is_private and net.num_addresses <= 512:
                hosts = [str(h) for h in net.hosts() if str(h) != local_ip][:254]
                with ThreadPoolExecutor(max_workers=48) as ex:
                    list(ex.map(lambda ip: _ping_once(ip, 260), hosts))
        except Exception:
            pass

    arp_entries = _read_arp_table(cidr)

    # Resolve hostnames & live latency in parallel for discovered LAN devices
    def _enrich(entry: dict[str, Any]) -> dict[str, Any]:
        ip = entry["ip"]
        mac = entry["mac"]
        vendor, guess_type = _lookup_vendor(mac)
        hostname = ""
        try:
            socket.setdefaulttimeout(0.8)
            hostname = socket.gethostbyaddr(ip)[0]
        except Exception:
            hostname = ""
        latency = _ping_once(ip, 380)
        if ip == gateway_ip:
            guess_type = "router"
        elif any(k in hostname.lower() for k in ("iphone", "ipad", "galaxy", "redmi", "xiaomi", "oppo", "vivo", "android", "pixel")):
            guess_type = "phone"
        elif any(k in hostname.lower() for k in ("tv", "bravia", "webos", "roku", "chromecast")):
            guess_type = "tv"
        elif any(k in hostname.lower() for k in ("desktop", "laptop", "pc", "macbook", "win")):
            guess_type = "pc"
        return {
            "id": f"lan_{mac.replace(':', '').lower()}",
            "channel": "wifi_lan",
            "channel_label": "📶 Wi-Fi / LAN Nhà",
            "ip": ip,
            "mac": mac,
            "hostname": hostname,
            "vendor": vendor,
            "device_type": guess_type,
            "is_gateway": ip == gateway_ip,
            "is_self": False,
            "online": latency is not None or entry.get("arp_type") == "dynamic",
            "latency_ms": latency,
        }

    results: list[dict[str, Any]] = []
    if arp_entries:
        with ThreadPoolExecutor(max_workers=16) as ex:
            results = list(ex.map(_enrich, arp_entries))

    # Include this PC itself at the top for complete visibility
    if local_ip and local_ip != "127.0.0.1":
        self_mac = net_info.get("local_mac") or "00:00:00:00:00:00"
        results.insert(
            0,
            {
                "id": f"self_{self_mac.replace(':', '').lower()}",
                "channel": "wifi_lan",
                "channel_label": f"💻 Máy tính này ({net_info.get('active_channel', 'Wi-Fi')})",
                "ip": local_ip,
                "mac": self_mac,
                "hostname": net_info.get("hostname") or "PC này",
                "vendor": "Máy chủ HyperDM",
                "device_type": "pc",
                "is_gateway": False,
                "is_self": True,
                "online": True,
                "latency_ms": 0.1,
            },
        )
    return results


def _scan_pc_peripherals() -> list[dict[str, Any]]:
    """Discover USB & Bluetooth devices connected to this Windows PC via safe read-only PowerShell."""
    if sys.platform != "win32":
        return []
    ps_script = (
        "$out = @();"
        "$bt = Get-PnpDevice -Class Bluetooth -ErrorAction SilentlyContinue | Where-Object { $_.FriendlyName -and $_.FriendlyName -notmatch 'Enumerator|Adapter|Radio|Transport|Protocol|Service|A2DP|Avrcp|Hands-Free' };"
        "foreach ($d in $bt) { $out += [PSCustomObject]@{ ch='bluetooth'; id=$d.InstanceId; name=$d.FriendlyName; status=$d.Status; mfg=$d.Manufacturer } };"
        "$usb = Get-PnpDevice -PresentOnly -ErrorAction SilentlyContinue | Where-Object { ($_.InstanceId -like 'USB*' -or $_.Class -in @('WPD','Camera','Printer','DiskDrive','Media','HIDClass')) -and $_.FriendlyName -and $_.FriendlyName -notmatch 'Root Hub|Host Controller|Composite Device|Generic USB Hub|USB Input Device|HID-compliant' } | Select-Object -First 28;"
        "foreach ($d in $usb) { $out += [PSCustomObject]@{ ch='usb'; id=$d.InstanceId; name=$d.FriendlyName; status=$d.Status; mfg=$d.Manufacturer } };"
        "$out | ConvertTo-Json -Compress"
    )
    raw = _run_silent(["powershell", "-NoProfile", "-Command", ps_script], timeout=7).strip()
    if not raw:
        return []
    try:
        parsed = json.loads(raw)
        if isinstance(parsed, dict):
            parsed = [parsed]
    except Exception:
        return []

    seen: set[str] = set()
    devices: list[dict[str, Any]] = []
    for item in parsed or []:
        ch = str(item.get("ch") or "usb")
        name = str(item.get("name") or "").strip()
        inst = str(item.get("id") or name).strip()
        if not name or inst in seen:
            continue
        seen.add(inst)
        dev_id = f"{ch}_{uuid.uuid5(uuid.NAMESPACE_DNS, inst).hex[:12]}"
        status_ok = str(item.get("status") or "").upper() == "OK"
        devices.append(
            {
                "id": dev_id,
                "channel": ch,
                "channel_label": "🔵 Bluetooth" if ch == "bluetooth" else "🔌 USB / Cáp PC",
                "ip": "",
                "mac": "",
                "hostname": name,
                "vendor": str(item.get("mfg") or ("Bluetooth" if ch == "bluetooth" else "Thiết bị ngoại vi")),
                "device_type": "bluetooth" if ch == "bluetooth" else "usb",
                "is_gateway": False,
                "is_self": False,
                "online": status_ok,
                "latency_ms": None,
                "instance_id": inst[:160],
            }
        )
    return devices


def send_wake_on_lan(mac: str) -> bool:
    """Send a standard legitimate IEEE Wake-on-LAN Magic Packet to wake a home LAN PC."""
    norm = _normalize_mac(mac)
    if not norm:
        raise ValueError("Thiết bị không có địa chỉ MAC hợp lệ để gửi Wake-on-LAN.")
    mac_bytes = bytes.fromhex(norm.replace(":", ""))
    magic = b"\xff" * 6 + mac_bytes * 16
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        s.sendto(magic, ("255.255.255.255", 9))
    return True


PAIR_PAGE_HTML = """<!DOCTYPE html>
<html lang="vi">
<head>
<meta charset="UTF-8"/>
<meta name="viewport" content="width=device-width,initial-scale=1.0"/>
<title>HyperNet — Cấp quyền Kết nối Thiết bị</title>
<style>
  body{margin:0;font-family:system-ui,-apple-system,Segoe UI,sans-serif;background:#0b1120;color:#f8fafc;padding:18px;display:flex;justify-content:center}
  .card{max-width:440px;width:100%;background:#111a2e;border:1px solid #26344d;border-radius:16px;padding:18px;box-shadow:0 16px 40px rgba(0,0,0,0.45)}
  h1{font-size:18px;margin:0 0 6px;color:#38bdf8}
  p{font-size:13px;color:#94a3b8;line-height:1.5;margin:0 0 12px}
  label{display:block;font-size:12px;color:#cbd5e1;margin:10px 0 4px;font-weight:600}
  input,select{width:100%;box-sizing:border-box;background:#070c18;border:1px solid #2b3c57;color:#f8fafc;border-radius:9px;padding:9px 11px;font-size:14px}
  .chk{display:flex;align-items:center;gap:8px;font-size:13px;margin:8px 0;color:#e2e8f0;font-weight:400}
  .chk input{width:18px;height:18px}
  .btn{width:100%;padding:11px;border:none;border-radius:10px;font-size:14px;font-weight:700;cursor:pointer;margin-top:10px}
  .btn-p{background:#0ea5e9;color:#fff}
  .btn-d{background:#ef4444;color:#fff}
  .btn-s{background:#1e293b;color:#e2e8f0;border:1px solid #334155}
  .pill{display:inline-block;padding:4px 10px;border-radius:999px;font-size:12px;font-weight:700;margin-bottom:8px}
  .ok{background:rgba(16,185,129,0.2);color:#34d399;border:1px solid rgba(16,185,129,0.5)}
  .wait{background:rgba(245,158,11,0.2);color:#fbbf24;border:1px solid rgba(245,158,11,0.5)}
  .blk{background:rgba(239,68,68,0.2);color:#f87171;border:1px solid rgba(239,68,68,0.5)}
  .box{background:#070c18;border:1px solid #1e2d45;border-radius:10px;padding:12px;margin-top:12px}
  .hidden{display:none}
</style>
</head>
<body>
<div class="card">
  <h1>📡 HyperNet — Ghép nối &amp; Cấp quyền 2 chiều</h1>
  <p>Thiết bị của bạn đang kết nối tới máy tính <strong id="pc-name">HyperDM PC</strong> trong mạng nội bộ nhà.</p>

  <div id="view-pair">
    <label>Tên thiết bị này</label>
    <input id="dev-name" placeholder="VD: iPhone của tôi, iPad phòng khách..." />
    <label>Loại thiết bị</label>
    <select id="dev-type">
      <option value="phone">📱 Điện thoại</option>
      <option value="tablet">📟 Máy tính bảng</option>
      <option value="pc">💻 Laptop / PC khác</option>
      <option value="tv">📺 Smart TV</option>
    </select>
    <label>Mã PIN 6 số (xem trên màn hình máy tính)</label>
    <input id="dev-pin" placeholder="Nhập 6 số PIN..." inputmode="numeric" maxlength="6" />
    <div class="box">
      <div style="font-size:12px;font-weight:700;color:#38bdf8;margin-bottom:6px">Quyền thiết bị này đồng ý cấp khi kết nối:</div>
      <label class="chk"><input type="checkbox" id="c-dl" checked/> Cho phép gửi link tải từ thiết bị này sang Máy tính</label>
      <label class="chk"><input type="checkbox" id="c-note" checked/> Cho phép đồng bộ / xem Giấy Note từ Máy tính</label>
      <label class="chk"><input type="checkbox" id="c-ping" checked/> Cho phép Máy tính nhận diện trạng thái trực tuyến</label>
    </div>
    <button class="btn btn-p" id="btn-req">✅ Đồng ý cấp quyền &amp; Gửi yêu cầu kết nối</button>
    <div id="msg" style="margin-top:10px;font-size:13px;color:#fbbf24"></div>
  </div>

  <div id="view-paired" class="hidden">
    <div id="status-pill" class="pill wait">⏳ Đang chờ máy tính duyệt...</div>
    <div id="perm-summary" class="box" style="font-size:13px;line-height:1.6"></div>
    <div id="send-dl-box" class="box hidden">
      <div style="font-size:12.5px;font-weight:700;color:#38bdf8;margin-bottom:6px">⚡ Gửi link tải xuống trực tiếp sang Máy tính</div>
      <input id="dl-url" placeholder="Dán link video / tệp cần tải trên PC..." />
      <button class="btn btn-p" id="btn-send-dl">⬇️ Gửi sang HyperDM trên PC</button>
      <div id="dl-msg" style="margin-top:7px;font-size:12px;color:#34d399"></div>
    </div>
    <div id="notes-box" class="box hidden">
      <div style="font-size:12.5px;font-weight:700;color:#facc15;margin-bottom:6px">📝 Giấy Note đồng bộ từ Máy tính</div>
      <div id="notes-list" style="font-size:12.5px;line-height:1.5;color:#e2e8f0"></div>
    </div>
    <button class="btn btn-s" id="btn-refresh">🔄 Cập nhật trạng thái cấp quyền</button>
    <button class="btn btn-d" id="btn-revoke">🔌 Thu hồi quyền &amp; Ngắt kết nối từ thiết bị này</button>
  </div>
</div>
<script>
const params = new URLSearchParams(location.search);
const urlPin = (params.get("pin") || "").trim();
if (urlPin) {
  document.getElementById("dev-pin").value = urlPin;
  document.getElementById("msg").textContent = "✅ Đã tự điền mã PIN từ mã QR — bấm nút xanh bên dưới để gửi yêu cầu cấp quyền!";
  document.getElementById("msg").style.color = "#34d399";
}
const ua = navigator.userAgent || "";
document.getElementById("dev-name").value = /iPhone/i.test(ua) ? "iPhone" : /iPad/i.test(ua) ? "iPad" : /Android/i.test(ua) ? "Điện thoại Android" : "Thiết bị trong nhà";

let token = localStorage.getItem("hypernet_pair_token") || "";

async function fetchInfo() {
  try {
    const r = await fetch("/pair-api/info");
    const d = await r.json();
    if (d.pc_name) document.getElementById("pc-name").textContent = d.pc_name;
  } catch {}
}

async function fetchNotes() {
  if (!token) return;
  try {
    const r = await fetch("/pair-api/notes?token=" + encodeURIComponent(token));
    const d = await r.json();
    if (!d.ok) return;
    const list = document.getElementById("notes-list");
    const tasks = d.tasks || [];
    list.innerHTML = tasks.length
      ? tasks.slice(0, 12).map(t => `<div style="padding:4px 0;border-bottom:1px dashed #1e2d45">${t.status === "done" ? "✅" : "⬜"} <strong>${t.title}</strong> ${t.start_time ? `(${t.start_time}→${t.end_time||"--"})` : ""}</div>`).join("")
      : "<span style='color:#94a3b8'>Chưa có nhiệm vụ nào trên Giấy Note.</span>";
  } catch {}
}

async function checkStatus() {
  if (!token) return;
  try {
    const r = await fetch("/pair-api/status?token=" + encodeURIComponent(token));
    const d = await r.json();
    if (!d.ok) {
      localStorage.removeItem("hypernet_pair_token");
      token = "";
      document.getElementById("view-paired").classList.add("hidden");
      document.getElementById("view-pair").classList.remove("hidden");
      return;
    }
    document.getElementById("view-pair").classList.add("hidden");
    document.getElementById("view-paired").classList.remove("hidden");
    const pill = document.getElementById("status-pill");
    const tr = d.device.trust;
    if (tr === "trusted") { pill.className = "pill ok"; pill.textContent = "✅ Đã được Máy tính cấp quyền Tin cậy!"; }
    else if (tr === "blocked") { pill.className = "pill blk"; pill.textContent = "🚫 Máy tính đã chặn kết nối thiết bị này"; }
    else if (tr === "restricted") { pill.className = "pill wait"; pill.textContent = "🔒 Đang ở chế độ Giới hạn quyền"; }
    else { pill.className = "pill wait"; pill.textContent = "⏳ Đang chờ chủ Máy tính bấm ✅ Duyệt trên màn hình PC..."; }

    const p = d.device.permissions || {};
    document.getElementById("perm-summary").innerHTML =
      "<strong>Thiết bị:</strong> " + d.device.custom_name + "<br/>" +
      "<strong>Kết nối PC:</strong> " + (p.allow_pc_access ? "✅ Được phép" : "🚫 Chưa cấp") + "<br/>" +
      "<strong>Gửi link tải sang PC:</strong> " + (p.allow_download_send ? "✅ Được phép" : "🔒 Khóa") + "<br/>" +
      "<strong>Đồng bộ Giấy Note:</strong> " + (p.allow_notes_view ? "✅ Được phép" : "🔒 Khóa");
    document.getElementById("send-dl-box").classList.toggle("hidden", !(tr === "trusted" && p.allow_download_send));
    const canNotes = tr === "trusted" && p.allow_notes_view;
    document.getElementById("notes-box").classList.toggle("hidden", !canNotes);
    if (canNotes) fetchNotes();
  } catch {}
}

document.getElementById("btn-req").onclick = async () => {
  const msg = document.getElementById("msg");
  msg.style.color = "#fbbf24";
  msg.textContent = "⏳ Đang gửi yêu cầu cấp quyền tới Máy tính...";
  try {
    const r = await fetch("/pair-api/request", {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify({
        name: document.getElementById("dev-name").value.trim(),
        device_type: document.getElementById("dev-type").value,
        pin: document.getElementById("dev-pin").value.trim(),
        device_consent: {
          allow_download_send: document.getElementById("c-dl").checked,
          allow_notes_view: document.getElementById("c-note").checked,
          allow_pc_access: document.getElementById("c-ping").checked
        }
      })
    });
    const d = await r.json();
    if (!r.ok || !d.ok) { msg.textContent = "⚠️ " + (d.detail || "Không thể gửi yêu cầu"); return; }
    token = d.token;
    localStorage.setItem("hypernet_pair_token", token);
    checkStatus();
  } catch (e) {
    msg.textContent = "⚠️ Không kết nối được tới máy tính (kiểm tra Wi-Fi chung mạng hoặc Firewall cổng 8768).";
  }
};

document.getElementById("btn-refresh").onclick = checkStatus;
document.getElementById("btn-revoke").onclick = async () => {
  if (!token) return;
  await fetch("/pair-api/revoke", { method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify({token}) });
  localStorage.removeItem("hypernet_pair_token");
  token = "";
  document.getElementById("view-paired").classList.add("hidden");
  document.getElementById("view-pair").classList.remove("hidden");
  document.getElementById("msg").textContent = "✅ Đã thu hồi quyền & ngắt kết nối an toàn từ phía thiết bị.";
};
document.getElementById("btn-send-dl").onclick = async () => {
  const url = document.getElementById("dl-url").value.trim();
  if (!url) return;
  const r = await fetch("/pair-api/send-download", {
    method: "POST",
    headers: {"Content-Type": "application/json"},
    body: JSON.stringify({token, url})
  });
  const d = await r.json();
  document.getElementById("dl-msg").textContent = d.ok ? "✅ Đã gửi link sang hàng chờ tải HyperDM trên máy tính!" : ("⚠️ " + (d.detail || "Bị từ chối quyền"));
  if (d.ok) document.getElementById("dl-url").value = "";
};

fetchInfo();
checkStatus();
setInterval(checkStatus, 3000);
</script>
</body>
</html>
"""


class HomeDevicesManager:
    def __init__(
        self,
        on_remote_download: Optional[Callable[[str, str], None]] = None,
        get_notes_tasks: Optional[Callable[[], list[dict[str, Any]]]] = None,
    ) -> None:
        self._lock = threading.RLock()
        self.on_remote_download = on_remote_download
        self.get_notes_tasks = get_notes_tasks
        self.config: dict[str, Any] = dict(DEFAULT_NET_CONFIG)
        self.devices: dict[str, dict[str, Any]] = {}
        self.events: list[dict[str, Any]] = []
        self.network_info: dict[str, Any] = {}
        self.last_scan_at: str = ""
        self.scanning: bool = False
        self.pairing_pin: str = f"{secrets.randbelow(900000) + 100000}"
        self._hub_server: Optional[http.server.ThreadingHTTPServer] = None
        self._hub_thread: Optional[threading.Thread] = None
        self._monitor_task: Optional[asyncio.Task] = None
        self._load()
        self._dedup_by_ip()

    def _dedup_by_ip(self) -> None:
        """Merge duplicate lan_* + mob_* records sharing the exact same LAN IP so paired devices never duplicate."""
        by_ip: dict[str, list[str]] = {}
        for did, d in list(self.devices.items()):
            ip = (d.get("ip") or "").strip()
            if ip and not d.get("is_self"):
                by_ip.setdefault(ip, []).append(did)
        changed = False
        for ip, ids in by_ip.items():
            if len(ids) <= 1:
                continue
            # Prefer paired/consented record as primary
            ids.sort(key=lambda x: (0 if self.devices[x].get("device_consented") else 1, 0 if self.devices[x].get("pair_token") else 1, 0 if self.devices[x].get("trust") == "trusted" else 1))
            primary = self.devices[ids[0]]
            for extra_id in ids[1:]:
                extra = self.devices.pop(extra_id, None)
                if not extra:
                    continue
                if extra.get("mac") and not primary.get("mac"):
                    primary["mac"] = extra["mac"]
                if extra.get("vendor") and primary.get("vendor") in ("", "Thiết bị ghép nối 2 chiều", "Thiết bị mạng"):
                    primary["vendor"] = extra["vendor"]
                if extra.get("online"):
                    primary["online"] = True
                changed = True
        if changed:
            self._save()

    def _load(self) -> None:
        if NET_DB_FILE.is_file():
            try:
                data = json.loads(NET_DB_FILE.read_text(encoding="utf-8"))
                cfg = dict(DEFAULT_NET_CONFIG)
                cfg.update(data.get("config") or {})
                self.config = cfg
                self.devices = dict(data.get("devices") or {})
                self.events = list(data.get("events") or [])[:80]
                self.last_scan_at = str(data.get("last_scan_at") or "")
            except Exception:
                pass

    def _save(self) -> None:
        payload = {
            "config": self.config,
            "devices": self.devices,
            "events": self.events[:80],
            "last_scan_at": self.last_scan_at,
        }
        try:
            tmp = NET_DB_FILE.with_suffix(".tmp")
            tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
            tmp.replace(NET_DB_FILE)
        except Exception:
            pass

    def _add_event(self, kind: str, title: str, detail: str) -> None:
        self.events.insert(
            0,
            {
                "id": f"ev_{uuid.uuid4().hex[:8]}",
                "kind": kind,  # new_device | permission | pairing | scan | wol
                "title": title,
                "detail": detail,
                "time": datetime.datetime.now().strftime("%H:%M:%S %d/%m"),
                "ts": time.time(),
            },
        )
        self.events = self.events[:80]

    def _default_permissions(self, trust: str, is_self: bool = False) -> dict[str, Any]:
        if is_self or trust == "trusted":
            return {
                "allow_pc_access": True,
                "allow_download_send": True,
                "allow_notes_view": True,
                "bandwidth_tier": "high" if is_self else "standard",
            }
        if trust == "blocked":
            return {
                "allow_pc_access": False,
                "allow_download_send": False,
                "allow_notes_view": False,
                "bandwidth_tier": "eco",
            }
        return {
            "allow_pc_access": False,
            "allow_download_send": False,
            "allow_notes_view": False,
            "bandwidth_tier": "standard",
        }

    def scan_all_sync(self, quick: bool = False) -> dict[str, Any]:
        with self._lock:
            if self.scanning:
                return self.get_state()
            self.scanning = True
        try:
            net_info = _get_local_network_info()
            lan_devs = _scan_local_lan(net_info, quick=quick)
            pc_devs = _scan_pc_peripherals()
            discovered = lan_devs + pc_devs
            now_str = datetime.datetime.now().strftime("%H:%M:%S %d/%m/%Y")

            with self._lock:
                self.network_info = net_info
                seen_ids: set[str] = set()
                new_count = 0

                for item in discovered:
                    did = item["id"]
                    prev = self.devices.get(did)
                    # If this LAN IP already has a paired mob_* record, merge into it instead of duplicating!
                    if prev is None and item.get("ip") and not item.get("is_self"):
                        existing_same_ip = next(
                            (k for k, v in self.devices.items() if v.get("ip") == item["ip"] and not v.get("is_self")),
                            None,
                        )
                        if existing_same_ip is not None:
                            did = existing_same_ip
                            prev = self.devices[did]
                    seen_ids.add(did)
                    if prev is None:
                        is_trusted_auto = bool(item.get("is_self") or item.get("is_gateway"))
                        trust = "trusted" if is_trusted_auto else str(self.config.get("default_new_device_policy") or "pending")
                        default_name = (
                            "🌐 Router / Modem Chính" if item.get("is_gateway")
                            else (item.get("hostname") or item.get("vendor") or item.get("ip") or "Thiết bị mới")
                        )
                        rec = {
                            "id": did,
                            "custom_name": default_name[:80],
                            "hostname": item.get("hostname") or "",
                            "ip": item.get("ip") or "",
                            "mac": item.get("mac") or "",
                            "vendor": item.get("vendor") or "",
                            "channel": item.get("channel") or "wifi_lan",
                            "channel_label": item.get("channel_label") or "📶 Wi-Fi / LAN",
                            "device_type": item.get("device_type") or "unknown",
                            "is_gateway": bool(item.get("is_gateway")),
                            "is_self": bool(item.get("is_self")),
                            "online": bool(item.get("online", True)),
                            "latency_ms": item.get("latency_ms"),
                            "trust": trust,
                            "device_consented": bool(item.get("is_self")),
                            "pair_token": "",
                            "permissions": self._default_permissions(trust, is_self=bool(item.get("is_self"))),
                            "first_seen": now_str,
                            "last_seen": now_str,
                            "notes": "",
                        }
                        self.devices[did] = rec
                        if not is_trusted_auto:
                            new_count += 1
                            if self.config.get("alert_on_new_device", True):
                                self._add_event(
                                    "new_device",
                                    f"🆕 Phát hiện thiết bị mới ({rec['channel_label']})",
                                    f"{rec['custom_name']} • {rec['ip'] or rec['vendor']} — Đang chờ chủ nhà cấp quyền!",
                                )
                    else:
                        prev["online"] = bool(item.get("online", True))
                        prev["last_seen"] = now_str
                        if item.get("ip"):
                            prev["ip"] = item["ip"]
                        if item.get("mac"):
                            prev["mac"] = item["mac"]
                        if item.get("hostname") and not prev.get("hostname"):
                            prev["hostname"] = item["hostname"]
                        if item.get("latency_ms") is not None:
                            prev["latency_ms"] = item["latency_ms"]
                        prev["channel_label"] = item.get("channel_label") or prev.get("channel_label")

                # Mark unseen non-paired devices as offline
                for did, rec in self.devices.items():
                    if did not in seen_ids and rec.get("channel") != "paired_mobile":
                        rec["online"] = False

                self.last_scan_at = now_str
                if new_count > 0:
                    self._add_event("scan", f"📡 Quét xong: +{new_count} thiết bị mới", f"Tổng phát hiện {len(seen_ids)} thiết bị đang hoạt động.")
                self._save()
        finally:
            with self._lock:
                self.scanning = False
        return self.get_state()

    def _compute_stats(self) -> dict[str, Any]:
        vals = list(self.devices.values())
        return {
            "total": len(vals),
            "online": sum(1 for d in vals if d.get("online")),
            "wifi_lan": sum(1 for d in vals if d.get("channel") in ("wifi_lan", "paired_mobile")),
            "usb": sum(1 for d in vals if d.get("channel") == "usb"),
            "bluetooth": sum(1 for d in vals if d.get("channel") == "bluetooth"),
            "trusted": sum(1 for d in vals if d.get("trust") == "trusted"),
            "pending": sum(1 for d in vals if d.get("trust") == "pending"),
            "blocked": sum(1 for d in vals if d.get("trust") == "blocked"),
            "paired_two_way": sum(1 for d in vals if d.get("device_consented") and d.get("trust") == "trusted"),
        }

    def get_pairing_url(self) -> str:
        ip = (self.network_info or {}).get("local_ip") or "127.0.0.1"
        port = int(self.config.get("pairing_hub_port") or PAIRING_HUB_PORT)
        return f"http://{ip}:{port}/pair?pin={self.pairing_pin}"

    def is_hub_running(self) -> bool:
        return self._hub_server is not None and self._hub_thread is not None and self._hub_thread.is_alive()

    def start_pairing_hub(self) -> dict[str, Any]:
        with self._lock:
            if not self.network_info:
                self.network_info = _get_local_network_info()
            if self.is_hub_running():
                self.config["pairing_hub_enabled"] = True
                self._save()
                return self.get_state()
            port = int(self.config.get("pairing_hub_port") or PAIRING_HUB_PORT)
            mgr = self

            class _PairHandler(http.server.BaseHTTPRequestHandler):
                def log_message(self, format: str, *args: Any) -> None:
                    return

                def _send_json(self, code: int, obj: dict) -> None:
                    body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
                    self.send_response(code)
                    self.send_header("Content-Type", "application/json; charset=utf-8")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)

                def _read_json(self) -> dict:
                    try:
                        n = int(self.headers.get("Content-Length", "0"))
                        raw = self.rfile.read(min(n, 65536))
                        return json.loads(raw.decode("utf-8"))
                    except Exception:
                        return {}

                def do_GET(self) -> None:
                    parsed = urllib.parse.urlparse(self.path)
                    if parsed.path in ("/", "/pair"):
                        body = PAIR_PAGE_HTML.encode("utf-8")
                        self.send_response(200)
                        self.send_header("Content-Type", "text/html; charset=utf-8")
                        self.send_header("Content-Length", str(len(body)))
                        self.end_headers()
                        self.wfile.write(body)
                        return
                    if parsed.path == "/pair-api/info":
                        self._send_json(200, {"ok": True, "pc_name": socket.gethostname()})
                        return
                    if parsed.path == "/pair-api/status":
                        qs = urllib.parse.parse_qs(parsed.query)
                        tok = (qs.get("token") or [""])[0]
                        dev = mgr._find_by_token(tok)
                        if not dev:
                            self._send_json(404, {"ok": False, "detail": "Chưa ghép nối hoặc đã thu hồi quyền."})
                            return
                        self._send_json(200, {"ok": True, "device": dev})
                        return
                    if parsed.path == "/pair-api/notes":
                        qs = urllib.parse.parse_qs(parsed.query)
                        tok = (qs.get("token") or [""])[0]
                        dev = mgr._find_by_token(tok)
                        if not dev or dev.get("trust") != "trusted" or not (dev.get("permissions") or {}).get("allow_notes_view"):
                            self._send_json(403, {"ok": False, "detail": "Chưa được cấp quyền xem Giấy Note."})
                            return
                        tasks = mgr.get_notes_tasks() if mgr.get_notes_tasks else []
                        self._send_json(200, {"ok": True, "tasks": tasks[:20]})
                        return
                    self._send_json(404, {"ok": False, "detail": "Not found"})

                def do_POST(self) -> None:
                    parsed = urllib.parse.urlparse(self.path)
                    data = self._read_json()
                    client_ip = self.client_address[0]
                    if parsed.path == "/pair-api/request":
                        res = mgr._handle_device_pair_request(client_ip, data)
                        self._send_json(200 if res.get("ok") else 403, res)
                        return
                    if parsed.path == "/pair-api/revoke":
                        res = mgr._handle_device_revoke(str(data.get("token") or ""))
                        self._send_json(200, res)
                        return
                    if parsed.path == "/pair-api/send-download":
                        res = mgr._handle_device_send_download(str(data.get("token") or ""), str(data.get("url") or ""))
                        self._send_json(200 if res.get("ok") else 403, res)
                        return
                    self._send_json(404, {"ok": False, "detail": "Not found"})

            try:
                srv = http.server.ThreadingHTTPServer(("0.0.0.0", port), _PairHandler)
                srv.daemon_threads = True
                th = threading.Thread(target=srv.serve_forever, daemon=True)
                th.start()
                self._hub_server = srv
                self._hub_thread = th
                self.config["pairing_hub_enabled"] = True
                self._add_event("pairing", "🔗 Đã bật Cổng Ghép nối & Cấp quyền 2 chiều", f"Địa chỉ nội bộ: {self.get_pairing_url()}")
                self._save()
            except Exception as exc:
                raise RuntimeError(f"Không mở được cổng ghép nối {port}: {exc}")
            return self.get_state()

    def stop_pairing_hub(self) -> dict[str, Any]:
        with self._lock:
            if self._hub_server is not None:
                try:
                    self._hub_server.shutdown()
                    self._hub_server.server_close()
                except Exception:
                    pass
            self._hub_server = None
            self._hub_thread = None
            self.config["pairing_hub_enabled"] = False
            self._add_event("pairing", "🔒 Đã tắt Cổng Ghép nối nội bộ", "Các thiết bị mới không thể gửi yêu cầu ghép nối cho tới khi bạn bật lại.")
            self._save()
            return self.get_state()

    def rotate_pin(self) -> dict[str, Any]:
        with self._lock:
            self.pairing_pin = f"{secrets.randbelow(900000) + 100000}"
            return self.get_state()

    def _find_by_token(self, token: str) -> Optional[dict[str, Any]]:
        if not token:
            return None
        with self._lock:
            for d in self.devices.values():
                if d.get("pair_token") and d.get("pair_token") == token:
                    return dict(d)
        return None

    def _handle_device_pair_request(self, client_ip: str, data: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            pin = str(data.get("pin") or "").strip()
            if self.config.get("require_pin", True) and pin != self.pairing_pin:
                return {"ok": False, "detail": "Sai mã PIN 6 số! Hãy xem đúng mã PIN trên màn hình máy tính."}
            name = str(data.get("name") or f"Thiết bị {client_ip}").strip()[:60]
            dtype = str(data.get("device_type") or "phone").strip()
            consent = dict(data.get("device_consent") or {})
            tok = f"hn_{secrets.token_hex(12)}"
            now_str = datetime.datetime.now().strftime("%H:%M:%S %d/%m/%Y")

            # Match existing LAN device by IP if already scanned, else create paired_mobile record
            target = next((d for d in self.devices.values() if d.get("ip") == client_ip and not d.get("is_self")), None)
            if target is None:
                did = f"mob_{uuid.uuid4().hex[:10]}"
                target = {
                    "id": did,
                    "custom_name": name,
                    "hostname": name,
                    "ip": client_ip,
                    "mac": "",
                    "vendor": "Thiết bị ghép nối 2 chiều",
                    "channel": "wifi_lan",
                    "channel_label": "📱 Wi-Fi Nhà (Ghép nối 2 chiều)",
                    "device_type": dtype,
                    "is_gateway": False,
                    "is_self": False,
                    "online": True,
                    "latency_ms": 1.0,
                    "trust": "pending",
                    "device_consented": True,
                    "pair_token": tok,
                    "permissions": self._default_permissions("pending"),
                    "first_seen": now_str,
                    "last_seen": now_str,
                    "notes": "Thiết bị đã xác nhận đồng ý kết nối 2 chiều.",
                }
                self.devices[did] = target
            else:
                target["custom_name"] = name or target.get("custom_name")
                target["device_consented"] = True
                target["pair_token"] = tok
                target["online"] = True
                target["last_seen"] = now_str
                if target.get("trust") not in ("trusted", "blocked"):
                    target["trust"] = "pending"

            target["device_requested_perms"] = {
                "allow_pc_access": bool(consent.get("allow_pc_access", True)),
                "allow_download_send": bool(consent.get("allow_download_send", True)),
                "allow_notes_view": bool(consent.get("allow_notes_view", True)),
            }
            self._add_event(
                "pairing",
                f"🤝 Yêu cầu cấp quyền 2 chiều từ {target['custom_name']}",
                f"IP {client_ip} đã đồng ý cấp quyền phía thiết bị — Hãy bấm ✅ Duyệt trên máy tính để hoàn tất!",
            )
            self._save()
            return {"ok": True, "token": tok, "device_id": target["id"]}

    def _handle_device_revoke(self, token: str) -> dict[str, Any]:
        with self._lock:
            for d in self.devices.values():
                if d.get("pair_token") == token and token:
                    d["device_consented"] = False
                    d["pair_token"] = ""
                    d["permissions"]["allow_pc_access"] = False
                    d["permissions"]["allow_download_send"] = False
                    d["permissions"]["allow_notes_view"] = False
                    self._add_event("pairing", f"🔌 {d['custom_name']} đã tự thu hồi quyền", "Thiết bị đã ngắt kết nối 2 chiều từ phía thiết bị.")
                    self._save()
                    return {"ok": True}
            return {"ok": True}

    def _handle_device_send_download(self, token: str, url: str) -> dict[str, Any]:
        dev = self._find_by_token(token)
        if not dev:
            return {"ok": False, "detail": "Chưa ghép nối."}
        if dev.get("trust") != "trusted" or not (dev.get("permissions") or {}).get("allow_download_send"):
            return {"ok": False, "detail": "Máy tính chưa cấp quyền gửi link tải cho thiết bị này."}
        clean_url = (url or "").strip()
        if not clean_url.startswith(("http://", "https://")):
            return {"ok": False, "detail": "Đường dẫn không hợp lệ (phải bắt đầu bằng http:// hoặc https://)."}
        if self.on_remote_download:
            try:
                self.on_remote_download(clean_url, dev.get("custom_name") or "Thiết bị nhà")
            except Exception as exc:
                return {"ok": False, "detail": str(exc)}
        with self._lock:
            self._add_event("pairing", f"⬇️ {dev['custom_name']} gửi link tải sang PC", clean_url[:140])
            self._save()
        return {"ok": True}

    def update_device(self, device_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            d = self.devices.get(device_id)
            if not d:
                raise KeyError("Không tìm thấy thiết bị.")
            if "custom_name" in payload and str(payload["custom_name"]).strip():
                d["custom_name"] = str(payload["custom_name"]).strip()[:80]
            if "device_type" in payload and payload["device_type"]:
                d["device_type"] = str(payload["device_type"]).strip()
            if "notes" in payload:
                d["notes"] = str(payload["notes"] or "").strip()[:500]
            if "trust" in payload and payload["trust"] in ("trusted", "pending", "restricted", "blocked"):
                new_trust = payload["trust"]
                old_trust = d.get("trust")
                d["trust"] = new_trust
                if new_trust == "trusted":
                    req = d.get("device_requested_perms") or {}
                    d["permissions"]["allow_pc_access"] = req.get("allow_pc_access", True)
                    d["permissions"]["allow_download_send"] = req.get("allow_download_send", True)
                    d["permissions"]["allow_notes_view"] = req.get("allow_notes_view", True)
                elif new_trust == "blocked":
                    d["permissions"]["allow_pc_access"] = False
                    d["permissions"]["allow_download_send"] = False
                    d["permissions"]["allow_notes_view"] = False
                elif new_trust == "restricted":
                    d["permissions"]["allow_pc_access"] = True
                    d["permissions"]["allow_download_send"] = False
                    d["permissions"]["allow_notes_view"] = False
                if new_trust != old_trust:
                    lbl = {"trusted": "✅ Tin cậy (Đã cấp quyền)", "pending": "⏳ Chờ duyệt", "restricted": "🔒 Giới hạn quyền", "blocked": "🚫 Đã chặn kết nối tới PC"}[new_trust]
                    self._add_event("permission", f"Cập nhật quyền: {d['custom_name']}", f"Trạng thái mới: {lbl}")
            if isinstance(payload.get("permissions"), dict):
                perms = d.setdefault("permissions", self._default_permissions(d.get("trust", "pending")))
                for k in ("allow_pc_access", "allow_download_send", "allow_notes_view"):
                    if k in payload["permissions"]:
                        perms[k] = bool(payload["permissions"][k])
                if "bandwidth_tier" in payload["permissions"]:
                    bt = str(payload["permissions"]["bandwidth_tier"])
                    if bt in ("high", "standard", "eco"):
                        perms["bandwidth_tier"] = bt
                self._add_event("permission", f"Chỉnh quyền chi tiết: {d['custom_name']}", f"PC={perms['allow_pc_access']} | Tải={perms['allow_download_send']} | Note={perms['allow_notes_view']} | Đường truyền={perms['bandwidth_tier']}")
            self._save()
            return {"ok": True, "device": d, "state": self.get_state()}

    def delete_device(self, device_id: str) -> dict[str, Any]:
        with self._lock:
            if device_id not in self.devices:
                raise KeyError("Không tìm thấy thiết bị.")
            name = self.devices[device_id].get("custom_name") or device_id
            del self.devices[device_id]
            self._add_event("permission", f"🗑️ Đã xóa khỏi danh sách: {name}", "Thiết bị sẽ xuất hiện lại ở lần quét tới nếu vẫn kết nối.")
            self._save()
            return {"ok": True, "state": self.get_state()}

    def ping_device_sync(self, device_id: str) -> dict[str, Any]:
        with self._lock:
            d = self.devices.get(device_id)
            if not d:
                raise KeyError("Không tìm thấy thiết bị.")
            ip = d.get("ip") or ""
        if not ip:
            return {"ok": False, "message": "Thiết bị USB/Bluetooth không dùng địa chỉ IP để Ping."}
        lat = _ping_once(ip, 1000)
        with self._lock:
            d["online"] = lat is not None
            d["latency_ms"] = lat
            d["last_seen"] = datetime.datetime.now().strftime("%H:%M:%S %d/%m/%Y")
            self._save()
        msg = f"✅ Phản hồi từ {ip}: {lat} ms (đường truyền ổn định!)" if lat is not None else f"⚠️ {ip} không phản hồi Ping (đang ngủ hoặc bật tường lửa)."
        return {"ok": True, "online": lat is not None, "latency_ms": lat, "message": msg, "state": self.get_state()}

    def wake_device(self, device_id: str) -> dict[str, Any]:
        with self._lock:
            d = self.devices.get(device_id)
            if not d:
                raise KeyError("Không tìm thấy thiết bị.")
            mac = d.get("mac") or ""
            name = d.get("custom_name") or mac
        send_wake_on_lan(mac)
        with self._lock:
            self._add_event("wol", f"⚡ Đã gửi tín hiệu Wake-on-LAN tới {name}", f"MAC {mac} (Magic Packet nội bộ hợp pháp)")
            self._save()
        return {"ok": True, "message": f"⚡ Đã gửi gói Wake-on-LAN bật máy tới {name} ({mac})!", "state": self.get_state()}

    def update_config(self, updates: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            for k, v in updates.items():
                if k not in DEFAULT_NET_CONFIG:
                    continue
                if k == "auto_scan_interval_sec":
                    self.config[k] = max(20, min(600, int(v)))
                elif k == "pairing_hub_port":
                    self.config[k] = max(1024, min(65535, int(v)))
                elif k == "default_new_device_policy":
                    if str(v) in ("pending", "trusted", "restricted"):
                        self.config[k] = str(v)
                else:
                    self.config[k] = bool(v)
            self._save()
            return self.get_state()

    def clear_events(self) -> dict[str, Any]:
        with self._lock:
            self.events = []
            self._save()
            return self.get_state()

    def get_state(self) -> dict[str, Any]:
        with self._lock:
            if not self.network_info:
                self.network_info = _get_local_network_info()
            devs = sorted(
                self.devices.values(),
                key=lambda d: (
                    0 if (d.get("device_consented") and d.get("trust") == "pending") else 1,
                    0 if d.get("device_consented") else 1,
                    0 if d.get("is_self") else 1,
                    0 if d.get("is_gateway") else 1,
                    0 if d.get("trust") == "pending" else 1,
                    0 if d.get("online") else 1,
                    d.get("channel") or "z",
                    d.get("custom_name") or "",
                ),
            )
            pending_pair_requests = [d for d in devs if d.get("device_consented") and d.get("trust") == "pending"]
            return {
                "ok": True,
                "config": dict(self.config),
                "network": self.network_info,
                "stats": self._compute_stats(),
                "devices": devs,
                "pending_pair_requests": pending_pair_requests,
                "events": self.events[:40],
                "bandwidth_tiers": BANDWIDTH_TIERS,
                "last_scan_at": self.last_scan_at,
                "scanning": self.scanning,
                "pairing_hub_running": self.is_hub_running(),
                "pairing_pin": self.pairing_pin,
                "pairing_url": self.get_pairing_url(),
            }

    async def start_monitor(self) -> None:
        if self.config.get("pairing_hub_enabled", False):
            try:
                self.start_pairing_hub()
            except Exception:
                pass
        if self._monitor_task is None:
            self._monitor_task = asyncio.create_task(self._monitor_loop())

    async def stop_monitor(self) -> None:
        if self._monitor_task:
            self._monitor_task.cancel()
            self._monitor_task = None
        if self.is_hub_running():
            self.stop_pairing_hub()

    async def _monitor_loop(self) -> None:
        loop = asyncio.get_running_loop()
        # Initial quick discovery shortly after startup
        await asyncio.sleep(3.0)
        try:
            await loop.run_in_executor(None, self.scan_all_sync, True)
        except Exception:
            pass
        while True:
            interval = int(self.config.get("auto_scan_interval_sec", 60))
            await asyncio.sleep(max(20, interval))
            if not self.config.get("auto_scan_enabled", True):
                continue
            try:
                await loop.run_in_executor(None, self.scan_all_sync, True)
            except asyncio.CancelledError:
                break
            except Exception:
                continue

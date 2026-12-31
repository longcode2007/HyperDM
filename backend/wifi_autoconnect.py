"""
HyperWiFi — Smart Wi-Fi Auto-Connector & Stability Monitor (Windows).
Integrated & hardened from wifi-auto-connector (100% legitimate Windows `netsh wlan` management):
- Scans surrounding Wi-Fi networks (SSID, signal %, authentication, encryption, BSSID count, band/channel, saved/open status)
- Auto-connects to:
  1) User's prioritized SSIDs (`prefer`, in order)
  2) Strongest Saved Windows Wi-Fi Profile (`>= min_signal`)
  3) Optionally (`allow_open`) strongest public Open Wi-Fi (no password)
- Stability anti-flap engine: switches only when disconnected, Internet fails (`check_internet`),
  or signal drops below `switch_below` AND an alternative is stronger by at least `switch_margin`.
- Supports Dry-Run preview, 1-click connect (saved / open / user-supplied password), profile cleanup,
  and live background auto-monitor with full activity log.
"""
from __future__ import annotations

import asyncio
import datetime
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Set
from xml.sax.saxutils import escape as xml_escape

from .config import DATA_DIR

WIFI_DIR = DATA_DIR / "wifi_autoconnect"
WIFI_DIR.mkdir(parents=True, exist_ok=True)
WIFI_CFG_FILE = WIFI_DIR / "wifi_config.json"

DEFAULT_WIFI_CONFIG: dict[str, Any] = {
    "auto_monitor": False,
    "allow_open": False,
    "check_internet": True,
    "min_signal": 25,
    "switch_below": 35,
    "switch_margin": 15,
    "interval_sec": 15,
    "prefer": [],
    "exclude": [],
}


def _run_netsh(args: List[str], timeout: int = 10) -> str:
    if sys.platform != "win32":
        return ""
    flags = 0x08000000
    try:
        proc = subprocess.run(
            ["netsh"] + args,
            capture_output=True,
            check=False,
            timeout=timeout,
            creationflags=flags,
        )
    except Exception:
        return ""
    raw = proc.stdout or proc.stderr or b""
    for enc in ("utf-8", "cp1258", "cp1252", "mbcs"):
        try:
            return raw.decode(enc)
        except (UnicodeDecodeError, LookupError):
            continue
    return raw.decode("utf-8", errors="replace")


def get_saved_profiles() -> Set[str]:
    output = _run_netsh(["wlan", "show", "profiles"])
    profiles: Set[str] = set()
    pattern = re.compile(r"^\s*[^:\r\n]*Profile[^:\r\n]*\s*:\s*(.+?)\s*$", re.IGNORECASE)
    vi_pattern = re.compile(r"^\s*Hồ sơ[^:\r\n]*\s*:\s*(.+?)\s*$", re.IGNORECASE)
    for line in output.splitlines():
        m = pattern.match(line) or vi_pattern.match(line)
        if m:
            name = m.group(1).strip()
            if name:
                profiles.add(name)
    return profiles


def get_interface_status() -> dict[str, Any]:
    output = _run_netsh(["wlan", "show", "interfaces"])
    state = ""
    ssid = ""
    signal = 0
    iface_name = ""
    band = ""
    radio = ""
    rx_mbps = ""
    tx_mbps = ""
    channel = ""

    for line in output.splitlines():
        stripped = line.strip()
        if ":" not in stripped:
            continue
        key, val = [part.strip() for part in stripped.split(":", 1)]
        kl = key.lower()
        if kl in ("name", "tên") and not iface_name:
            iface_name = val
        elif kl in ("state", "trạng thái"):
            state = val.lower()
        elif kl == "ssid":
            ssid = val
        elif kl in ("signal", "tín hiệu"):
            m = re.search(r"(\d+)\s*%", val)
            if m:
                signal = int(m.group(1))
        elif kl == "band":
            band = val
        elif kl == "radio type":
            radio = val
        elif kl == "channel":
            channel = val
        elif kl.startswith("receive rate"):
            rx_mbps = val
        elif kl.startswith("transmit rate"):
            tx_mbps = val

    connected = state in ("connected", "đã kết nối")
    return {
        "connected": connected,
        "interface": iface_name or "Wi-Fi",
        "ssid": ssid if connected else "",
        "signal": signal if connected else 0,
        "state": state or "disconnected",
        "band": band if connected else "",
        "radio": radio if connected else "",
        "channel": channel if connected else "",
        "rx_mbps": rx_mbps if connected else "",
        "tx_mbps": tx_mbps if connected else "",
    }


def has_internet(host: str = "1.1.1.1", port: int = 53, timeout: float = 2.0) -> bool:
    for target in ((host, port), ("8.8.8.8", 53)):
        try:
            with socket.create_connection(target, timeout=timeout):
                return True
        except OSError:
            continue
    return False


def scan_wifi_networks(saved_profiles: Optional[Set[str]] = None) -> List[dict[str, Any]]:
    if saved_profiles is None:
        saved_profiles = get_saved_profiles()
    output = _run_netsh(["wlan", "show", "networks", "mode=bssid"])

    networks_by_ssid: Dict[str, dict[str, Any]] = {}
    current_ssid: Optional[str] = None
    current_auth = "Unknown"
    current_enc = "Unknown"
    current_max_sig = 0
    current_bssids = 0
    current_band = ""
    current_ch = ""

    def commit() -> None:
        if not current_ssid:
            return
        auth_l = current_auth.lower()
        enc_l = current_enc.lower()
        is_open = ("open" in auth_l or "mở" in auth_l) and ("none" in enc_l or "không" in enc_l)
        existing = networks_by_ssid.get(current_ssid)
        if existing is None or current_max_sig > existing["signal"]:
            networks_by_ssid[current_ssid] = {
                "ssid": current_ssid,
                "authentication": current_auth,
                "encryption": current_enc,
                "signal": current_max_sig,
                "is_open": is_open,
                "is_saved": current_ssid in saved_profiles,
                "bssid_count": max(1, current_bssids),
                "band": current_band,
                "channel": current_ch,
            }

    ssid_re = re.compile(r"^SSID\s+\d+\s*:\s*(.*)$", re.IGNORECASE)
    for raw in output.splitlines():
        line = raw.strip()
        if not line:
            continue
        m = ssid_re.match(line)
        if m:
            commit()
            name = m.group(1).strip()
            current_ssid = name if name else None
            current_auth = "Unknown"
            current_enc = "Unknown"
            current_max_sig = 0
            current_bssids = 0
            current_band = ""
            current_ch = ""
            continue
        if current_ssid is None or ":" not in line:
            continue
        key, val = [p.strip() for p in line.split(":", 1)]
        kl = key.lower()
        if kl in ("authentication", "xác thực"):
            current_auth = val
        elif kl in ("encryption", "mã hóa"):
            current_enc = val
        elif kl.startswith("bssid"):
            current_bssids += 1
        elif kl in ("signal", "tín hiệu"):
            ms = re.search(r"(\d+)\s*%", val)
            if ms:
                sig = int(ms.group(1))
                if sig > current_max_sig:
                    current_max_sig = sig
        elif kl == "band":
            if not current_band or "5" in val:
                current_band = val
        elif kl == "channel":
            if not current_ch:
                current_ch = val

    commit()
    items = list(networks_by_ssid.values())
    items.sort(key=lambda n: (n["is_saved"], n["is_open"], n["signal"]), reverse=True)
    return items


def _auth_to_xml(auth: str, enc: str) -> tuple[str, str]:
    a, e = (auth or "").lower(), (enc or "").lower()
    if "wpa3" in a:
        return ("WPA3SAE", "AES")
    if "wpa2" in a:
        return ("WPA2PSK", "AES" if ("ccmp" in e or "aes" in e or not e) else "TKIP")
    if "wpa" in a:
        return ("WPAPSK", "TKIP")
    if "open" in a and ("none" in e or not e):
        return ("open", "none")
    return ("WPA2PSK", "AES")


def _add_wlan_profile(ssid: str, password: str = "", auth: str = "", enc: str = "", is_open: bool = False) -> bool:
    escaped_ssid = xml_escape(ssid)
    if is_open or not password:
        xml = f"""<?xml version="1.0"?>
<WLANProfile xmlns="http://www.microsoft.com/networking/WLAN/profile/v1">
    <name>{escaped_ssid}</name>
    <SSIDConfig><SSID><name>{escaped_ssid}</name></SSID></SSIDConfig>
    <connectionType>ESS</connectionType>
    <connectionMode>manual</connectionMode>
    <MSM><security><authEncryption>
        <authentication>open</authentication>
        <encryption>none</encryption>
        <useOneX>false</useOneX>
    </authEncryption></security></MSM>
</WLANProfile>"""
    else:
        xml_auth, xml_enc = _auth_to_xml(auth, enc)
        escaped_pw = xml_escape(password)
        xml = f"""<?xml version="1.0"?>
<WLANProfile xmlns="http://www.microsoft.com/networking/WLAN/profile/v1">
    <name>{escaped_ssid}</name>
    <SSIDConfig><SSID><name>{escaped_ssid}</name></SSID></SSIDConfig>
    <connectionType>ESS</connectionType>
    <connectionMode>auto</connectionMode>
    <MSM><security>
        <authEncryption>
            <authentication>{xml_auth}</authentication>
            <encryption>{xml_enc}</encryption>
            <useOneX>false</useOneX>
        </authEncryption>
        <sharedKey>
            <keyType>passPhrase</keyType>
            <protected>false</protected>
            <keyMaterial>{escaped_pw}</keyMaterial>
        </sharedKey>
    </security></MSM>
</WLANProfile>"""

    tmp_path = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", suffix=".xml", encoding="utf-8", delete=False) as tmp:
            tmp.write(xml)
            tmp_path = tmp.name
        out = _run_netsh(["wlan", "add", "profile", f"filename={tmp_path}", "user=current"])
        return "added" in out.lower() or "đã được thêm" in out.lower() or "is added" in out.lower()
    finally:
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass


def select_best_network(
    networks: List[dict[str, Any]],
    prefer: List[str],
    exclude: Set[str],
    allow_open: bool,
    min_signal: int,
) -> Optional[dict[str, Any]]:
    eligible = [
        n for n in networks
        if n["ssid"] not in exclude
        and n["signal"] >= min_signal
        and (n["is_saved"] or (allow_open and n["is_open"]))
    ]
    if not eligible:
        return None
    if prefer:
        rank = {ssid: idx for idx, ssid in enumerate(prefer)}
        pref_cands = [n for n in eligible if n["ssid"] in rank]
        if pref_cands:
            pref_cands.sort(key=lambda n: rank[n["ssid"]])
            return pref_cands[0]
    saved = [n for n in eligible if n["is_saved"]]
    if saved:
        saved.sort(key=lambda n: n["signal"], reverse=True)
        return saved[0]
    opens = [n for n in eligible if n["is_open"]]
    if opens:
        opens.sort(key=lambda n: n["signal"], reverse=True)
        return opens[0]
    return None


class WifiAutoConnectorManager:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self.config: dict[str, Any] = dict(DEFAULT_WIFI_CONFIG)
        self.status: dict[str, Any] = {}
        self.internet_ok: Optional[bool] = None
        self.networks: List[dict[str, Any]] = []
        self.saved_profiles: List[str] = []
        self.logs: List[dict[str, Any]] = []
        self.last_scan_at: str = ""
        self.busy: bool = False
        self._monitor_task: Optional[asyncio.Task] = None
        self._load()

    def _load(self) -> None:
        if WIFI_CFG_FILE.is_file():
            try:
                data = json.loads(WIFI_CFG_FILE.read_text(encoding="utf-8"))
                cfg = dict(DEFAULT_WIFI_CONFIG)
                cfg.update(data.get("config") or {})
                cfg["prefer"] = [str(x).strip() for x in (cfg.get("prefer") or []) if str(x).strip()]
                cfg["exclude"] = [str(x).strip() for x in (cfg.get("exclude") or []) if str(x).strip()]
                self.config = cfg
            except Exception:
                pass

    def _save(self) -> None:
        try:
            tmp = WIFI_CFG_FILE.with_suffix(".tmp")
            tmp.write_text(json.dumps({"config": self.config}, ensure_ascii=False, indent=2), encoding="utf-8")
            tmp.replace(WIFI_CFG_FILE)
        except Exception:
            pass

    def _log(self, level: str, message: str) -> None:
        self.logs.insert(
            0,
            {
                "id": f"wl_{uuid.uuid4().hex[:8]}",
                "level": level,  # info | ok | warn | switch
                "message": message,
                "time": datetime.datetime.now().strftime("%H:%M:%S"),
            },
        )
        self.logs = self.logs[:60]

    def scan_sync(self, check_inet: bool = True) -> dict[str, Any]:
        st = get_interface_status()
        saved = get_saved_profiles()
        nets = scan_wifi_networks(saved)
        inet = has_internet() if (check_inet and st.get("connected")) else (False if not st.get("connected") else self.internet_ok)
        now_s = datetime.datetime.now().strftime("%H:%M:%S %d/%m")
        with self._lock:
            self.status = st
            self.saved_profiles = sorted(saved)
            self.networks = nets
            self.internet_ok = inet
            self.last_scan_at = now_s
        return self.get_state()

    def connect_ssid_sync(self, ssid: str, password: str = "", dry_run: bool = False) -> dict[str, Any]:
        target_ssid = (ssid or "").strip()
        if not target_ssid:
            raise ValueError("Tên Wi-Fi (SSID) không được để trống.")
        with self._lock:
            if self.busy:
                return {"ok": False, "message": "Đang thực hiện tác vụ kết nối khác, vui lòng đợi vài giây...", "state": self.get_state()}
            self.busy = True

        try:
            saved = get_saved_profiles()
            nets = scan_wifi_networks(saved)
            net_obj = next((n for n in nets if n["ssid"] == target_ssid), None)
            is_saved = target_ssid in saved
            is_open = bool(net_obj and net_obj.get("is_open"))
            auth = (net_obj or {}).get("authentication", "")
            enc = (net_obj or {}).get("encryption", "")

            if dry_run:
                msg = f"🧪 [Chạy thử] Sẽ kết nối tới '{target_ssid}' ({(net_obj or {}).get('signal', '?')}% • {'Đã lưu' if is_saved else ('Open' if is_open else 'Dùng mật khẩu đã nhập')})."
                with self._lock:
                    self._log("info", msg)
                return {"ok": True, "dry_run": True, "message": msg, "state": self.get_state()}

            created_temp = False
            if not is_saved:
                if password:
                    ok_add = _add_wlan_profile(target_ssid, password=password, auth=auth, enc=enc, is_open=False)
                    created_temp = ok_add
                elif is_open:
                    ok_add = _add_wlan_profile(target_ssid, is_open=True)
                    created_temp = ok_add
                else:
                    return {
                        "ok": False,
                        "needs_password": True,
                        "message": f"Mạng '{target_ssid}' có mật khẩu và chưa lưu trên Windows — hãy nhập mật khẩu hợp lệ của mạng để kết nối.",
                        "state": self.get_state(),
                    }

            _run_netsh(["wlan", "connect", f"name={target_ssid}", f"ssid={target_ssid}"])
            connected_ok = False
            for _ in range(9):
                time.sleep(1.0)
                st = get_interface_status()
                if st["connected"] and st["ssid"] == target_ssid:
                    connected_ok = True
                    break

            if connected_ok:
                inet = has_internet()
                msg = f"✅ Đã kết nối thành công tới '{target_ssid}' ({st['signal']}%){' • Internet OK!' if inet else ' • Chưa thấy Internet (có thể cần trang đăng nhập Wi-Fi)'}"
                with self._lock:
                    self._log("ok", msg)
                self.scan_sync(check_inet=True)
                return {"ok": True, "connected": True, "message": msg, "state": self.get_state()}

            if created_temp and password:
                _run_netsh(["wlan", "delete", "profile", f"name={target_ssid}"])
            msg = f"⚠️ Không kết nối được tới '{target_ssid}' sau 9 giây (kiểm tra sóng hoặc mật khẩu)."
            with self._lock:
                self._log("warn", msg)
            self.scan_sync(check_inet=False)
            return {"ok": False, "connected": False, "message": msg, "state": self.get_state()}
        finally:
            with self._lock:
                self.busy = False

    def run_auto_cycle_sync(self, dry_run: bool = False, force_best: bool = False) -> dict[str, Any]:
        """Run one smart selection & auto-connect cycle from wifi-auto-connector."""
        self.scan_sync(check_inet=True)
        with self._lock:
            st = dict(self.status)
            nets = list(self.networks)
            cfg = dict(self.config)
            inet_ok = self.internet_ok

        exclude_set = set(cfg.get("exclude") or [])
        prefer = list(cfg.get("prefer") or [])
        allow_open = bool(cfg.get("allow_open", False))
        min_sig = int(cfg.get("min_signal", 25))
        switch_below = int(cfg.get("switch_below", 35))
        switch_margin = int(cfg.get("switch_margin", 15))
        check_inet = bool(cfg.get("check_internet", True))

        lost_internet = bool(st.get("connected") and check_inet and inet_ok is False)
        need_switch = force_best or (not st.get("connected")) or lost_internet or (st.get("connected") and st.get("signal", 0) < switch_below)

        if not need_switch:
            msg = f"✅ Kết nối '{st.get('ssid')}' ({st.get('signal')}%) đang ổn định, chưa cần chuyển mạng."
            with self._lock:
                if dry_run:
                    self._log("info", msg)
            return {"ok": True, "switched": False, "message": msg, "state": self.get_state()}

        if lost_internet and st.get("ssid"):
            exclude_set.add(st["ssid"])

        best = select_best_network(nets, prefer=prefer, exclude=exclude_set, allow_open=allow_open, min_signal=min_sig)
        if not best:
            msg = "ℹ️ Không tìm thấy mạng Wi-Fi phù hợp (đã lưu, hoặc Open nếu bật cho phép Wi-Fi công cộng)."
            with self._lock:
                self._log("info", msg)
            return {"ok": True, "switched": False, "message": msg, "state": self.get_state()}

        if st.get("connected") and best["ssid"] == st.get("ssid"):
            msg = f"✅ '{best['ssid']}' ({best['signal']}%) hiện đã là mạng tốt nhất."
            with self._lock:
                if dry_run or force_best:
                    self._log("info", msg)
            return {"ok": True, "switched": False, "recommended": best, "message": msg, "state": self.get_state()}

        if st.get("connected") and not lost_internet and not force_best and (best["signal"] - st.get("signal", 0)) < switch_margin:
            msg = f"ℹ️ '{best['ssid']}' ({best['signal']}%) chưa mạnh hơn '{st.get('ssid')}' ({st.get('signal')}%) đủ {switch_margin}% — giữ nguyên kết nối để tránh gián đoạn."
            with self._lock:
                if dry_run:
                    self._log("info", msg)
            return {"ok": True, "switched": False, "recommended": best, "message": msg, "state": self.get_state()}

        reason = "mất Internet" if lost_internet else ("chưa kết nối" if not st.get("connected") else ("tối ưu thủ công" if force_best else f"sóng yếu ({st.get('signal')}%)"))
        if dry_run:
            msg = f"🧪 [Chạy thử] Vì {reason} → sẽ chọn '{best['ssid']}' ({best['signal']}% • {'Đã lưu' if best['is_saved'] else 'Open công cộng'})."
            with self._lock:
                self._log("switch", msg)
            return {"ok": True, "switched": False, "dry_run": True, "recommended": best, "message": msg, "state": self.get_state()}

        with self._lock:
            self._log("switch", f"🔄 Chuyển Wi-Fi tự động ({reason}) → '{best['ssid']}' ({best['signal']}%)")
        res = self.connect_ssid_sync(best["ssid"], dry_run=False)
        res["switched"] = bool(res.get("connected"))
        res["recommended"] = best
        return res

    def forget_profile_sync(self, ssid: str) -> dict[str, Any]:
        target = (ssid or "").strip()
        if not target:
            raise ValueError("Thiếu tên mạng Wi-Fi.")
        _run_netsh(["wlan", "delete", "profile", f"name={target}"])
        with self._lock:
            self._log("info", f"🗑️ Đã xóa profile Wi-Fi '{target}' khỏi Windows.")
        return self.scan_sync(check_inet=False)

    def disconnect_sync(self, flush_dns: bool = True) -> dict[str, Any]:
        _run_netsh(["wlan", "disconnect"])
        if flush_dns and sys.platform == "win32":
            try:
                subprocess.run(["ipconfig", "/flushdns"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5, creationflags=0x08000000)
            except Exception:
                pass
        with self._lock:
            self._log("warn", "🔌 Đã ngắt kết nối Wi-Fi hiện tại & làm mới DNS.")
        time.sleep(0.8)
        return self.scan_sync(check_inet=False)

    def toggle_list_item(self, list_name: str, ssid: str) -> dict[str, Any]:
        target = (ssid or "").strip()
        if not target or list_name not in ("prefer", "exclude"):
            raise ValueError("Tham số không hợp lệ.")
        with self._lock:
            other = "exclude" if list_name == "prefer" else "prefer"
            cur_list = list(self.config.get(list_name) or [])
            other_list = [x for x in (self.config.get(other) or []) if x != target]
            if target in cur_list:
                cur_list = [x for x in cur_list if x != target]
                self._log("info", f"Đã gỡ '{target}' khỏi danh sách {'ưu tiên' if list_name == 'prefer' else 'loại trừ'}.")
            else:
                cur_list.insert(0, target)
                self._log("info", f"Đã thêm '{target}' vào danh sách {'⭐ ưu tiên' if list_name == 'prefer' else '🚫 loại trừ'}.")
            self.config[list_name] = cur_list
            self.config[other] = other_list
            self._save()
            return self.get_state()

    def update_config(self, updates: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            for k, v in updates.items():
                if k not in DEFAULT_WIFI_CONFIG:
                    continue
                if k in ("min_signal", "switch_below", "switch_margin"):
                    self.config[k] = max(5, min(95, int(v)))
                elif k == "interval_sec":
                    self.config[k] = max(5, min(300, int(v)))
                elif k in ("prefer", "exclude"):
                    if isinstance(v, str):
                        self.config[k] = [x.strip() for x in v.split(",") if x.strip()]
                    elif isinstance(v, list):
                        self.config[k] = [str(x).strip() for x in v if str(x).strip()]
                else:
                    self.config[k] = bool(v)
            self._save()
            if "auto_monitor" in updates:
                self._log("info", "🤖 Đã BẬT tự động giám sát & chuyển Wi-Fi chạy nền!" if self.config["auto_monitor"] else "⏸️ Đã TẮT tự động chuyển Wi-Fi chạy nền.")
            return self.get_state()

    def clear_logs(self) -> dict[str, Any]:
        with self._lock:
            self.logs = []
            return self.get_state()

    def get_state(self) -> dict[str, Any]:
        with self._lock:
            prefer = list(self.config.get("prefer") or [])
            exclude = set(self.config.get("exclude") or [])
            pref_rank = {s: i + 1 for i, s in enumerate(prefer)}
            enriched = []
            for n in self.networks:
                item = dict(n)
                item["is_current"] = bool(self.status.get("connected") and self.status.get("ssid") == n["ssid"])
                item["prefer_rank"] = pref_rank.get(n["ssid"], 0)
                item["is_excluded"] = n["ssid"] in exclude
                enriched.append(item)
            return {
                "ok": True,
                "config": dict(self.config),
                "status": dict(self.status),
                "internet_ok": self.internet_ok,
                "networks": enriched,
                "saved_profiles": list(self.saved_profiles),
                "logs": list(self.logs[:40]),
                "last_scan_at": self.last_scan_at,
                "busy": self.busy,
            }

    async def start_monitor(self) -> None:
        if self._monitor_task is None:
            self._monitor_task = asyncio.create_task(self._monitor_loop())

    async def stop_monitor(self) -> None:
        if self._monitor_task:
            self._monitor_task.cancel()
            self._monitor_task = None

    async def _monitor_loop(self) -> None:
        loop = asyncio.get_running_loop()
        await asyncio.sleep(4.0)
        try:
            await loop.run_in_executor(None, self.scan_sync, True)
        except Exception:
            pass
        while True:
            interval = int(self.config.get("interval_sec", 15))
            await asyncio.sleep(max(5, interval))
            if not self.config.get("auto_monitor", False):
                continue
            try:
                await loop.run_in_executor(None, self.run_auto_cycle_sync, False, False)
            except asyncio.CancelledError:
                break
            except Exception:
                continue

"""
HyperDM URL Shortener Pro (inspired by DigiAgent rut-gon-link):
- Instant zero-ad URL shortening via clean public providers (is.gd, TinyURL, v.gd, da.gd) with automatic failover.
- Custom alias support (e.g. is.gd/my-link), full UTM tracking builder (utm_source/medium/campaign/content/term).
- Batch Seeding Mode: 1 destination URL + multi-line seeding list (each line becomes utm_content, ready for Google Sheets/CSV).
- Instant QR code generation + persistent local history + CSV export.
"""
from __future__ import annotations

import asyncio
import csv
import datetime
import io
import json
import re
import time
import uuid
from typing import Any, Optional
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

import aiohttp

from .config import DATA_DIR
from .fast_net import create_fast_aiohttp_connector
from .toolkit import generate_qr_code

SHORT_HISTORY_FILE = DATA_DIR / "short_links.json"

UTM_SOURCE_PRESETS = ["facebook", "zalo", "tiktok", "youtube", "google", "instagram", "threads"]
UTM_MEDIUM_PRESETS = ["seeding", "social", "cpc", "email"]


def normalize_target_url(raw_url: str) -> str:
    u = (raw_url or "").strip()
    if not u:
        raise ValueError("Vui lòng nhập đường dẫn cần rút gọn.")
    if not re.match(r"^https?://", u, re.I):
        u = "https://" + u
    parsed = urlparse(u)
    if not parsed.netloc or "." not in parsed.netloc:
        raise ValueError("Đường dẫn không hợp lệ (cần có tên miền, ví dụ https://example.com).")
    return u


def sanitize_alias(alias: Optional[str]) -> str:
    raw = (alias or "").strip().lower()
    if not raw:
        return ""
    cleaned = re.sub(r"[^a-z0-9_-]", "-", raw)
    cleaned = re.sub(r"-{2,}", "-", cleaned).strip("-")
    if len(cleaned) < 5 or len(cleaned) > 30:
        raise ValueError("Đuôi link tự đặt cần từ 5 đến 30 ký tự (chữ thường không dấu, số, gạch ngang).")
    if cleaned.isdigit():
        raise ValueError("Đuôi link tự đặt không được chỉ gồm toàn chữ số.")
    return cleaned


def build_utm_url(
    raw_url: str,
    utm_source: str = "",
    utm_medium: str = "",
    utm_campaign: str = "",
    utm_content: str = "",
    utm_term: str = "",
) -> str:
    base = normalize_target_url(raw_url)
    utm_pairs = [
        ("utm_source", (utm_source or "").strip()),
        ("utm_medium", (utm_medium or "").strip()),
        ("utm_campaign", (utm_campaign or "").strip()),
        ("utm_content", (utm_content or "").strip()),
        ("utm_term", (utm_term or "").strip()),
    ]
    utm_pairs = [(k, v) for k, v in utm_pairs if v]
    if not utm_pairs:
        return base

    parsed = urlparse(base)
    existing = [(k, v) for (k, v) in parse_qsl(parsed.query, keep_blank_values=True) if k not in dict(utm_pairs)]
    merged = existing + utm_pairs
    return urlunparse(parsed._replace(query=urlencode(merged, doseq=True)))


async def _shorten_isgd(session: aiohttp.ClientSession, url: str, alias: str = "", host: str = "is.gd") -> str:
    params = {"format": "json", "url": url}
    if alias:
        params["shorturl"] = alias
    api_url = f"https://{host}/create.php?{urlencode(params)}"
    async with session.get(api_url, headers={"User-Agent": "HyperDM/2.8"}) as resp:
        txt = await resp.text()
        try:
            data = json.loads(txt)
        except Exception:
            raise RuntimeError(f"{host} trả về dữ liệu không hợp lệ (HTTP {resp.status}).")
        if data.get("shorturl"):
            return str(data["shorturl"]).strip()
        err = data.get("errormessage") or f"HTTP {resp.status}"
        raise RuntimeError(f"{host}: {err}")


async def _shorten_tinyurl(session: aiohttp.ClientSession, url: str, alias: str = "") -> str:
    params = {"url": url}
    if alias:
        params["alias"] = alias
    api_url = f"https://tinyurl.com/api-create.php?{urlencode(params)}"
    async with session.get(api_url, headers={"User-Agent": "HyperDM/2.8"}) as resp:
        txt = (await resp.text()).strip()
        if resp.status == 200 and txt.startswith("http"):
            return txt
        raise RuntimeError(f"TinyURL: {txt or f'HTTP {resp.status}'}")


async def _shorten_clckru(session: aiohttp.ClientSession, url: str) -> str:
    api_url = f"https://clck.ru/--?{urlencode({'url': url})}"
    async with session.get(api_url, headers={"User-Agent": "HyperDM/2.9"}) as resp:
        txt = (await resp.text()).strip()
        if resp.status == 200 and txt.startswith("http"):
            return txt
        raise RuntimeError(f"clck.ru: {txt or f'HTTP {resp.status}'}")


async def _shorten_dagd(session: aiohttp.ClientSession, url: str, alias: str = "") -> str:
    params = {"url": url}
    if alias:
        params["shorturl"] = alias
    api_url = f"https://da.gd/s?{urlencode(params)}"
    async with session.get(api_url, headers={"User-Agent": "HyperDM/2.8"}) as resp:
        txt = (await resp.text()).strip()
        if resp.status == 200 and txt.startswith("http"):
            return txt
        raise RuntimeError(f"da.gd: {txt or f'HTTP {resp.status}'}")


def _load_history() -> list[dict[str, Any]]:
    if not SHORT_HISTORY_FILE.exists():
        return []
    try:
        data = json.loads(SHORT_HISTORY_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except Exception:
        return []


def _save_history(items: list[dict[str, Any]]) -> None:
    try:
        SHORT_HISTORY_FILE.write_text(json.dumps(items[:500], ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        pass


def list_short_history() -> list[dict[str, Any]]:
    return _load_history()


def delete_short_history_item(item_id: str) -> list[dict[str, Any]]:
    items = [it for it in _load_history() if it.get("id") != item_id]
    _save_history(items)
    return items


def clear_short_history() -> list[dict[str, Any]]:
    _save_history([])
    return []


def export_history_csv(items: Optional[list[dict[str, Any]]] = None) -> str:
    rows = items if items is not None else _load_history()
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["Link ngắn", "Link đích đầy đủ", "Nhà cung cấp", "utm_source", "utm_medium", "utm_campaign", "utm_content", "Ngày tạo"])
    for it in rows:
        utm = it.get("utm") or {}
        writer.writerow([
            it.get("short_url", ""),
            it.get("target_url", ""),
            it.get("provider", ""),
            utm.get("source", ""),
            utm.get("medium", ""),
            utm.get("campaign", ""),
            utm.get("content", ""),
            it.get("created_at", ""),
        ])
    return "\ufeff" + buf.getvalue()


async def shorten_single_url(
    url: str,
    custom_alias: str = "",
    provider: str = "auto",
    utm_source: str = "",
    utm_medium: str = "",
    utm_campaign: str = "",
    utm_content: str = "",
    utm_term: str = "",
    include_qr: bool = True,
    save_history: bool = True,
) -> dict[str, Any]:
    alias = sanitize_alias(custom_alias) if (custom_alias or "").strip() else ""
    target_url = build_utm_url(
        url,
        utm_source=utm_source,
        utm_medium=utm_medium,
        utm_campaign=utm_campaign,
        utm_content=utm_content,
        utm_term=utm_term,
    )

    prov = (provider or "auto").strip().lower()
    timeout = aiohttp.ClientTimeout(total=8, connect=4)
    connector = create_fast_aiohttp_connector(limit=16, limit_per_host=8)
    short_url = ""
    used_provider = ""
    errors: list[str] = []

    async def _call_provider(session: aiohttp.ClientSession, p: str) -> tuple[str, str]:
        if p == "tinyurl":
            return await _shorten_tinyurl(session, target_url, ""), "tinyurl.com"
        if p == "vgd":
            return await _shorten_isgd(session, target_url, alias, host="v.gd"), "v.gd"
        if p == "clckru":
            return await _shorten_clckru(session, target_url), "clck.ru"
        if p == "isgd":
            return await _shorten_isgd(session, target_url, alias, host="is.gd"), "is.gd"
        if p == "dagd":
            return await _shorten_dagd(session, target_url, alias), "da.gd"
        raise RuntimeError(f"Unknown provider: {p}")

    async with aiohttp.ClientSession(timeout=timeout, connector=connector) as session:
        if prov in ("tinyurl", "vgd", "clckru", "isgd", "dagd"):
            try:
                short_url, used_provider = await _call_provider(session, prov)
            except Exception as exc:
                errors.append(str(exc))
        else:
            # PARALLEL RACE: First fast provider wins (~0.5s via TinyURL / ~1.3s via v.gd)!
            race_list = ["vgd", "isgd"] if alias else ["tinyurl", "vgd", "clckru"]
            tasks = [asyncio.create_task(_call_provider(session, p)) for p in race_list]
            try:
                for fut in asyncio.as_completed(tasks):
                    try:
                        su, up = await fut
                        if su and su.startswith("http"):
                            short_url, used_provider = su, up
                            break
                    except Exception as exc:
                        errors.append(str(exc))
            finally:
                for t in tasks:
                    if not t.done():
                        t.cancel()

            # Secondary fallback if race failed
            if not short_url:
                fallback_list = ["dagd"] if alias else ["isgd", "dagd"]
                for p in fallback_list:
                    try:
                        short_url, used_provider = await _call_provider(session, p)
                        if short_url:
                            break
                    except Exception as exc:
                        errors.append(str(exc))

    if not short_url:
        detail = " | ".join(errors[-2:]) if errors else "Không kết nối được dịch vụ rút gọn link."
        if alias and ("already exists" in detail.lower() or "chosen" in detail.lower()):
            raise RuntimeError(f"Đuôi link '{alias}' đã có người sử dụng — hãy thử đuôi khác!")
        raise RuntimeError(f"Không thể rút gọn link: {detail}")

    qr_data_url = ""
    if include_qr:
        try:
            qr_res = generate_qr_code(
                qr_type="url",
                fields={"url": short_url},
                size=420,
                fg_color="#0f172a",
                bg_color="#ffffff",
                dot_style="rounded",
                ecc="M",
            )
            qr_data_url = qr_res.get("png_data_url") or qr_res.get("data_url") or ""
        except Exception:
            qr_data_url = ""

    entry = {
        "id": uuid.uuid4().hex[:10],
        "short_url": short_url,
        "target_url": target_url,
        "provider": used_provider,
        "alias": alias,
        "utm": {
            "source": (utm_source or "").strip(),
            "medium": (utm_medium or "").strip(),
            "campaign": (utm_campaign or "").strip(),
            "content": (utm_content or "").strip(),
            "term": (utm_term or "").strip(),
        },
        "created_at": datetime.datetime.now().strftime("%H:%M %d/%m/%Y"),
        "ts": time.time(),
    }
    if save_history:
        hist = _load_history()
        hist.insert(0, entry)
        _save_history(hist)

    return {
        "ok": True,
        **entry,
        "qr_data_url": qr_data_url,
    }


async def shorten_batch_seeding(
    url: str,
    lines: list[str],
    provider: str = "auto",
    utm_source: str = "",
    utm_medium: str = "",
    utm_campaign: str = "",
    utm_term: str = "",
) -> dict[str, Any]:
    """
    DigiAgent Seeding Mode:
    - Each non-empty line becomes `utm_content` for the destination URL (or if the line itself is an http(s) URL, shortens that URL directly!).
    - Runs smoothly with concurrency limit so 10-30 seeding links finish in ~2-4 seconds.
    """
    clean_lines = [ln.strip() for ln in (lines or []) if ln and ln.strip()][:40]
    if not clean_lines:
        raise ValueError("Vui lòng nhập ít nhất 1 dòng (tên nơi đăng hoặc danh sách URL).")

    sem = asyncio.Semaphore(3)
    results: list[dict[str, Any]] = []

    async def _one(line: str) -> dict[str, Any]:
        async with sem:
            is_direct_url = bool(re.match(r"^https?://", line, re.I))
            try:
                res = await shorten_single_url(
                    url=line if is_direct_url else url,
                    provider=provider,
                    utm_source=utm_source,
                    utm_medium=utm_medium,
                    utm_campaign=utm_campaign,
                    utm_content="" if is_direct_url else line,
                    utm_term=utm_term,
                    include_qr=False,
                    save_history=True,
                )
                return {**res, "label": line}
            except Exception as exc:
                return {"ok": False, "label": line, "error": str(exc)}

    results = await asyncio.gather(*(_one(ln) for ln in clean_lines))
    ok_items = [r for r in results if r.get("ok")]
    return {
        "ok": True,
        "count": len(ok_items),
        "total": len(results),
        "items": results,
        "csv": export_history_csv(ok_items),
    }

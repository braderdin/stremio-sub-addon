#!/usr/bin/env python3
# ==============================================================================
# PROJEK: STREMIO-SUB-ADDON (B2-ACC-SCRIPT - TEST_V8)
# MODUL : X12_camoufox_cookie_seed_v8.py
# FUNGSI:
#   1. Membuka Camoufox (geoip=True, locale='en-US') & halaman Cookie-Editor.
#   2. Menyimpan JSON kuki (clipboard / live / paste / file) secara KEKAL
#      (tanpa TTL) ke kunci Redis baharu: b2:acc_script:v8:camoufox_state.
# ==============================================================================

from __future__ import annotations

import argparse
import base64
import importlib
import json
import os
import shutil
import subprocess
import sys
import time
import zlib
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

# -------------------------------------------------------------
# Penyelarasan Laluan Direktori (sys.path)
# -------------------------------------------------------------
CURRENT_DIR = Path(__file__).resolve().parent
PARENT_DIR = CURRENT_DIR.parent
ROOT_DIR = PARENT_DIR.parent
TEST_DIR = PARENT_DIR / "TEST"

for p in [str(CURRENT_DIR), str(PARENT_DIR), str(ROOT_DIR), str(TEST_DIR)]:
    if p not in sys.path:
        sys.path.insert(0, p)

from camoufox.sync_api import Camoufox  # pyright: ignore[reportMissingImports]

b2_session = importlib.import_module("X08_redis_session_v8")
FORCED_BROWSER_LOCALE: str = b2_session.FORCED_BROWSER_LOCALE

CAMOUFOX_REDIS_KEY = os.getenv(
    "B2_V8_CAMOUFOX_REDIS_KEY",
    "b2:acc_script:v8:camoufox_state",
).strip()
COOKIE_EDITOR_URL = "https://addons.mozilla.org/en-US/firefox/addon/cookie-editor/"


# -------------------------------------------------------------
# Bacaan Papan Keratan (WSL2 Windows / Linux)
# -------------------------------------------------------------
def _read_clipboard_text() -> str:
    cmds: List[List[str]] = []
    if shutil.which("wl-paste"):
        cmds.append(["wl-paste", "--no-newline"])
    if shutil.which("xclip"):
        cmds.append(["xclip", "-selection", "clipboard", "-o"])
    if shutil.which("xsel"):
        cmds.append(["xsel", "--clipboard", "--output"])
    if shutil.which("powershell.exe"):
        cmds.append(["powershell.exe", "-NoProfile", "-Command", "Get-Clipboard -Raw"])

    for cmd in cmds:
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=5)
            if proc.returncode == 0 and proc.stdout.strip():
                return proc.stdout.strip()
        except Exception:
            continue
    return ""


# -------------------------------------------------------------
# Penyeragaman JSON & Simpanan Kekal ke Redis Baharu
# -------------------------------------------------------------
def _parse_cookie_payload(raw_text: str) -> Optional[Dict[str, Any]]:
    raw_text = (raw_text or "").strip()
    if not raw_text:
        return None
    try:
        parsed = json.loads(raw_text)
    except Exception:
        return None

    cookies: List[Dict[str, Any]] = []
    origins: List[Any] = []
    ss_map: Dict[str, Any] = {}

    if isinstance(parsed, list):
        raw_items = parsed
    elif isinstance(parsed, dict):
        raw_cookies_val = parsed.get("cookies")
        raw_items = raw_cookies_val if isinstance(raw_cookies_val, list) else []
        if isinstance(parsed.get("origins"), list):
            origins = parsed["origins"]
        if isinstance(parsed.get("session_storage"), dict):
            ss_map = parsed["session_storage"]
    else:
        return None

    for item in raw_items:
        if isinstance(item, dict):
            nc = b2_session._normalize_playwright_cookie(item)
            if nc is not None:
                cookies.append(nc)

    if not cookies:
        return None

    return {
        "cookies": cookies,
        "origins": origins,
        "session_storage": ss_map,
        "captured_at_utc": datetime.now(timezone.utc).isoformat(),
        "source_engine": "camoufox_v7",
        "forced_locale": FORCED_BROWSER_LOCALE,
        "cookie_domains": sorted({str(c.get("domain") or "") for c in cookies if c.get("domain")}),
        "cookie_names": sorted({str(c.get("name") or "") for c in cookies if c.get("name")}),
    }


MAX_CAMOUFOX_COOKIES = 300


def _prune_priority_camoufox_cookies(cookies: List[Dict[str, Any]], max_count: int = MAX_CAMOUFOX_COOKIES) -> List[Dict[str, Any]]:
    """Menapis kuki tamat tempoh/Backblaze dan mengekalkan maksimum 300 kuki keutamaan (Google & WAF dahulu)."""
    now_ts = time.time()
    priority_domains = (
        "google.", "googleapis.com", "gstatic.com", "youtube.com",
        "googleusercontent.com", "cloudflare.com", "hcaptcha.com", "recaptcha.net",
    )
    waf_names = (
        "cf_clearance", "__cf_bm", "_cfuvid", "optanon",
        "__secure-1psid", "__secure-3psid", "sid", "hsid", "ssid", "apisid", "sapisid",
    )

    dedup: Dict[tuple, Dict[str, Any]] = {}
    for c in cookies:
        if not isinstance(c, dict):
            continue
        dom = str(c.get("domain") or "").strip().lower()
        name = str(c.get("name") or "").strip()
        if not dom or not name or "backblaze.com" in dom:
            continue
        exp = c.get("expires")
        if isinstance(exp, (int, float)) and exp > 0 and exp < (now_ts - 60):
            continue
        key = (dom.lstrip("."), str(c.get("path") or "/"), name)
        dedup[key] = c

    def _score(c: Dict[str, Any]) -> tuple:
        dom = str(c.get("domain") or "").lower()
        name = str(c.get("name") or "").lower()
        is_google_or_sec = 1 if any(p in dom for p in priority_domains) else 0
        is_auth_or_waf = 1 if any(w in name for w in waf_names) else 0
        exp = c.get("expires")
        exp_val = float(exp) if isinstance(exp, (int, float)) and exp > 0 else (now_ts + 86400 * 30)
        return (is_google_or_sec, is_auth_or_waf, exp_val)

    ranked = sorted(dedup.values(), key=_score, reverse=True)
    return ranked[:max_count]


def save_camoufox_state_to_redis(
    state_dict: Dict[str, Any],
    *,
    stage_label: str = "CAMOUFOX_SEED_MANUAL",
) -> Dict[str, Any]:
    """Menyimpan maksimum 300 kuki keutamaan & data pelayar Camoufox terus ke Redis sahaja (tanpa TTL)."""
    raw_cookies = state_dict.get("cookies") or []
    all_cookies = _prune_priority_camoufox_cookies(raw_cookies, max_count=MAX_CAMOUFOX_COOKIES)
    raw_origins = state_dict.get("origins") or []
    origins = []
    for o in raw_origins:
        if not isinstance(o, dict):
            continue
        orig_url = str(o.get("origin") or "").lower()
        if "backblaze.com" in orig_url:
            continue
        o_clean = dict(o)
        if len(json.dumps(o_clean, separators=(",", ":"))) > 120_000:
            o_clean.pop("indexedDB", None)
        origins.append(o_clean)
    ss_map = state_dict.get("session_storage") or {}
    cookie_domains = sorted({str(c.get("domain") or "") for c in all_cookies if isinstance(c, dict) and c.get("domain")})
    cookie_names = sorted({str(c.get("name") or "") for c in all_cookies if isinstance(c, dict) and c.get("name")})

    state_dict["cookies"] = all_cookies
    state_dict["origins"] = origins
    state_dict["session_storage"] = ss_map
    state_dict["cookie_domains"] = cookie_domains
    state_dict["cookie_names"] = cookie_names
    if cookie_domains:
        primary_domain = next((d.lstrip(".") for d in cookie_domains if d.lstrip(".")), "")
        if primary_domain and "backblaze.com" not in primary_domain:
            state_dict["site"] = f"https://{primary_domain}"
    state_dict["source_engine"] = "camoufox_v7"
    state_dict["stage_label"] = stage_label

    store = b2_session.UpstashPermanentStore()
    if not store.is_configured():
        return {
            "ok": False,
            "redis_key": CAMOUFOX_REDIS_KEY,
            "error": "Konfigurasi Upstash Redis tidak ditemui dalam .env.local",
        }

    raw_bytes = json.dumps(state_dict, separators=(",", ":")).encode("utf-8")
    compressed_b64 = base64.b64encode(zlib.compress(raw_bytes, level=9)).decode("ascii")
    idb_count = sum(len(o.get("indexedDB") or []) for o in origins if isinstance(o, dict))
    ss_origins = len(ss_map) if isinstance(ss_map, dict) else 0

    envelope = {
        "compressed_b64": compressed_b64,
        "captured_at_utc": state_dict.get("captured_at_utc", ""),
        "source_engine": "camoufox_v7",
        "stage_label": stage_label,
        "forced_locale": FORCED_BROWSER_LOCALE,
        "cookies_count": len(all_cookies),
        "cookie_domains": cookie_domains,
        "origins_count": len(origins),
        "indexed_db_count": idb_count,
        "session_storage_origins": ss_origins,
    }
    res = store.set_permanent(CAMOUFOX_REDIS_KEY, json.dumps(envelope, separators=(",", ":")))
    return {
        "ok": bool(res.get("ok")),
        "redis_key": CAMOUFOX_REDIS_KEY,
        "transport": res.get("transport", ""),
        "cookies_count": len(all_cookies),
        "cookie_domains": cookie_domains,
        "origins_count": len(origins),
        "indexed_db_count": idb_count,
        "session_storage_origins": ss_origins,
        "error": res.get("error"),
    }


def load_camoufox_state_from_redis() -> Optional[Dict[str, Any]]:
    """Membaca semua kuki & data pelayar Camoufox terus daripada Redis sahaja."""
    store = b2_session.UpstashPermanentStore()
    if not store.is_configured():
        return None
    try:
        res = store.get_value(CAMOUFOX_REDIS_KEY)
        raw_val = res.get("result")
        if not raw_val:
            return None
        envelope = json.loads(raw_val) if isinstance(raw_val, str) else raw_val
        if isinstance(envelope, dict) and envelope.get("compressed_b64"):
            raw_json = zlib.decompress(base64.b64decode(str(envelope["compressed_b64"]))).decode("utf-8")
            parsed = json.loads(raw_json)
            if isinstance(parsed, dict) and parsed.get("cookies"):
                return parsed
    except Exception as exc:
        print(f"[!] [REDIS CAMOUFOX] Info bacaan sesi: {exc}")
    return None


def _read_multiline_paste() -> str:
    print("[*] Tampal JSON kuki di bawah, kemudian taip EOF pada baris baharu:")
    lines: List[str] = []
    while True:
        try:
            line = input()
        except EOFError:
            break
        if line.strip() == "EOF":
            break
        lines.append(line)
    return "\n".join(lines).strip()


# -------------------------------------------------------------
# Aliran Utama Pelayar Camoufox + Cookie-Editor
# -------------------------------------------------------------
def run_camoufox_cookie_seed(start_url: str = "") -> None:
    print(f"[X12] Kunci Redis baharu: {CAMOUFOX_REDIS_KEY} | locale={FORCED_BROWSER_LOCALE} | geoip=True")
    saved_state = load_camoufox_state_from_redis()
    if isinstance(saved_state, dict) and saved_state.get("cookies"):
        print(
            f"[X12] Sesi Redis dimuatkan: {len(saved_state['cookies'])} kuki | "
            f"domain={saved_state.get('cookie_domains', [])}"
        )

    with Camoufox(headless=False, geoip=True, locale=FORCED_BROWSER_LOCALE, i_know_what_im_doing=True) as browser:
        context_kwargs: Dict[str, Any] = {
            "viewport": {"width": 1280, "height": 720},
            "locale": FORCED_BROWSER_LOCALE,
            "extra_http_headers": {"Accept-Language": "en-US,en;q=0.9"},
        }
        if isinstance(saved_state, dict) and saved_state.get("cookies"):
            context_kwargs["storage_state"] = saved_state

        context = browser.new_context(**context_kwargs)
        if isinstance(saved_state, dict) and saved_state.get("cookies") and hasattr(b2_session, "inject_b2_session_scripts"):
            try:
                b2_session.inject_b2_session_scripts(context, saved_state)
            except Exception as inj_exc:
                print(f"[!] [X12] Info suntikan skrip sesi: {inj_exc}")

        page = context.new_page()
        page.goto(COOKIE_EDITOR_URL, wait_until="domcontentloaded", timeout=45000)

        target_url = (start_url or "").strip() or (
            str(saved_state.get("site") or "").strip() if isinstance(saved_state, dict) else ""
        )
        tab2 = context.new_page()
        if target_url:
            tab2.goto(target_url, wait_until="domcontentloaded", timeout=45000)

        print("\nArahan terminal:")
        print("  [Enter] = Ambil JSON dari clipboard (selepas Export -> JSON di Cookie-Editor)")
        print("  live    = Eksport terus sesi Camoufox yang sedang terbuka")
        print("  paste   = Tampal JSON secara manual (taip EOF untuk simpan)")
        print("  q       = Tutup pelayar & keluar\n")

        try:
            while True:
                cmd = input("Arahan [Enter/live/paste/q]: ").strip().lower()
                if cmd == "q":
                    break

                state_dict: Optional[Dict[str, Any]] = None
                stage_label = "CAMOUFOX_SEED_MANUAL"

                if cmd == "live":
                    active_pg = context.pages[-1] if context.pages else page
                    state_dict = b2_session.export_b2_browser_state(context, active_pg)
                    stage_label = "CAMOUFOX_LIVE_EXPORT"
                elif cmd == "paste":
                    state_dict = _parse_cookie_payload(_read_multiline_paste())
                else:
                    state_dict = _parse_cookie_payload(_read_clipboard_text())
                    if state_dict is None:
                        print("[!] Tiada JSON kuki sah di clipboard. Cuba 'live' atau 'paste'.")
                        continue

                if not state_dict or not state_dict.get("cookies"):
                    print("[!] Data JSON kuki tidak sah atau kosong.")
                    continue

                cleaned_new_cookies = [
                    c for c in (state_dict.get("cookies") or [])
                    if isinstance(c, dict) and "backblaze.com" not in str(c.get("domain") or "").lower()
                ]
                if not cleaned_new_cookies:
                    print("[!] Tiada kuki sah bukan Backblaze ditemui — simpanan Redis sedia ada dikekalkan.")
                    continue

                state_dict["cookies"] = cleaned_new_cookies
                state_dict["origins"] = [
                    o for o in (state_dict.get("origins") or [])
                    if isinstance(o, dict) and "backblaze.com" not in str(o.get("origin") or "").lower()
                ]
                merged_state = b2_session.merge_storage_states(saved_state, state_dict) or state_dict
                merged_cookies = [
                    c for c in (merged_state.get("cookies") or [])
                    if isinstance(c, dict) and "backblaze.com" not in str(c.get("domain") or "").lower()
                ]
                merged_state["cookies"] = merged_cookies
                save_res = save_camoufox_state_to_redis(merged_state, stage_label=stage_label)
                if save_res.get("ok"):
                    saved_state = merged_state
                print(json.dumps(save_res, indent=2, ensure_ascii=False))
        finally:
            try:
                context.close()
            except Exception:
                pass


# -------------------------------------------------------------
# CLI & Dry Run
# -------------------------------------------------------------
if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="X12 Camoufox Cookie Seed V7")
    parser.add_argument("--dry-run", action="store_true", help="Semak konfigurasi Redis & laluan tanpa buka pelayar.")
    parser.add_argument("--url", type=str, default="", help="URL tab kedua pilihan semasa pelayar dibuka.")
    args = parser.parse_args()

    if args.dry_run:
        store = b2_session.UpstashPermanentStore()
        print(json.dumps({
            "ok": True,
            "module": "X12_camoufox_cookie_seed_v8",
            "mode": "DRY_RUN",
            "redis_key": CAMOUFOX_REDIS_KEY,
            "redis_configured": store.is_configured(),
            "forced_locale": FORCED_BROWSER_LOCALE,
            "storage_mode": "REDIS_ONLY",
        }, indent=2, ensure_ascii=False))
    else:
        run_camoufox_cookie_seed(args.url)

#!/usr/bin/env python3
# ==============================================================================
# PROJEK: STREMIO-SUB-ADDON (B2-ACC-SCRIPT - TEST_V7)
# MODUL : X12_camoufox_cookie_seed_v7.py
# FUNGSI:
#   1. Membuka Camoufox (geoip=True, locale='en-US') & halaman Cookie-Editor.
#   2. Menyimpan JSON kuki (clipboard / live / paste / file) secara KEKAL
#      (tanpa TTL) ke kunci Redis baharu: b2:acc_script:v7:camoufox_state.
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

b2_session = importlib.import_module("X08_redis_session_v7")
FORCED_BROWSER_LOCALE: str = b2_session.FORCED_BROWSER_LOCALE
TEMP_DIR: Path = b2_session.TEMP_DIR
TEMP_DIR.mkdir(parents=True, exist_ok=True)

CAMOUFOX_REDIS_KEY = os.getenv(
    "B2_V7_CAMOUFOX_REDIS_KEY",
    "b2:acc_script:v7:camoufox_state",
).strip()
CAMOUFOX_MANUAL_JSON_PATH: Path = ROOT_DIR / "temp" / "kuki_manual_baru_v7.json"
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


def save_camoufox_state_to_redis(
    state_dict: Dict[str, Any],
    *,
    stage_label: str = "CAMOUFOX_SEED_MANUAL",
) -> Dict[str, Any]:
    """Menyimpan semua kuki (tanpa had) & data pelayar terus ke Redis sahaja (tiada fail lokal)."""
    all_cookies = state_dict.get("cookies") or []
    origins = state_dict.get("origins") or []
    ss_map = state_dict.get("session_storage") or {}
    cookie_domains = sorted({str(c.get("domain") or "") for c in all_cookies if isinstance(c, dict) and c.get("domain")})
    cookie_names = sorted({str(c.get("name") or "") for c in all_cookies if isinstance(c, dict) and c.get("name")})

    state_dict["cookies"] = all_cookies
    state_dict["origins"] = origins
    state_dict["session_storage"] = ss_map
    state_dict["cookie_domains"] = cookie_domains
    state_dict["cookie_names"] = cookie_names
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
    with Camoufox(headless=False, geoip=True, locale=FORCED_BROWSER_LOCALE) as browser:
        context = browser.new_context(
            viewport={"width": 1280, "height": 720},
            locale=FORCED_BROWSER_LOCALE,
            extra_http_headers={"Accept-Language": "en-US,en;q=0.9"},
        )
        page = context.new_page()
        page.goto(COOKIE_EDITOR_URL, wait_until="domcontentloaded", timeout=45000)

        if start_url:
            tab2 = context.new_page()
            tab2.goto(start_url, wait_until="domcontentloaded", timeout=45000)

        print("\nArahan terminal:")
        print("  [Enter] = Ambil JSON dari clipboard (selepas Export -> JSON di Cookie-Editor)")
        print("  live    = Eksport terus sesi Camoufox yang sedang terbuka")
        print("  paste   = Tampal JSON secara manual (taip EOF untuk simpan)")
        print("  file    = Baca dari temp/camoufox_manual_cookies.json")
        print("  q       = Tutup pelayar & keluar\n")

        try:
            while True:
                cmd = input("Arahan [Enter/live/paste/file/q]: ").strip().lower()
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
                elif cmd == "file":
                    if not CAMOUFOX_MANUAL_JSON_PATH.exists():
                        print(f"[!] Fail tidak wujud: {CAMOUFOX_MANUAL_JSON_PATH}")
                        continue
                    state_dict = _parse_cookie_payload(
                        CAMOUFOX_MANUAL_JSON_PATH.read_text(encoding="utf-8", errors="ignore")
                    )
                else:
                    state_dict = _parse_cookie_payload(_read_clipboard_text())
                    if state_dict is None:
                        print("[!] Tiada JSON kuki sah di clipboard. Cuba 'live' atau 'paste'.")
                        continue

                if not state_dict or not state_dict.get("cookies"):
                    print("[!] Data JSON kuki tidak sah atau kosong.")
                    continue

                print(json.dumps(save_camoufox_state_to_redis(state_dict, stage_label=stage_label), indent=2, ensure_ascii=False))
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
            "module": "X12_camoufox_cookie_seed_v7",
            "mode": "DRY_RUN",
            "redis_key": CAMOUFOX_REDIS_KEY,
            "redis_configured": store.is_configured(),
            "forced_locale": FORCED_BROWSER_LOCALE,
            "storage_mode": "REDIS_ONLY",
            "manual_json_path": str(CAMOUFOX_MANUAL_JSON_PATH),
        }, indent=2, ensure_ascii=False))
    else:
        run_camoufox_cookie_seed(args.url)

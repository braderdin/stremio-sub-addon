#!/usr/bin/env python3
# ==============================================================================
# PROJEK: STREMIO-SUB-ADDON (B2-ACC-SCRIPT - TEST_A1)
# MODUL : X13_edge_cookie_seed01_v7.py
# FUNGSI:
#   1. Membuka Microsoft Edge asli (stealth, locale='en-US') dengan sambungan
#      Cookie-Editor dipramuat (--load-extension) & laman https://www.google.com/.
#   2. Menyimpan JSON kuki (clipboard / live / paste) secara KEKAL (tanpa TTL)
#      ke kunci Redis Edge sedia ada: b2:acc_script:a1:edge_state.
# ==============================================================================

from __future__ import annotations

import argparse
import base64
import importlib
import io
import json
import os
import shutil
import subprocess
import sys
import urllib.request
import zipfile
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

from playwright.sync_api import sync_playwright

b2_session = importlib.import_module("X08_redis_session_a1")
FORCED_BROWSER_LOCALE: str = b2_session.FORCED_BROWSER_LOCALE
TEMP_DIR: Path = b2_session.TEMP_DIR
TEMP_DIR.mkdir(parents=True, exist_ok=True)

EDGE_REDIS_KEY: str = os.getenv(
    "B2_A1_EDGE_REDIS_KEY",
    b2_session.REDIS_B2_SESSION_KEY,
).strip()
EDGE_LINUX_BINARY = Path("/usr/bin/microsoft-edge")
EDGE_LINUX_PROFILE: Path = TEMP_DIR / "linux_edge_profile_v6"
COOKIE_EDITOR_EXT_DIR: Path = TEMP_DIR / "cookie_editor_edge_ext"
COOKIE_EDITOR_CRX_URL = (
    "https://clients2.google.com/service/update2/crx"
    "?response=redirect&prodversion=131.0.0.0&acceptformat=crx2,crx3"
    "&x=id%3Dhlkenndednhfkekhgcdicdfddnkalmdm%26uc"
)
DEFAULT_TARGET_URL = "https://www.google.com/"

EDGE_STEALTH_INIT_JS = """
// Stealth initialization script for Edge
Object.defineProperty(navigator, 'webdriver', { get: () => undefined });
Object.defineProperty(navigator, 'language', { get: () => 'en-US' });
Object.defineProperty(navigator, 'languages', { get: () => ['en-US', 'en'] });
if (!window.chrome) { window.chrome = { runtime: {} }; }
"""

def resolve_cloudflare_turnstile_edge(page, max_retries: int = 10):
    """Pemeriksaan dan klik cabaran Cloudflare Turnstile untuk Edge."""
    for _ in range(max_retries):
        try:
            for frame in page.frames:
                if "challenges.cloudflare.com" in frame.url or "turnstile" in frame.url:
                    chk = frame.query_selector("input[type=checkbox], .ctp-checkbox-label, #challenge-stage")
                    if chk:
                        print("[*] [X13] Mengklik cabaran Cloudflare Turnstile...")
                        chk.click()
                        page.wait_for_timeout(3000)

            content = page.content().lower()
            if "just a moment" not in content and "attention required" not in content:
                break
        except Exception:
            pass
        page.wait_for_timeout(3000)




def _ensure_cookie_editor_extension() -> Optional[Path]:
    manifest_path = COOKIE_EDITOR_EXT_DIR / "manifest.json"
    if manifest_path.exists():
        return COOKIE_EDITOR_EXT_DIR

    try:
        req = urllib.request.Request(
            COOKIE_EDITOR_CRX_URL,
            headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Edg/131.0.0.0"},
        )
        with urllib.request.urlopen(req, timeout=25) as resp:
            crx_bytes = resp.read()
        zip_start = crx_bytes.index(b"PK\x03\x04")
        COOKIE_EDITOR_EXT_DIR.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(io.BytesIO(crx_bytes[zip_start:])) as zf:
            zf.extractall(COOKIE_EDITOR_EXT_DIR)
        if manifest_path.exists():
            return COOKIE_EDITOR_EXT_DIR
    except Exception as exc:
        print(f"[!] Info muat turun Cookie-Editor CRX (boleh guna mod 'live'): {exc}")
    return None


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
# Penyeragaman JSON & Simpanan Kekal ke Redis Edge Sedia Ada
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
        "source_engine": "real_edge_a1",
        "forced_locale": FORCED_BROWSER_LOCALE,
        "cookie_domains": sorted({str(c.get("domain") or "") for c in cookies if c.get("domain")}),
        "cookie_names": sorted({str(c.get("name") or "") for c in cookies if c.get("name")}),
    }


def save_edge_state_to_redis(
    state_dict: Dict[str, Any],
    *,
    stage_label: str = "EDGE_SEED_MANUAL",
) -> Dict[str, Any]:
    """Menyimpan semua kuki & data pelayar Edge terus ke Redis sahaja (tanpa TTL)."""
    all_cookies = state_dict.get("cookies") or []
    origins = state_dict.get("origins") or []
    ss_map = state_dict.get("session_storage") or {}
    cookie_domains = sorted({str(c.get("domain") or "") for c in all_cookies if isinstance(c, dict) and c.get("domain")})
    cookie_names = sorted({str(c.get("name") or "") for c in all_cookies if isinstance(c, dict) and c.get("name")})

    if cookie_domains:
        primary_domain = next((d.lstrip(".") for d in cookie_domains if d.lstrip(".")), "")
        if primary_domain and "backblaze.com" not in primary_domain:
            state_dict["site"] = f"https://{primary_domain}"

    state_dict["cookies"] = all_cookies
    state_dict["origins"] = origins
    state_dict["session_storage"] = ss_map
    state_dict["cookie_domains"] = cookie_domains
    state_dict["cookie_names"] = cookie_names
    state_dict["source_engine"] = "real_edge_a1"
    state_dict["stage_label"] = stage_label

    store = b2_session.UpstashPermanentStore()
    if not store.is_configured():
        return {
            "ok": False,
            "redis_key": EDGE_REDIS_KEY,
            "error": "Konfigurasi Upstash Redis tidak ditemui dalam .env.local",
        }

    raw_bytes = json.dumps(state_dict, separators=(",", ":")).encode("utf-8")
    compressed_b64 = base64.b64encode(zlib.compress(raw_bytes, level=9)).decode("ascii")
    idb_count = sum(len(o.get("indexedDB") or []) for o in origins if isinstance(o, dict))
    ss_origins = len(ss_map) if isinstance(ss_map, dict) else 0

    envelope = {
        "compressed_b64": compressed_b64,
        "captured_at_utc": state_dict.get("captured_at_utc", ""),
        "source_engine": "real_edge_a1",
        "stage_label": stage_label,
        "forced_locale": FORCED_BROWSER_LOCALE,
        "cookies_count": len(all_cookies),
        "cookie_domains": cookie_domains,
        "origins_count": len(origins),
        "indexed_db_count": idb_count,
        "session_storage_origins": ss_origins,
    }
    res = store.set_permanent(EDGE_REDIS_KEY, json.dumps(envelope, separators=(",", ":")))
    return {
        "ok": bool(res.get("ok")),
        "redis_key": EDGE_REDIS_KEY,
        "transport": res.get("transport", ""),
        "cookies_count": len(all_cookies),
        "cookie_domains": cookie_domains,
        "origins_count": len(origins),
        "indexed_db_count": idb_count,
        "session_storage_origins": ss_origins,
        "error": res.get("error"),
    }


def load_edge_state_from_redis() -> Optional[Dict[str, Any]]:
    """Membaca semua kuki & data pelayar Edge terus daripada Redis sahaja."""
    store = b2_session.UpstashPermanentStore()
    if not store.is_configured():
        return None
    try:
        res = store.get_value(EDGE_REDIS_KEY)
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
        print(f"[!] [REDIS EDGE] Info bacaan sesi: {exc}")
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
# Aliran Utama Pelayar Microsoft Edge + Cookie-Editor
# -------------------------------------------------------------
def run_edge_cookie_seed(start_url: str = "") -> None:
    if not EDGE_LINUX_BINARY.exists():
        raise FileNotFoundError(f"Binari Microsoft Edge tidak ditemui: {EDGE_LINUX_BINARY}")

    EDGE_LINUX_PROFILE.mkdir(parents=True, exist_ok=True)
    ext_dir = _ensure_cookie_editor_extension()
    saved_state = load_edge_state_from_redis()
    saved_cookies: List[Dict[str, Any]] = []
    if isinstance(saved_state, dict) and isinstance(saved_state.get("cookies"), list):
        for item in saved_state["cookies"]:
            if isinstance(item, dict):
                nc = b2_session._normalize_playwright_cookie(item)
                if nc is not None and "backblaze.com" not in str(nc.get("domain") or "").lower():
                    saved_cookies.append(nc)

    target_url = start_url.strip() or (
        str(saved_state.get("site") or "").strip() if isinstance(saved_state, dict) else ""
    ) or DEFAULT_TARGET_URL
    print(f"[X13] Kunci Redis Edge: {EDGE_REDIS_KEY} | locale={FORCED_BROWSER_LOCALE} | profil={EDGE_LINUX_PROFILE.name}")
    if saved_cookies:
        print(
            f"[X13] Sesi Redis Edge dimuatkan: {len(saved_cookies)} kuki | "
            f"domain={saved_state.get('cookie_domains', []) if isinstance(saved_state, dict) else []}"
        )

    launch_args = [
        "--disable-blink-features=AutomationControlled",
        "--lang=en-US",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-infobars",
        "--hide-crash-restore-bubble",
        "--disable-save-password-bubble",
    ]
    if ext_dir is not None:
        launch_args.extend([
            f"--disable-extensions-except={ext_dir}",
            f"--load-extension={ext_dir}",
        ])

    pw = sync_playwright().start()
    context = None
    try:
        context = pw.chromium.launch_persistent_context(
            user_data_dir=str(EDGE_LINUX_PROFILE),
            executable_path=str(EDGE_LINUX_BINARY),
            headless=False,
            viewport={"width": 1280, "height": 720},
            locale=FORCED_BROWSER_LOCALE,
            extra_http_headers={"Accept-Language": "en-US,en;q=0.9"},
            ignore_default_args=["--enable-automation"],
            args=launch_args,
        )
        context.add_init_script(EDGE_STEALTH_INIT_JS)
        if saved_cookies:
            context.add_cookies(saved_cookies)  # type: ignore[arg-type]
            if isinstance(saved_state, dict) and hasattr(b2_session, "inject_b2_session_scripts"):
                try:
                    b2_session.inject_b2_session_scripts(context, saved_state)
                except Exception as inj_exc:
                    print(f"[!] [X13] Info suntikan skrip sesi Edge: {inj_exc}")

        page = context.pages[0] if context.pages else context.new_page()
        page.goto(target_url, wait_until="domcontentloaded", timeout=45000)

        # Check for Cloudflare Turnstile
        resolve_cloudflare_turnstile_edge(page, max_retries=5)

        print("\nArahan terminal:")
        print("  [Enter] = Ambil JSON dari clipboard (klik ikon Extensions -> Cookie-Editor -> Export -> JSON)")
        print("  live    = Eksport terus sesi Edge yang sedang terbuka")
        print("  paste   = Tampal JSON secara manual (taip EOF untuk simpan)")
        print("  q       = Tutup pelayar & keluar\n")

        while True:
            cmd = input("Arahan [Enter/live/paste/q]: ").strip().lower()
            if cmd == "q":
                break

            state_dict: Optional[Dict[str, Any]] = None
            stage_label = "EDGE_SEED_MANUAL"

            if cmd == "live":
                active_pg = context.pages[-1] if context.pages else page
                state_dict = b2_session.export_b2_browser_state(context, active_pg)
                stage_label = "EDGE_LIVE_EXPORT"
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
            save_res = save_edge_state_to_redis(merged_state, stage_label=stage_label)
            if save_res.get("ok"):
                saved_state = merged_state
            print(json.dumps(save_res, indent=2, ensure_ascii=False))
    finally:
        try:
            if context is not None:
                context.close()
        except Exception:
            pass
        try:
            pw.stop()
        except Exception:
            pass


# -------------------------------------------------------------
# CLI & Dry Run
# -------------------------------------------------------------
if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="X13 Microsoft Edge Cookie Seed 01 V7")
    parser.add_argument("--dry-run", action="store_true", help="Semak konfigurasi Redis & binari Edge tanpa buka pelayar.")
    parser.add_argument("--url", type=str, default=DEFAULT_TARGET_URL, help="URL permulaan pelayar Edge.")
    args = parser.parse_args()

    if args.dry_run:
        store = b2_session.UpstashPermanentStore()
        print(json.dumps({
            "ok": True,
            "module": "X13_edge_cookie_seed01_a1",
            "mode": "DRY_RUN",
            "redis_key": EDGE_REDIS_KEY,
            "redis_configured": store.is_configured(),
            "edge_binary_exists": EDGE_LINUX_BINARY.exists(),
            "forced_locale": FORCED_BROWSER_LOCALE,
            "storage_mode": "REDIS_ONLY",
        }, indent=2, ensure_ascii=False))
    else:
        run_edge_cookie_seed(args.url)

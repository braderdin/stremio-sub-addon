#!/usr/bin/env python3
# ==============================================================================
# PROJEK: STREMIO-SUB-ADDON (B2-ACC-SCRIPT - TEST_V7)
# MODUL : X08_redis_session_v6.py
# FUNGSI:
#   1. Membaca UPSTASH_REDIS_REST_URL, UPSTASH_REDIS_REST_TOKEN, dan REDIS_TCP_URL
#      daripada /home/braderdin/stremio-sub-addon/.env.local.
#   2. Mengeksport & menyimpan kuki + localStorage + IndexedDB + sessionStorage
#      pelayar Backblaze secara KEKAL (tanpa TTL) ke Upstash Redis selepas
#      log masuk & pengesahan kod 2FA kali kedua selesai.
#   3. Memuatkan semula sesi tersimpan pada larian ulangan (repeat) serta
#      mengesan & mengklik 'Sign Out' / 'Log Out' sebelum memulakan pendaftaran
#      akaun baharu.
#   4. Memaksa tetapan locale='en-US' supaya bahasa paparan pelayar tidak berubah.
# ==============================================================================

from __future__ import annotations

import argparse
import base64
import importlib
import json
import os
import random
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import zlib
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

# -------------------------------------------------------------
# Penyelarasan Laluan Direktori (sys.path)
# -------------------------------------------------------------
CURRENT_DIR = Path(__file__).resolve().parent           # .../B2-ACC-SCRIPT/TEST_V7
PARENT_DIR = CURRENT_DIR.parent                         # .../B2-ACC-SCRIPT
ROOT_DIR = PARENT_DIR.parent                            # .../stremio-sub-addon
TEST_DIR = PARENT_DIR / "TEST"

for p in [str(CURRENT_DIR), str(PARENT_DIR), str(ROOT_DIR), str(TEST_DIR)]:
    if p not in sys.path:
        sys.path.insert(0, p)

ENV_LOCAL_PATH = ROOT_DIR / ".env.local"
FORCED_BROWSER_LOCALE = "en-US"
REDIS_B2_SESSION_KEY = os.getenv("B2_V6_REDIS_SESSION_KEY", "b2:acc_script:v6:browser_state").strip()


def _load_root_env_local() -> None:
    """Memuatkan pemboleh ubah persekitaran daripada /home/braderdin/stremio-sub-addon/.env.local."""
    if not ENV_LOCAL_PATH.exists():
        return
    try:
        for raw_line in ENV_LOCAL_PATH.read_text(encoding="utf-8", errors="ignore").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            k = k.strip()
            v = v.strip().strip('"').strip("'")
            if k and not os.getenv(k):
                os.environ[k] = v
    except Exception as exc:
        print(f"[!] Amaran bacaan .env.local: {exc}")


_load_root_env_local()

b2_config = importlib.import_module("00_b2_config")
TEMP_DIR: Path = b2_config.TEMP_DIR
TEMP_DIR.mkdir(parents=True, exist_ok=True)
LOCAL_B2_STATE_PATH: Path = TEMP_DIR / "b2_v6_browser_state.json"
MANUAL_COOKIES_PATH: Path = ROOT_DIR / "temp" / "manual_cookies.json"


# -------------------------------------------------------------
# Klien Upstash Redis Kekal (REST Utama + Fallback TCP)
# -------------------------------------------------------------
class UpstashPermanentStore:
    """Pengurus storan kekal (tanpa tamat tempoh) ke Upstash Redis."""

    def __init__(self) -> None:
        _load_root_env_local()
        self.rest_url = str(os.getenv("UPSTASH_REDIS_REST_URL") or "").strip().rstrip("/")
        self.rest_token = str(os.getenv("UPSTASH_REDIS_REST_TOKEN") or "").strip()
        self.tcp_url = str(os.getenv("REDIS_TCP_URL") or "").strip()

    def is_configured(self) -> bool:
        return bool((self.rest_url and self.rest_token) or self.tcp_url)

    def _rest_command(self, cmd_parts: List[Any]) -> Dict[str, Any]:
        if not (self.rest_url and self.rest_token):
            return {"ok": False, "error": "UPSTASH_REDIS_REST_URL / TOKEN tiada dalam .env.local"}
        req = urllib.request.Request(
            self.rest_url,
            data=json.dumps(cmd_parts).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {self.rest_token}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                body = resp.read().decode("utf-8", errors="ignore")
                parsed = json.loads(body) if body else {}
                if isinstance(parsed, dict) and parsed.get("error"):
                    return {"ok": False, "error": str(parsed["error"])}
                return {"ok": True, "result": parsed.get("result") if isinstance(parsed, dict) else parsed}
        except urllib.error.HTTPError as he:
            err_body = he.read().decode("utf-8", errors="ignore")[:200]
            return {"ok": False, "error": f"HTTP {he.code}: {err_body}"}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def _tcp_get_or_set(self, op: str, key: str, value: Optional[str] = None) -> Dict[str, Any]:
        if not self.tcp_url:
            return {"ok": False, "error": "REDIS_TCP_URL tiada"}
        try:
            redis_mod = importlib.import_module("redis")
            client = redis_mod.from_url(self.tcp_url, decode_responses=True, socket_timeout=15)
            if op == "GET":
                return {"ok": True, "result": client.get(key)}
            if op == "SET":
                # Tanpa ex/px supaya disimpan secara kekal
                res = client.set(key, value or "")
                return {"ok": bool(res), "result": "OK" if res else None}
            if op == "PING":
                return {"ok": bool(client.ping()), "result": "PONG"}
            return {"ok": False, "error": f"Operasi TCP tidak disokong: {op}"}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def ping(self) -> Dict[str, Any]:
        if self.rest_url and self.rest_token:
            res = self._rest_command(["PING"])
            if res.get("ok"):
                return {"ok": True, "transport": "UPSTASH_REST", "result": res.get("result")}
        if self.tcp_url:
            res_tcp = self._tcp_get_or_set("PING", "")
            if res_tcp.get("ok"):
                return {"ok": True, "transport": "REDIS_TCP", "result": res_tcp.get("result")}
        return {"ok": False, "error": "Gagal sambung ke Upstash Redis (REST & TCP)"}

    def set_permanent(self, key: str, value: str) -> Dict[str, Any]:
        """Menyimpan nilai secara KEKAL di Redis (tiada parameter EX/PX)."""
        if self.rest_url and self.rest_token:
            res = self._rest_command(["SET", key, value])
            if res.get("ok"):
                return {"ok": True, "transport": "UPSTASH_REST", "key": key}
        if self.tcp_url:
            res_tcp = self._tcp_get_or_set("SET", key, value)
            if res_tcp.get("ok"):
                return {"ok": True, "transport": "REDIS_TCP", "key": key}
        return {"ok": False, "error": "Gagal menyimpan data kekal ke Redis"}

    def get_value(self, key: str) -> Dict[str, Any]:
        if self.rest_url and self.rest_token:
            res = self._rest_command(["GET", key])
            if res.get("ok"):
                return {"ok": True, "transport": "UPSTASH_REST", "result": res.get("result")}
        if self.tcp_url:
            res_tcp = self._tcp_get_or_set("GET", key)
            if res_tcp.get("ok"):
                return {"ok": True, "transport": "REDIS_TCP", "result": res_tcp.get("result")}
        return {"ok": False, "error": "Gagal membaca data daripada Redis"}


# -------------------------------------------------------------
# Eksport, Mampatan & Pemulihan Data Pelayar Lengkap
# -------------------------------------------------------------
def export_b2_browser_state(context: Any, active_page: Any = None) -> Dict[str, Any]:
    """
    Mengeksport kesemua kuki + localStorage + IndexedDB + sessionStorage
    pelayar semasa bagi tujuan simpanan kekal ke Upstash Redis.
    """
    try:
        state_dict: Dict[str, Any] = context.storage_state(indexed_db=True)
    except TypeError:
        state_dict = context.storage_state()

    try:
        all_cookies = context.cookies()
        if isinstance(all_cookies, list) and len(all_cookies) >= len(state_dict.get("cookies") or []):
            state_dict["cookies"] = all_cookies
    except Exception:
        pass

    session_storage_dump: Dict[str, Dict[str, str]] = {}
    pages_to_scan = list(context.pages) if hasattr(context, "pages") else []
    if active_page is not None and active_page not in pages_to_scan:
        pages_to_scan.append(active_page)

    for p in pages_to_scan:
        try:
            origin_and_ss = p.evaluate(
                """() => {
                    const out = {};
                    for (let i = 0; i < window.sessionStorage.length; i++) {
                        const k = window.sessionStorage.key(i);
                        if (k) out[k] = window.sessionStorage.getItem(k) || '';
                    }
                    return { origin: window.location.origin || '', items: out };
                }"""
            )
            if isinstance(origin_and_ss, dict):
                orig = str(origin_and_ss.get("origin") or "")
                items = origin_and_ss.get("items")
                if orig.startswith("http") and isinstance(items, dict) and items:
                    session_storage_dump[orig] = {str(k): str(v) for k, v in items.items()}
        except Exception:
            continue

    ua_str = ""
    if active_page is not None:
        try:
            ua_str = str(active_page.evaluate("() => navigator.userAgent") or "")
        except Exception:
            pass

    cookie_domains = sorted(
        {str(c.get("domain") or "") for c in (state_dict.get("cookies") or []) if c.get("domain")}
    )
    cookie_names = sorted(
        {str(c.get("name") or "") for c in (state_dict.get("cookies") or []) if c.get("name")}
    )

    state_dict["captured_at_utc"] = datetime.now(timezone.utc).isoformat()
    state_dict["site"] = "https://secure.backblaze.com"
    state_dict["forced_locale"] = FORCED_BROWSER_LOCALE
    state_dict["user_agent"] = ua_str
    state_dict["session_storage"] = session_storage_dump
    state_dict["cookie_domains"] = cookie_domains
    state_dict["cookie_names"] = cookie_names
    return state_dict


def inject_b2_session_scripts(context: Any, state_dict: Optional[Dict[str, Any]]) -> None:
    """
    Menyuntik semula sessionStorage mengikut origin serta mengunci bahasa
    navigator kepada en-US sebelum skrip laman Backblaze berjalan.
    """
    ss_map = (
        state_dict.get("session_storage")
        if isinstance(state_dict, dict) and isinstance(state_dict.get("session_storage"), dict)
        else {}
    )
    serialized_ss = json.dumps(ss_map, ensure_ascii=False)
    try:
        context.add_init_script(
            f"""(() => {{
                try {{
                    Object.defineProperty(navigator, 'language', {{ get: () => 'en-US' }});
                    Object.defineProperty(navigator, 'languages', {{ get: () => ['en-US', 'en'] }});
                }} catch (e) {{}}
                try {{
                    const dump = {serialized_ss};
                    const items = dump[window.location.origin];
                    if (items && typeof items === 'object') {{
                        for (const [k, v] of Object.entries(items)) {{
                            window.sessionStorage.setItem(k, String(v));
                        }}
                    }}
                }} catch (e) {{}}
            }})();"""
        )
    except Exception:
        pass


def save_b2_session_to_redis(
    state_dict: Dict[str, Any],
    *,
    account_email: str = "",
    stage_label: str = "POST_2FA_VERIFIED",
) -> Dict[str, Any]:
    """Memampatkan & menyimpan keseluruhan data pelayar Backblaze secara KEKAL ke Redis."""
    TEMP_DIR.mkdir(parents=True, exist_ok=True)
    state_dict["last_account_email"] = account_email
    state_dict["stage_label"] = stage_label
    LOCAL_B2_STATE_PATH.write_text(json.dumps(state_dict, indent=2, ensure_ascii=False), encoding="utf-8")

    store = UpstashPermanentStore()
    if not store.is_configured():
        return {
            "ok": False,
            "redis_key": REDIS_B2_SESSION_KEY,
            "error": "Konfigurasi Upstash Redis tidak ditemui dalam .env.local",
        }

    try:
        raw_bytes = json.dumps(state_dict, separators=(",", ":")).encode("utf-8")
        compressed_b64 = base64.b64encode(zlib.compress(raw_bytes, level=9)).decode("ascii")
        origins = state_dict.get("origins") or []
        idb_count = sum(len(o.get("indexedDB") or []) for o in origins if isinstance(o, dict))
        ss_origins = len(state_dict.get("session_storage") or {})

        envelope = {
            "compressed_b64": compressed_b64,
            "captured_at_utc": state_dict.get("captured_at_utc", ""),
            "last_account_email": account_email,
            "stage_label": stage_label,
            "forced_locale": FORCED_BROWSER_LOCALE,
            "cookies_count": len(state_dict.get("cookies") or []),
            "cookie_domains": state_dict.get("cookie_domains") or [],
            "origins_count": len(origins),
            "indexed_db_count": idb_count,
            "session_storage_origins": ss_origins,
        }
        res = store.set_permanent(REDIS_B2_SESSION_KEY, json.dumps(envelope, separators=(",", ":")))
        if res.get("ok"):
            print(
                f"[✓] [REDIS KEKAL] Kuki & data pelayar disimpan ({len(state_dict.get('cookies') or [])} kuki, "
                f"{len(origins)} origin, {idb_count} IndexedDB, {ss_origins} sessionStorage) -> {REDIS_B2_SESSION_KEY}"
            )
        else:
            print(f"[!] [REDIS] Gagal simpan sesi: {res.get('error')}")
        return {
            "ok": bool(res.get("ok")),
            "redis_key": REDIS_B2_SESSION_KEY,
            "transport": res.get("transport", ""),
            "cookies_count": len(state_dict.get("cookies") or []),
            "origins_count": len(origins),
            "indexed_db_count": idb_count,
            "session_storage_origins": ss_origins,
            "error": res.get("error"),
        }
    except Exception as exc:
        return {"ok": False, "redis_key": REDIS_B2_SESSION_KEY, "error": str(exc)}


def load_b2_session_from_redis() -> Optional[Dict[str, Any]]:
    """
    Memuat turun storage_state lengkap daripada Upstash Redis.
    Pintar: Jika temp/manual_cookies.json baru dikemas kini oleh pengguna (mtime lebih baharu),
    ia akan terus diimport & disegerakkan ke Redis secara automatik.
    """
    manual_mtime = 0.0
    if MANUAL_COOKIES_PATH.exists():
        try:
            manual_mtime = float(MANUAL_COOKIES_PATH.stat().st_mtime)
        except Exception:
            manual_mtime = 0.0

    store = UpstashPermanentStore()
    if store.is_configured():
        try:
            res = store.get_value(REDIS_B2_SESSION_KEY)
            raw_val = res.get("result")
            if raw_val:
                envelope = json.loads(raw_val) if isinstance(raw_val, str) else raw_val
                if isinstance(envelope, dict) and envelope.get("compressed_b64"):
                    raw_json = zlib.decompress(base64.b64decode(str(envelope["compressed_b64"]))).decode("utf-8")
                    parsed = json.loads(raw_json)
                    if isinstance(parsed, dict) and parsed.get("cookies"):
                        saved_manual_mtime = float(parsed.get("manual_cookies_mtime") or 0.0)
                        if manual_mtime > saved_manual_mtime + 1.0:
                            print("[*] [SESI PINTAR] Mengesan temp/manual_cookies.json baru dikemas kini! Menyegerakkan ke Redis...")
                            imp_new = import_manual_cookies_to_redis(MANUAL_COOKIES_PATH)
                            if imp_new.get("ok") and isinstance(imp_new.get("state_dict"), dict):
                                return imp_new["state_dict"]

                        TEMP_DIR.mkdir(parents=True, exist_ok=True)
                        LOCAL_B2_STATE_PATH.write_text(
                            json.dumps(parsed, indent=2, ensure_ascii=False), encoding="utf-8"
                        )
                        domains_cnt = len(parsed.get("cookie_domains") or [])
                        print(
                            f"[✓] [REDIS] Memuatkan {len(parsed.get('cookies') or [])} kuki ({domains_cnt} domain) & data pelayar "
                            f"(sumber: {parsed.get('last_account_email') or '-'})"
                        )
                        return parsed
        except Exception as exc:
            print(f"[!] [REDIS] Info bacaan sesi tersimpan: {exc}")

    if MANUAL_COOKIES_PATH.exists():
        imp_res = import_manual_cookies_to_redis(MANUAL_COOKIES_PATH)
        if imp_res.get("ok") and isinstance(imp_res.get("state_dict"), dict):
            return imp_res["state_dict"]

    if LOCAL_B2_STATE_PATH.exists():
        try:
            parsed_local = json.loads(LOCAL_B2_STATE_PATH.read_text(encoding="utf-8"))
            if isinstance(parsed_local, dict) and parsed_local.get("cookies"):
                print(
                    f"[✓] [LOKAL] Memuatkan {len(parsed_local.get('cookies') or [])} kuki sandaran dari {LOCAL_B2_STATE_PATH.name}"
                )
                return parsed_local
        except Exception:
            pass

    return None


def _normalize_playwright_cookie(raw_c: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Menyeragamkan objek kuki eksport Cookie-Editor kepada skema rasmi Playwright."""
    name = str(raw_c.get("name") or "").strip()
    value = str(raw_c.get("value") or "")
    domain = str(raw_c.get("domain") or ".backblaze.com").strip()
    if not name:
        return None
    if not domain.startswith(".") and "." in domain:
        domain = f".{domain}"

    path_val = str(raw_c.get("path") or "/").strip() or "/"
    secure = bool(raw_c.get("secure", True))
    http_only = bool(raw_c.get("httpOnly", False))

    raw_ss = str(raw_c.get("sameSite") or "").strip().lower()
    if raw_ss == "strict":
        same_site = "Strict"
    elif raw_ss == "lax":
        same_site = "Lax"
    elif raw_ss in ("none", "no_restriction", "unspecified", ""):
        same_site = "None" if secure else "Lax"
    else:
        same_site = "Lax"

    exp_raw = raw_c.get("expirationDate") if raw_c.get("expirationDate") is not None else raw_c.get("expires")
    expires_val: float = -1
    if exp_raw is not None:
        try:
            expires_val = float(exp_raw)
        except Exception:
            expires_val = -1

    cookie_obj: Dict[str, Any] = {
        "name": name,
        "value": value,
        "domain": domain,
        "path": path_val,
        "httpOnly": http_only,
        "secure": secure,
        "sameSite": same_site,
    }
    if expires_val > 0:
        cookie_obj["expires"] = expires_val
    return cookie_obj


def import_manual_cookies_to_redis(cookies_file: Optional[Path] = None) -> Dict[str, Any]:
    """Mengimport kuki manual (Cookie-Editor JSON / storage_state) dan simpan kekal ke Redis."""
    target_file = Path(cookies_file) if cookies_file else MANUAL_COOKIES_PATH
    if not target_file.exists():
        return {"ok": False, "error": f"Fail kuki tidak ditemui: {target_file}"}

    raw_text = target_file.read_text(encoding="utf-8", errors="ignore").strip()
    if not raw_text:
        return {"ok": False, "error": f"Fail {target_file} kosong."}

    try:
        parsed_json = json.loads(raw_text)
    except Exception as exc:
        return {"ok": False, "error": f"Format JSON tidak sah dalam {target_file.name}: {exc}"}

    normalized_cookies: List[Dict[str, Any]] = []
    origins_list: List[Any] = []
    session_storage_map: Dict[str, Any] = {}

    if isinstance(parsed_json, list):
        for item in parsed_json:
            if isinstance(item, dict):
                nc = _normalize_playwright_cookie(item)
                if nc is not None:
                    normalized_cookies.append(nc)
    elif isinstance(parsed_json, dict):
        raw_cookies_val = parsed_json.get("cookies")
        raw_list = raw_cookies_val if isinstance(raw_cookies_val, list) else []
        for item in raw_list:
            if isinstance(item, dict):
                nc = _normalize_playwright_cookie(item)
                if nc is not None:
                    normalized_cookies.append(nc)
        if isinstance(parsed_json.get("origins"), list):
            origins_list = parsed_json["origins"]
        if isinstance(parsed_json.get("session_storage"), dict):
            session_storage_map = parsed_json["session_storage"]

    if not normalized_cookies:
        return {"ok": False, "error": "Tiada kuki sah berjaya diekstrak daripada fail manual_cookies.json."}

    cookie_domains = sorted({str(c.get("domain") or "") for c in normalized_cookies if c.get("domain")})
    cookie_names = sorted({str(c.get("name") or "") for c in normalized_cookies if c.get("name")})

    try:
        src_mtime = float(target_file.stat().st_mtime)
    except Exception:
        src_mtime = time.time()

    state_dict: Dict[str, Any] = {
        "cookies": normalized_cookies,
        "origins": origins_list,
        "session_storage": session_storage_map,
        "captured_at_utc": datetime.now(timezone.utc).isoformat(),
        "manual_cookies_mtime": src_mtime,
        "site": "https://secure.backblaze.com",
        "forced_locale": FORCED_BROWSER_LOCALE,
        "cookie_domains": cookie_domains,
        "cookie_names": cookie_names,
    }

    save_res = save_b2_session_to_redis(
        state_dict,
        account_email="manual_cookies_import",
        stage_label="MANUAL_COOKIES_SEED",
    )
    save_res["cookie_domains"] = cookie_domains
    save_res["cookie_names"] = cookie_names
    save_res["state_dict"] = state_dict
    return save_res


def warmup_session_naturally(page: Any, human_delay_fn: Optional[Callable[[float, float], None]] = None) -> None:
    """
    Memanaskan sesi kuki secara semula jadi di halaman utama Backblaze (skrol bacaan &
    gerakan tetikus organik) supaya pelayar kelihatan seperti pelawat tulen sebelum mendaftar.
    """
    def _wait(a: float = 2.0, b: float = 4.0) -> None:
        if human_delay_fn is not None:
            human_delay_fn(a, b)
        else:
            time.sleep(random.uniform(a, b))

    try:
        print("[*] [WARM-UP KUKI] Melawat halaman utama Backblaze secara semula jadi...")
        page.goto("https://www.backblaze.com/", wait_until="domcontentloaded", timeout=35000)
        _wait(2.0, 3.8)
        vp = page.viewport_size or {"width": 1366, "height": 768}
        w, h = int(vp.get("width", 1366)), int(vp.get("height", 768))
        for _ in range(random.randint(2, 3)):
            page.mouse.move(
                random.randint(180, max(350, w - 180)),
                random.randint(150, max(300, h - 150)),
                steps=random.randint(16, 28),
            )
            time.sleep(random.uniform(0.3, 0.8))
        page.mouse.wheel(0, random.randint(260, 520))
        _wait(1.5, 2.8)
        page.mouse.wheel(0, -random.randint(120, 260))
        _wait(1.2, 2.2)
    except Exception as exc:
        print(f"[*] Info warm-up sesi: {exc}")


# -------------------------------------------------------------
# Pengesanan Sesi Aktif & Auto Log Out Sebelum Pendaftaran Ulangan
# -------------------------------------------------------------
def is_b2_logged_in(page: Any, context: Any) -> bool:
    """Mengesan sama ada pelayar sedang berada dalam sesi log masuk aktif Backblaze."""
    try:
        cur_url = str(page.url or "").lower()
        if any(p in cur_url for p in ("user_signin.htm", "/sign-up/")):
            return False

        if page.locator('#email-field, input[name="email-field"], input[type="password"]').count() > 0:
            try:
                if page.locator('#email-field, input[name="email-field"]').first.is_visible(timeout=800):
                    return False
            except Exception:
                pass

        dom_state = page.evaluate(
            """() => {
                const txt = (document.body.innerText || '').toLowerCase();
                const hasDashboardNav = txt.includes('b2 cloud storage') || txt.includes('application keys') || txt.includes('create a bucket');
                const hasLogoutDom = !!document.querySelector(
                    'a[href*="signout" i], a[href*="logout" i], button[id*="signout" i], button[id*="logout" i]'
                ) || /\\bsign out\\b|\\blog out\\b/.test(txt);
                return { hasDashboardNav, hasLogoutDom };
            }"""
        )
        return bool(
            ("secure.backblaze.com/b2_" in cur_url and dom_state.get("hasDashboardNav"))
            or dom_state.get("hasLogoutDom")
        )
    except Exception:
        return False


def _click_visible_logout_item(page: Any, pause_fn: Callable[[float, float], None]) -> bool:
    """Mencari & mengklik item 'Log Out' / 'Sign Out' yang kelihatan pada DOM (termasuk div/span/li/a/button)."""
    logout_selectors = [
        'a[href*="signout" i]',
        'a[href*="logout" i]',
        'button:has-text("Log Out")',
        'a:has-text("Log Out")',
        '[role="menuitem"]:has-text("Log Out")',
        'li:has-text("Log Out")',
        'div:text-is("Log Out")',
        'span:text-is("Log Out")',
        'button:has-text("Sign Out")',
        'a:has-text("Sign Out")',
        '[role="menuitem"]:has-text("Sign Out")',
        'div:text-is("Sign Out")',
        'span:text-is("Sign Out")',
    ]
    for sel in logout_selectors:
        try:
            loc = page.locator(sel).first
            if loc.is_visible(timeout=900):
                box = loc.bounding_box()
                if box and box.get("width", 0) > 10 and box.get("height", 0) > 10:
                    tx = box["x"] + (box["width"] / 2.0)
                    ty = box["y"] + (box["height"] / 2.0)
                    page.mouse.move(tx, ty, steps=8)
                    pause_fn(0.3, 0.7)
                    page.mouse.click(tx, ty)
                else:
                    loc.click(force=True)
                print(f"[✓] Berjaya klik item '{sel}'.")
                pause_fn(2.2, 3.5)
                return True
        except Exception:
            continue
    return False


def _open_top_right_profile_menu(page: Any, pause_fn: Callable[[float, float], None]) -> bool:
    """Mengesan & mengklik menu profil di bucu atas-kanan papan pemuka Backblaze (seperti avatar + username)."""
    try:
        target_box = page.evaluate(
            """() => {
                const vw = window.innerWidth || 1366;
                const candidates = Array.from(document.querySelectorAll('button, a, [role="button"], header div, nav div, span'));
                let best = null;
                for (const el of candidates) {
                    const r = el.getBoundingClientRect();
                    if (r.top < 0 || r.top > 110 || r.left < vw * 0.65) continue;
                    if (r.width < 24 || r.width > 420 || r.height < 20 || r.height > 80) continue;
                    const txt = (el.innerText || '').trim();
                    if (!txt || txt.toLowerCase() === 'chat' || txt === '?') continue;
                    // Utamakan kotak nama pengguna / avatar di bahagian paling kanan
                    if (!best || r.left > best.x) {
                        best = { x: r.x, y: r.y, width: r.width, height: r.height, label: txt.slice(0, 40) };
                    }
                }
                return best;
            }"""
        )
        if isinstance(target_box, dict) and target_box.get("width", 0) > 0:
            tx = float(target_box["x"]) + (float(target_box["width"]) / 2.0)
            ty = float(target_box["y"]) + (float(target_box["height"]) / 2.0)
            print(f"[*] Membuka menu profil atas-kanan ('{target_box.get('label', '')}')...")
            page.mouse.move(tx, ty, steps=10)
            pause_fn(0.4, 0.8)
            page.mouse.click(tx, ty)
            pause_fn(1.0, 1.8)
            return True
    except Exception as exc:
        print(f"[!] Info buka menu profil atas-kanan: {exc}")
    return False


def sanitize_waf_only_cookies(state_dict: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """Mengekalkan kuki WAF/Cloudflare tanpa membawa kuki log masuk lama (elak klik Log Out)."""
    if not isinstance(state_dict, dict):
        return state_dict
    auth_keywords = ("session", "auth", "token", "login", "user", "sso", "jwt", "sid")
    kept = []
    for c in (state_dict.get("cookies") or []):
        if not isinstance(c, dict):
            continue
        cname = str(c.get("name") or "").lower()
        if any(k in cname for k in auth_keywords) and not cname.startswith("__cf") and "cf_" not in cname:
            continue
        kept.append(c)
    cleaned = dict(state_dict)
    cleaned["cookies"] = kept
    return cleaned


def ensure_logged_out_before_signup(
    page: Any,
    context: Any,
    human_delay_fn: Optional[Callable[[float, float], None]] = None,
) -> bool:
    """Membuang kuki sesi akaun lama secara lokal tanpa menghantar permintaan Log Out ke pelayan Backblaze."""
    try:
        raw_state = context.storage_state()
        waf_only = sanitize_waf_only_cookies(raw_state)
        context.clear_cookies()
        if isinstance(waf_only, dict) and waf_only.get("cookies"):
            context.add_cookies(waf_only["cookies"])
        print(f"[✓] [SESI BERSIH V6] Kuki sesi lama ditapis secara lokal; {len((waf_only or {}).get('cookies') or [])} kuki WAF dikekalkan.")
    except Exception as exc:
        print(f"[*] Info penapisan kuki sesi lokal: {exc}")
    return False


def _legacy_ensure_logged_out_before_signup(
    page: Any,
    context: Any,
    human_delay_fn: Optional[Callable[[float, float], None]] = None,
) -> bool:
    """
    Untuk larian ulangan (repeat):
    Menyemak sesi Backblaze daripada kuki yang dimuatkan; jika masih log masuk,
    buka menu profil atas-kanan, klik 'Log Out', dan sahkan sesi benar-benar tamat
    sebelum memulakan pendaftaran akaun baharu.
    """
    def _pause(a: float = 3.0, b: float = 6.0) -> None:
        if human_delay_fn is not None:
            human_delay_fn(max(3.0, a), max(6.0, b))
        else:
            time.sleep(random.uniform(max(3.0, a), max(6.0, b)))

    print("[*] [SESI ULANGAN] Menyemak status log masuk Backblaze sebelum pendaftaran baharu...")
    try:
        page.goto("https://secure.backblaze.com/b2_buckets.htm", wait_until="networkidle", timeout=40000)
        _pause(1.8, 3.0)
    except Exception as exc:
        print(f"[!] Info navigasi semakan sesi: {exc}")

    if not is_b2_logged_in(page, context):
        print("[✓] Tiada sesi aktif dikesan (sudah log keluar). Sedia untuk pendaftaran baharu.")
        return True

    print("[*] Sesi log masuk lama dikesan aktif! Mencuba klik 'Log Out'...")
    clicked_logout = _click_visible_logout_item(page, _pause)

    if not clicked_logout:
        if _open_top_right_profile_menu(page, _pause):
            clicked_logout = _click_visible_logout_item(page, _pause)

    # Sahkan sama ada b2_buckets.htm benar-benar menendang pelayar ke user_signin.htm
    try:
        page.goto("https://secure.backblaze.com/b2_buckets.htm", wait_until="domcontentloaded", timeout=30000)
        _pause(1.5, 2.5)
    except Exception:
        pass

    if is_b2_logged_in(page, context):
        print("[!] Sesi masih dikesan aktif selepas cubaan UI — mengosongkan kuki pelayar semasa secara bersih...")
        try:
            context.clear_cookies()
            page.evaluate("""() => {
                try { window.localStorage.clear(); } catch (e) {}
                try { window.sessionStorage.clear(); } catch (e) {}
            }""")
            page.goto("https://secure.backblaze.com/b2_buckets.htm", wait_until="domcontentloaded", timeout=25000)
            _pause(1.2, 2.0)
        except Exception as exc:
            print(f"[!] Info pembersihan kuki: {exc}")

    logged_out_ok = not is_b2_logged_in(page, context)
    if logged_out_ok:
        print("[✓] Log keluar Backblaze DISAHKAN! Pelayar bersih untuk pendaftaran akaun baharu.")
    else:
        print("[!] Amaran: Sesi masih kelihatan aktif pada halaman.")
    return logged_out_ok


# -------------------------------------------------------------
# CLI Ujian & Dry Run
# -------------------------------------------------------------


# -------------------------------------------------------------
# Pewarisan Kuki WAF/Sesi Sementara (Pelayar 1 -> Pelayar 2)
# -------------------------------------------------------------
HANDOFF_STATE_PATH = TEMP_DIR / "b2_v6_browser1_handoff_state.json"


def save_browser1_handoff_state(context: Any, page: Any, target_email: str) -> Dict[str, Any]:
    """Menyimpan kuki WAF & sesi segar Pelayar 1 sejurus tiba di sign-up-thank-you untuk diwarisi Pelayar 2."""
    try:
        TEMP_DIR.mkdir(parents=True, exist_ok=True)
        raw_state = context.storage_state()
        cookies = raw_state.get("cookies") or []
        payload = {
            "target_email": str(target_email or "").strip().lower(),
            "captured_ts": time.time(),
            "captured_url": str(page.url or ""),
            "cookies": cookies,
            "origins": raw_state.get("origins") or [],
        }
        HANDOFF_STATE_PATH.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
        print(f"[✓] [HANDOFF V6] Menyimpan {len(cookies)} kuki WAF/sesi segar Pelayar 1 untuk diwarisi Pelayar 2.")
        return {"ok": True, "cookie_count": len(cookies), "path": str(HANDOFF_STATE_PATH)}
    except Exception as exc:
        print(f"[!] [HANDOFF V6] Info simpanan kuki Pelayar 1: {exc}")
        return {"ok": False, "error": str(exc)}


def load_browser1_handoff_state(target_email: str, max_age_sec: int = 1200) -> Optional[Dict[str, Any]]:
    """Memuatkan kuki WAF/sesi segar daripada Pelayar 1 jika wujud & masih baharu (< 20 minit)."""
    if not HANDOFF_STATE_PATH.exists():
        return None
    try:
        data = json.loads(HANDOFF_STATE_PATH.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return None
        age = time.time() - float(data.get("captured_ts") or 0.0)
        if age > max_age_sec:
            return None
        saved_email = str(data.get("target_email") or "").strip().lower()
        if saved_email and target_email and saved_email != str(target_email).strip().lower():
            return None
        cookies = data.get("cookies") or []
        if cookies:
            print(f"[✓] [HANDOFF V6] Mewarisi {len(cookies)} kuki WAF/sesi segar daripada Pelayar 1 (umur {int(age)}s).")
            return data
    except Exception as exc:
        print(f"[!] [HANDOFF V6] Info bacaan kuki Pelayar 1: {exc}")
    return None


def merge_storage_states(base_state: Optional[Dict[str, Any]], handoff_state: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """Menggabungkan kuki asas Redis dengan kuki segar Pelayar 1 tanpa pertindihan."""
    if not base_state and not handoff_state:
        return None
    merged: Dict[str, Any] = dict(base_state or {})
    cookie_map: Dict[tuple, Dict[str, Any]] = {}
    for src in (base_state, handoff_state):
        if not isinstance(src, dict):
            continue
        for c in (src.get("cookies") or []):
            if isinstance(c, dict) and c.get("name") and c.get("domain"):
                key = (str(c["domain"]), str(c["name"]), str(c.get("path") or "/"))
                cookie_map[key] = c
    merged["cookies"] = list(cookie_map.values())
    if isinstance(handoff_state, dict) and handoff_state.get("origins"):
        merged["origins"] = handoff_state["origins"]
    return merged


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="B2 V6: Pengurus Sesi Redis Kekal & Auto Log Out")
    parser.add_argument("--dry-run", action="store_true", help="Semak .env.local, sambungan Redis & status kuki tersimpan.")
    parser.add_argument("--import-cookies", action="store_true", help="Import temp/manual_cookies.json terus ke Upstash Redis kekal.")
    parser.add_argument("--cookies-file", type=str, default=str(MANUAL_COOKIES_PATH), help="Laluan fail kuki manual JSON.")
    args = parser.parse_args()

    if args.import_cookies:
        imp = import_manual_cookies_to_redis(Path(args.cookies_file))
        imp.pop("state_dict", None)
        print(json.dumps(imp, indent=2, ensure_ascii=False))
        if not imp.get("ok"):
            sys.exit(1)
        sys.exit(0)

    store = UpstashPermanentStore()
    ping_res = store.ping() if store.is_configured() else {"ok": False, "error": "Tidak dikonfigurasi"}
    existing_state = load_b2_session_from_redis()

    summary = {
        "ok": bool(ping_res.get("ok")),
        "module": "X08_redis_session_v6",
        "mode": "DRY_RUN" if args.dry_run else "CHECK",
        "env_local_path": str(ENV_LOCAL_PATH),
        "env_local_exists": ENV_LOCAL_PATH.exists(),
        "redis_key": REDIS_B2_SESSION_KEY,
        "redis_ping": ping_res,
        "forced_locale": FORCED_BROWSER_LOCALE,
        "saved_session_exists": bool(existing_state),
        "saved_cookies_count": len(existing_state.get("cookies") or []) if isinstance(existing_state, dict) else 0,
        "last_account_email": existing_state.get("last_account_email", "") if isinstance(existing_state, dict) else "",
        "local_backup_path": str(LOCAL_B2_STATE_PATH),
    }
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    if not ping_res.get("ok"):
        sys.exit(1)

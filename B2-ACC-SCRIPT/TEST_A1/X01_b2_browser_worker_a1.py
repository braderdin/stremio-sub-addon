import urllib.parse
from contextlib import nullcontext
import os
import sys
import time
import json
import random
import argparse
import importlib
from pathlib import Path

# -------------------------------------------------------------
# Penyelarasan Laluan Direktori (sys.path)
# -------------------------------------------------------------
CURRENT_DIR = Path(__file__).resolve().parent           # .../B2-ACC-SCRIPT/TEST_A1
PARENT_DIR = CURRENT_DIR.parent                         # .../B2-ACC-SCRIPT
ROOT_DIR = PARENT_DIR.parent                            # .../stremio-sub-addon
TEST_DIR = PARENT_DIR / "TEST"

for p in [str(CURRENT_DIR), str(PARENT_DIR), str(ROOT_DIR), str(TEST_DIR)]:
    if p not in sys.path:
        sys.path.insert(0, p)

# Pustaka Pelayar
from camoufox.sync_api import Camoufox  # pyright: ignore[reportMissingImports]

# Pengurus Sesi Redis & Bahasa en-US (V6)
b2_session = importlib.import_module("X08_redis_session_a1")
b2_advisor = importlib.import_module("X09_vlm_llm_advisor_a1")
FORCED_BROWSER_LOCALE = b2_session.FORCED_BROWSER_LOCALE

# Import modul tetapan & emel
b2_config = importlib.import_module("00_b2_config")
B2_PASSWORD = b2_config.B2_PASSWORD
TEMP_DIR = b2_config.TEMP_DIR

# Sokongan import fleksibel untuk pengendali emel
try:
    email_handler = importlib.import_module("01_b2_email_handler_v2test")
except ModuleNotFoundError:
    email_handler = importlib.import_module("01_b2_email_handler")

# Import langkah-langkah kerja (Step 1 versi V6, Step 2-5 versi sedia ada)
step01 = importlib.import_module("X03_b2_step01_signup_a1")
step02 = importlib.import_module("X04_b2_step02_setup_a1")
step03 = importlib.import_module("X05_b2_step03_login_2fa_a1")
step04 = importlib.import_module("X06_b2_step04_bucket_cors_a1")
step05 = importlib.import_module("X07_b2_step05_app_keys_a1")


# -------------------------------------------------------------
# Fungsi Bantuan Asal + Ritme Manusiawi (Delay 3-6s & Silap Taip)
# -------------------------------------------------------------
_QWERTY_NEIGHBORS_W = {
    "a": "sqw", "b": "vgn", "c": "xdf", "d": "ser", "e": "wrd",
    "f": "drt", "g": "fty", "h": "gyu", "i": "uok", "j": "hui",
    "k": "jlo", "l": "kop", "m": "njk", "n": "bmj", "o": "ipl",
    "p": "ol", "q": "wa", "r": "etf", "s": "awd", "t": "ryg",
    "u": "yij", "v": "cfg", "w": "qes", "x": "zsd", "y": "tuh",
    "z": "asx", "0": "9o", "1": "2q", "2": "13", "3": "24",
    "4": "35", "5": "46", "6": "57", "7": "68", "8": "79", "9": "80",
}


def human_delay(min_s: float = 3.0, max_s: float = 6.0):
    time.sleep(random.uniform(min_s, max_s))


def human_type(locator, text: str):
    try:
        box = locator.bounding_box()
        if box and box.get("width", 0) > 0:
            tx = box["x"] + box["width"] * random.uniform(0.3, 0.7)
            ty = box["y"] + box["height"] * random.uniform(0.3, 0.7)
            locator.page.mouse.move(tx + random.uniform(-45, 45), ty + random.uniform(-30, 30), steps=random.randint(12, 20))
            time.sleep(random.uniform(0.25, 0.55))
            locator.page.mouse.move(tx, ty, steps=random.randint(10, 16))
    except Exception:
        pass

    human_delay(3.0, 6.0)
    locator.click()
    human_delay(3.0, 6.0)

    eligible = [i for i, ch in enumerate(text) if ch.lower() in _QWERTY_NEIGHBORS_W and 1 <= i < len(text) - 1]
    typo_indices = set(random.sample(eligible, 1)) if eligible else set()

    for idx, ch in enumerate(text):
        if idx in typo_indices:
            wrong_ch = random.choice(_QWERTY_NEIGHBORS_W[ch.lower()])
            if ch.isupper():
                wrong_ch = wrong_ch.upper()
            locator.type(wrong_ch, delay=random.randint(120, 220))
            time.sleep(random.uniform(0.45, 0.9))
            locator.press("Backspace")
            time.sleep(random.uniform(0.25, 0.5))
        locator.type(ch, delay=random.randint(120, 240))

    human_delay(3.0, 6.0)


def resolve_cloudflare_turnstile(page, max_retries: int = 20):
    for _ in range(max_retries):
        page.wait_for_timeout(2000)
        try:
            for frame in page.frames:
                if "challenges.cloudflare.com" in frame.url or "turnstile" in frame.url:
                    chk = frame.query_selector("input[type=checkbox], .ctp-checkbox-label, #challenge-stage")
                    if chk:
                        chk.click()
                        page.wait_for_timeout(2500)

            content = page.content().lower()
            if "just a moment" not in content and "attention required" not in content:
                break
        except Exception:
            continue


def dump_page_diagnostics(page, acc_idx: int):
    TEMP_DIR.mkdir(parents=True, exist_ok=True)
    try:
        html_file = TEMP_DIR / f"page_dump_acc_{acc_idx}.html"
        html_file.write_text(page.content(), encoding="utf-8")
        print(f"[🔍] Fail HTML diagnostik disimpan di: {html_file}")
    except Exception as e:
        print(f"[!] Gagal simpan HTML: {e}")

    try:
        dump_data = {"url": page.url, "title": page.title(), "frames": []}
        for idx, frame in enumerate(page.frames):
            try:
                elements = frame.evaluate("""() => {
                    return Array.from(document.querySelectorAll('input, button, form, iframe, a')).map(el => ({
                        tag: el.tagName.toLowerCase(),
                        type: el.getAttribute('type') || null,
                        name: el.getAttribute('name') || null,
                        id: el.getAttribute('id') || null,
                        placeholder: el.getAttribute('placeholder') || null,
                        text: (el.innerText || el.value || '').trim().slice(0, 100),
                        classes: el.className || null
                    }));
                }""")
                dump_data["frames"].append({"frame_index": idx, "frame_url": frame.url, "elements": elements})
            except Exception as fe:
                dump_data["frames"].append({"frame_index": idx, "error": str(fe)})

        json_file = TEMP_DIR / f"dom_structure_acc_{acc_idx}.json"
        with open(json_file, "w", encoding="utf-8") as jf:
            json.dump(dump_data, jf, indent=2, ensure_ascii=False)
        print(f"[🔍] Struktur DOM JSON disimpan di: {json_file}")
    except Exception as e:
        print(f"[!] Gagal simpan JSON diagnostik: {e}")


# -------------------------------------------------------------
from playwright.sync_api import sync_playwright
from X00_llm_client_a1 import llm_agent, llm_get_selector_sync

EDGE_LINUX_BINARY = Path("/usr/bin/microsoft-edge")
EDGE_LINUX_PROFILE = TEMP_DIR / "linux_edge_profile_v6"


COOKIE_GUARD_INIT_JS = '\n(() => {\n  if (window.__b2CookieGuardInstalled) return;\n  window.__b2CookieGuardInstalled = true;\n  const dismissCookieBanner = () => {\n    try {\n      const btn = document.querySelector(\n        \'#onetrust-accept-btn-handler, button.onetrust-close-btn-handler, #onetrust-banner-sdk button[aria-label="Close"]\'\n      );\n      if (btn && btn.offsetParent !== null) {\n        btn.click();\n      }\n    } catch (_) {}\n  };\n  if (document.readyState === \'loading\') {\n    document.addEventListener(\'DOMContentLoaded\', dismissCookieBanner, { once: true });\n  } else {\n    dismissCookieBanner();\n  }\n  const obs = new MutationObserver(() => dismissCookieBanner());\n  const startObs = () => {\n    if (document.body) {\n      obs.observe(document.body, { childList: true, subtree: true });\n      dismissCookieBanner();\n    } else {\n      setTimeout(startObs, 100);\n    }\n  };\n  startObs();\n})();\n'


def _attach_auto_cookie_guard(context) -> None:
    """Memasang pemerhati automatik penutup banner kuki pada setiap tab & pertukaran halaman."""
    try:
        context.add_init_script(COOKIE_GUARD_INIT_JS)
    except Exception:
        pass

    def _bind_page_events(pg):
        def _quick_dismiss(*_args):
            try:
                pg.evaluate("""() => {
                    const btn = document.querySelector(
                        '#onetrust-accept-btn-handler, button.onetrust-close-btn-handler, #onetrust-banner-sdk button[aria-label="Close"]'
                    );
                    if (btn && btn.offsetParent !== null) btn.click();
                }""")
            except Exception:
                pass
        try:
            pg.on("load", _quick_dismiss)
            pg.on("framenavigated", _quick_dismiss)
        except Exception:
            pass

    for existing_pg in getattr(context, "pages", []):
        _bind_page_events(existing_pg)
    try:
        context.on("page", _bind_page_events)
    except Exception:
        pass


def _launch_real_windows_edge(port: int = 9222, storage_state=None):
    """Melancarkan Microsoft Edge asli dalam WSL2 (960x600, Ephemeral Context + Redis)."""
    if not EDGE_LINUX_BINARY.exists():
        raise FileNotFoundError(f"Binari Microsoft Edge tidak ditemui: {EDGE_LINUX_BINARY}")

    pw = sync_playwright().start()
    browser = pw.chromium.launch(
        executable_path=str(EDGE_LINUX_BINARY),
        headless=False,
        ignore_default_args=["--enable-automation"],
        args=[
            "--no-sandbox",
            "--disable-blink-features=AutomationControlled",
            "--window-size=960,600",
            "--window-position=40,40",
            "--lang=en-US",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-sync",
            "--hide-crash-restore-bubble",
            "--disable-save-password-bubble",
        ],
    )
    context_kwargs = {
        "viewport": {"width": 960, "height": 600},
        "locale": FORCED_BROWSER_LOCALE,
    }
    if isinstance(storage_state, dict) and storage_state:
        context_kwargs["storage_state"] = storage_state

    context = browser.new_context(**context_kwargs)
    _attach_auto_cookie_guard(context)
    page = context.new_page()
    print("[✓] [REAL EDGE V7] Pelayar Microsoft Edge asli (960x600, Ephemeral Context + Auto Cookie Guard) bersedia!")
    return pw, browser, context, page, None


def _inspect_edge_logged_in_email(context, page=None) -> str:
    """
    Pengesan Sesi 2-Lapis (Kuki + Semakan Terus Halaman b2_buckets.htm):
    Mengesan sama ada pelayar Edge masih log masuk ke mana-mana akaun Backblaze.
    Memulangkan emel akaun aktif, atau '__UNKNOWN_LOGGED_IN__' jika sesi aktif tanpa teks emel.
    """
    detected_email = ""
    has_auth_cookie = False
    try:
        cookies = context.cookies(["https://secure.backblaze.com", "https://www.backblaze.com"])
        cookie_map = {c.get("name"): c.get("value") for c in cookies}
        if (
            str(cookie_map.get("bzsignedin") or "").lower() == "true"
            or bool(cookie_map.get("bz_acct_auth"))
            or bool(cookie_map.get("bz_sso"))
            or bool(cookie_map.get("bz_session"))
        ):
            has_auth_cookie = True
        raw_sso = cookie_map.get("bz_sso") or ""
        if raw_sso:
            decoded = urllib.parse.unquote(raw_sso)
            sso_obj = json.loads(decoded)
            detected_email = str(sso_obj.get("email") or "").strip().lower()
            if detected_email:
                return detected_email
    except Exception:
        pass

    # Semakan aktif pada papan pemuka sebenar supaya sesi HttpOnly/localStorage turut dikesan
    if page is not None:
        try:
            page.goto("https://secure.backblaze.com/b2_buckets.htm", wait_until="domcontentloaded", timeout=20000)
            time.sleep(random.uniform(0.8, 1.4))
            cur_url = str(page.url or "").lower()
            if "user_signin.htm" not in cur_url and (
                "b2_buckets.htm" in cur_url or "app_keys.htm" in cur_url or "account_" in cur_url
            ):
                dom_info = page.evaluate(r"""() => {
                    const txt = (document.body && document.body.innerText) || '';
                    const m = txt.match(/[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}/);
                    const hasSignout = Boolean(
                        document.querySelector('a[href*="signout"], a[href*="logout"]')
                        || /sign out|log out/i.test(txt)
                    );
                    return { email: m ? m[0].toLowerCase() : '', hasSignout };
                }""")
                if isinstance(dom_info, dict):
                    if dom_info.get("email"):
                        return str(dom_info["email"]).strip().lower()
                    if dom_info.get("hasSignout"):
                        return "__UNKNOWN_LOGGED_IN__"
                return "__UNKNOWN_LOGGED_IN__"
        except Exception:
            pass

    return "__UNKNOWN_LOGGED_IN__" if has_auth_cookie else ""


def _smart_logout_previous_account(context, page, prev_email: str = "") -> None:
    """Melog keluar akaun lama dalam Edge secara menyeluruh (signout.htm + kuki + storage) sebelum emel pengesahan."""
    label = prev_email if prev_email and prev_email != "__UNKNOWN_LOGGED_IN__" else "akaun sebelumnya"
    print(f"[*] [AUTO LOGOUT V6] Mengesan sesi aktif ({label}). Melog keluar dahulu sebelum emel pengesahan...")

    for out_url in (
        "https://secure.backblaze.com/signout.htm",
        "https://www.backblaze.com/signout.htm",
    ):
        try:
            page.goto(out_url, wait_until="domcontentloaded", timeout=15000)
            time.sleep(random.uniform(0.7, 1.3))
        except Exception:
            pass

    # Klik pautan Sign Out secara terus jika masih wujud pada DOM
    try:
        signout_link = page.locator('a[href*="signout"]:visible, a:visible:has-text("Sign Out"), button:visible:has-text("Sign Out")').first
        if signout_link.is_visible(timeout=1000):
            signout_link.click(force=True)
            time.sleep(random.uniform(0.8, 1.4))
    except Exception:
        pass

    # Kosongkan localStorage & sessionStorage pada domain Backblaze
    for origin_url in ("https://secure.backblaze.com/user_signin.htm", "https://www.backblaze.com/"):
        try:
            page.goto(origin_url, wait_until="domcontentloaded", timeout=15000)
            page.evaluate("""() => {
                try { window.localStorage.clear(); } catch (_) {}
                try { window.sessionStorage.clear(); } catch (_) {}
            }""")
        except Exception:
            pass

    # Tapis keluar semua kuki identiti sesi lama sambil mengekalkan kuki WAF Cloudflare & OneTrust
    try:
        all_cookies = context.cookies()
        preserved = []
        keep_names = {"cf_clearance", "__cf_bm", "_cfuvid", "OptanonAlertBoxClosed", "OptanonConsent"}
        for c in all_cookies:
            cname = str(c.get("name") or "")
            cdomain = str(c.get("domain") or "").lower()
            if "backblaze.com" in cdomain and cname not in keep_names:
                continue
            preserved.append(c)
        context.clear_cookies()
        if preserved:
            context.add_cookies(preserved)
        print(f"[✓] [AUTO LOGOUT V6] Sesi '{label}' berjaya dilog keluar ({len(preserved)} kuki WAF dikekalkan).")
    except Exception as e:
        print(f"[!] Info pembersihan kuki sesi lama: {e}")


# Aliran Utama Pengendali Akaun (process_b2_account - V6)
# -------------------------------------------------------------

# ================= LLM ERROR RECOVERY HELPER =================
async def _capture_axtree_for_llm(page, max_nodes: int = 150) -> dict:
    """Capture AXTree for LLM analysis."""
    try:
        root = await page.query_selector("body")
        if not root:
            return {}
        ax_tree = await page.accessibility.snapshot(root=root, interesting_only=True)
        return _truncate_axtree(ax_tree, max_nodes)
    except Exception:
        return {}

def _truncate_axtree(node: dict, max_nodes: int, count: int = 0) -> dict:
    if count >= max_nodes:
        return {"role": "truncated", "name": f"... ({max_nodes} node limit)"}
    count += 1
    if not isinstance(node, dict):
        return node
    keep_keys = {"role", "name", "value", "description", "checked", "disabled", "editable", "required", "selected", "level", "children"}
    filtered = {k: v for k, v in node.items() if k in keep_keys}
    if "children" in filtered and isinstance(filtered["children"], list):
        new_children = []
        for child in filtered["children"]:
            if count >= max_nodes:
                break
            new_children.append(_truncate_axtree(child, max_nodes, count))
            count += 1
        filtered["children"] = new_children
    return filtered

def _llm_decide_next_step(page, goal: str, history: list) -> dict:
    """Call LLM to decide next action based on current page state."""
    import asyncio, json
    try:
        # Capture AXTree
        try:
            loop = asyncio.get_event_loop()
        except RuntimeError:
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
        ax_tree = loop.run_until_complete(_capture_axtree_for_llm(page))
        
        if not ax_tree:
            return {"action": "wait", "reason": "AXTree capture failed"}
        
        current_url = page.url or "unknown"
        ax_tree_json = json.dumps(ax_tree, ensure_ascii=False)
        history_str = json.dumps(history[-5:], ensure_ascii=False)  # last 5 actions
        
        # Call LLM agent mode
        result, _ = llm_agent("decide_next_step",
            goal=goal,
            current_url=current_url,
            ax_tree_json=ax_tree_json,
            history=history_str,
        )
        return result
    except Exception as e:
        return {"action": "wait", "reason": f"LLM error: {e}"}

def _execute_llm_action(page, action_dict: dict) -> bool:
    """Execute action suggested by LLM."""
    action = action_dict.get("action", "wait")
    selector = action_dict.get("selector")
    value = action_dict.get("value")
    reason = action_dict.get("reason", "")
    
    print(f"[🤖 LLM RECOVERY] Action: {action} | Selector: {selector} | Reason: {reason}")
    
    try:
        if action == "click" and selector:
            loc = page.locator(selector).first
            if loc.is_visible(timeout=3000):
                loc.click(force=True)
                return True
        elif action == "fill" and selector and value:
            loc = page.locator(selector).first
            if loc.is_visible(timeout=3000):
                loc.fill(value)
                return True
        elif action == "goto" and value:
            page.goto(value, wait_until="domcontentloaded", timeout=30000)
            return True
        elif action == "wait":
            import time
            time.sleep(2.0)
            return True
        elif action == "extract":
            # Just return success for extract
            return True
        elif action == "done":
            return True
    except Exception as e:
        print(f"[!] LLM action execution failed: {e}")
    return False

def _run_step_with_recovery(step_name: str, step_func, goal: str, page, *args, max_retries: int = 2, **kwargs):
    """Run a step with LLM-based error recovery."""
    history = []
    for attempt in range(max_retries + 1):
        try:
            print(f"[*] [{step_name}] Attempt {attempt + 1}/{max_retries + 1}")
            result = step_func(page, *args, **kwargs)
            print(f"[✓] [{step_name}] Success")
            return result
        except Exception as e:
            print(f"[!] [{step_name}] Attempt {attempt + 1} failed: {e}")
            history.append({"attempt": attempt + 1, "error": str(e), "action": "step_failed"})
            
            if attempt < max_retries:
                # Ask LLM for recovery
                print(f"[🤖] [{step_name}] Meminta LLM untuk tindakan pemulihan...")
                decision = _llm_decide_next_step(page, goal, history)
                action = decision.get("action", "wait")
                history.append({"recovery_action": action, "decision": decision})
                
                if action != "done":
                    _execute_llm_action(page, decision)
                    import time
                    time.sleep(decision.get("wait_seconds", 3.0))
                else:
                    print(f"[🤖] LLM menasihatkan hentikan (done).")
                    break
            else:
                print(f"[!] [{step_name}] Semua percubaan gagal.")
                raise
    raise Exception(f"{step_name} failed after {max_retries + 1} attempts")


def process_b2_account(acc_data: dict, active_page=None, active_context=None) -> dict:
    target_email = acc_data["email"]
    bucket_name = acc_data["bucket_name"]
    key_name = acc_data["key_name"]
    acc_idx = acc_data["index"]

    saved_edge_state = b2_session.load_b2_session_from_redis()
    pw, browser, context, page, edge_proc = _launch_real_windows_edge(port=9222, storage_state=saved_edge_state)
    with nullcontext(browser):
        try:
            # -------------------------------------------------------------
            # [REAL EDGE V7: EPHEMERAL CONTEXT + SUNTIKAN SESI REDIS EDGE]
            # -------------------------------------------------------------
            if isinstance(saved_edge_state, dict) and saved_edge_state.get("cookies"):
                try:
                    b2_session.inject_b2_session_scripts(context, saved_edge_state)
                    print(f"[✓] [REDIS EDGE] Memuatkan {len(saved_edge_state['cookies'])} kuki dari {b2_session.REDIS_B2_SESSION_KEY} ke Ephemeral Edge.")
                except Exception as inj_exc:
                    print(f"[!] [REDIS EDGE] Info suntikan skrip sesi Edge: {inj_exc}")
            print("[✓] [REAL EDGE V6] Menggunakan cap jari TLS/HTTP2 Microsoft Edge tulen (960x600).")

            # -------------------------------------------------------------
            # FALLBACK PINTAR SEBELUM MENUNGGU EMEL PENGESAHAN:
            # 1) Jika Edge sudah log masuk untuk target_email -> Terus ke Bucket!
            # 2) Jika Edge masih log masuk akaun lama / sesi lain -> Log out dahulu!
            # -------------------------------------------------------------
            skip_to_bucket = False
            logged_in_email = _inspect_edge_logged_in_email(context, page)

            if logged_in_email and logged_in_email == target_email.lower():
                print(f"[✓] [SESI EDGE AKTIF] Kuki Edge untuk '{target_email}' sudah melepasi 2FA! Terus ke Bucket...")
                page.goto("https://secure.backblaze.com/b2_buckets.htm", wait_until="domcontentloaded", timeout=25000)
                time.sleep(random.uniform(0.8, 1.5))
                if "b2_buckets.htm" in str(page.url or "").lower():
                    skip_to_bucket = True
            elif logged_in_email:
                _smart_logout_previous_account(context, page, logged_in_email)

            if not skip_to_bucket:
                # LANGKAH 1 (V6): Pantau pautan pengaktifan baharu di Gmail
                activation_link = _run_step_with_recovery(
                    "STEP01_SIGNUP", step01.run_step01,
                    "Complete Backblaze sign-up: navigate to sign-up page, handle gate CAPTCHA, fill email, solve signup CAPTCHA, click Get Started Free, reach thank-you page",
                    page, target_email, email_handler, human_delay, human_type, resolve_cloudflare_turnstile,
                    max_retries=2
                )

                # LANGKAH 2: Kata Laluan, Region US West & Persetujuan Terma
                print("\n---> [LANGKAH 2] Konfigurasi Kata Laluan & Wilayah...")
                active_tab = _run_step_with_recovery(
                    "STEP02_SETUP", step02.run_step02,
                    "Complete account setup: click activation link, set password, select US West region, accept terms, reach dashboard",
                    page, activation_link, B2_PASSWORD, human_delay, human_type, resolve_cloudflare_turnstile,
                    max_retries=2
                )
                if active_tab is not None:
                    page = active_tab

                # LANGKAH 3: Log Masuk & Kod 2FA (jika belum auto-login ke dashboard)
                print("\n---> [LANGKAH 3] Log Masuk & Kod Pengesahan 2FA...")
                _run_step_with_recovery(
                    "STEP03_LOGIN_2FA", step03.run_step03,
                    "Complete login: fill email, click Next, fill password, click Sign In, wait for 2FA code field, get OTP from email, enter code, click Enter Code, reach buckets dashboard",
                    page, target_email, B2_PASSWORD, email_handler, human_delay, human_type, resolve_cloudflare_turnstile,
                    max_retries=2
                )

            # LANGKAH 4: Cipta Private Bucket & Tetapkan CORS
            print("\n---> [LANGKAH 4] Cipta Bucket & Aturan CORS...")
            bucket_id, endpoint = _run_step_with_recovery(
                "STEP04_BUCKET_CORS", step04.run_step04,
                "Create private bucket and configure CORS: click Create Bucket, fill bucket name, click Create, configure CORS rules, save",
                page, bucket_name, human_delay, human_type,
                max_retries=2
            )

            # LANGKAH 5: Jana Kunci Aplikasi & Ambil Kredensial
            print("\n---> [LANGKAH 5] Menjana Kunci Aplikasi (Application Keys)...")
            key_id, app_key = _run_step_with_recovery(
                "STEP05_APP_KEYS", step05.run_step05,
                "Create application key: click New Application Key, fill key name, click Create, copy key ID and application key",
                page, key_name, human_delay, human_type,
                max_retries=2
            )

            # Log keluar secara bersih selepas kunci aplikasi disimpan supaya sesi berikutnya bermula segar
            _smart_logout_previous_account(context, page, target_email)

            # Navigasi ke Google.com selepas log keluar, tunggu siap muat + jeda 2-5s dinamik, dan kemas kini kuki Redis
            print("[*] [NAVIGASI BERSIH EDGE] Membuka https://www.google.com/ selepas log keluar Backblaze...")
            try:
                page.goto("https://www.google.com/", wait_until="load", timeout=30000)
            except Exception:
                try:
                    page.goto("https://www.google.com/", wait_until="domcontentloaded", timeout=20000)
                except Exception as nav_exc:
                    print(f"[!] [NAVIGASI BERSIH EDGE] Info buka Google: {nav_exc}")

            dyn_wait = random.uniform(2.0, 5.0)
            print(f"[*] [NAVIGASI BERSIH EDGE] Paparan selesai dimuatkan. Menunggu {dyn_wait:.2f}s sebelum kemas kini Redis...")
            time.sleep(dyn_wait)

            try:
                clean_state = b2_session.export_b2_browser_state(context, page)
                kept_cookies = [
                    c for c in (clean_state.get("cookies") or [])
                    if isinstance(c, dict) and "backblaze.com" not in str(c.get("domain") or "").lower()
                ]
                new_google = [
                    c for c in kept_cookies
                    if "google." in str(c.get("domain") or "").lower()
                ]
                orig_cookies = (saved_edge_state.get("cookies") or []) if isinstance(saved_edge_state, dict) else []
                orig_google = [
                    c for c in orig_cookies
                    if isinstance(c, dict) and "google." in str(c.get("domain") or "").lower()
                ]
                auth_keys = {"SID", "HSID", "SSID", "APISID", "SAPISID", "__Secure-1PSID", "__Secure-3PSID"}
                orig_auth = {str(c.get("name") or "") for c in orig_google} & auth_keys
                new_auth = {str(c.get("name") or "") for c in new_google} & auth_keys

                min_google_ok = max(2, len(orig_google) // 2) if orig_google else 2
                auth_intact = (not orig_auth) or bool(new_auth)

                if len(new_google) >= min_google_ok and auth_intact:
                    clean_state["cookies"] = kept_cookies
                    clean_state["origins"] = [
                        o for o in (clean_state.get("origins") or [])
                        if isinstance(o, dict) and "backblaze.com" not in str(o.get("origin") or "").lower()
                    ]
                    merged_edge_state = b2_session.merge_storage_states(saved_edge_state, clean_state) or clean_state
                    merged_edge_cookies = [
                        c for c in (merged_edge_state.get("cookies") or [])
                        if isinstance(c, dict) and "backblaze.com" not in str(c.get("domain") or "").lower()
                    ]
                    merged_edge_state["cookies"] = merged_edge_cookies
                    merged_edge_state["cookie_domains"] = sorted({str(c.get("domain") or "") for c in merged_edge_cookies if c.get("domain")})
                    merged_edge_state["cookie_names"] = sorted({str(c.get("name") or "") for c in merged_edge_cookies if c.get("name")})
                    b2_session.save_b2_session_to_redis(
                        merged_edge_state,
                        account_email=target_email,
                        stage_label="EDGE_MERGED_CLEAN",
                    )
                else:
                    print(
                        f"[!] [REDIS EDGE] Kuki baharu tidak melepasi semakan kesihatan "
                        f"(Google={len(new_google)}/{len(orig_google)}, auth_intact={auth_intact}) — "
                        f"simpanan Redis sedia ada dikekalkan."
                    )
            except Exception as save_exc:
                print(f"[!] [REDIS EDGE] Gagal kemas kini kuki bersih: {save_exc}")

            print(f"\n[🎉] TAHNIAH! Akaun [{acc_idx}] {target_email} selesai 100%!")

            return {
                "index": acc_idx,
                "email": target_email,
                "B2_KEY_ID": key_id,
                "B2_APP_KEY": app_key,
                "B2_BUCKET_NAME": bucket_name,
                "B2_BUCKET_ID": bucket_id,
                "B2_S3_API_ENDPOINT": endpoint,
                "B2_KEY_NAME": key_name
            }

        except Exception as err:
            err_img = TEMP_DIR / f"crash_acc_{acc_idx}.png"
            try:
                page.screenshot(path=str(err_img), full_page=True)
                print(f"[!] Ralat berlaku. Paparan skrin disimpan di: {err_img}")
            except Exception:
                pass
            dump_page_diagnostics(page, acc_idx)
            raise err

        finally:
            try:
                context.close()
            except Exception:
                pass
            try:
                if browser:
                    browser.close()
            except Exception:
                pass
            try:
                pw.stop()
            except Exception:
                pass


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="B2 V6 Browser Worker")
    parser.add_argument("--dry-run", action="store_true", help="Semak keserasian import & konfigurasi V6 tanpa membuka pelayar.")
    args = parser.parse_args()

    if args.dry_run:
        st = b2_session.load_b2_session_from_redis()
        print(json.dumps({
            "ok": True,
            "module": "X01_b2_browser_worker_a1",
            "mode": "DRY_RUN",
            "forced_locale": FORCED_BROWSER_LOCALE,
            "redis_key": b2_session.REDIS_B2_SESSION_KEY,
            "saved_session_exists": bool(st),
            "saved_cookies_count": len(st.get("cookies") or []) if isinstance(st, dict) else 0,
            "steps_imported": [
                step01.__name__,
                step02.__name__,
                step03.__name__,
                step04.__name__,
                step05.__name__,
            ],
        }, indent=2, ensure_ascii=False))

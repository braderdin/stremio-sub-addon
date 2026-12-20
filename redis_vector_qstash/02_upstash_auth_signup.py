#!/usr/bin/env python3
"""
Modul 02: Automasi Pendaftaran & Pengesahan OTP 6-Digit Upstash
Menggunakan enjin pelayar terbukti dari suite B2:
- Camoufox Stealth (geoip=True, locale="en-US", 1280x720) [Lalai]
- Atau Microsoft Edge sebenar (960x600, en-US)
Dilengkapi penyelesai Cloudflare Turnstile, penyelesai audio reCAPTCHA pintar,
pengesahan visual VLM 512px, serta pembetulan pemilih kotak 6-digit OTP.
"""

from __future__ import annotations

import argparse
import importlib
import json
import random
import re
import sys
import time
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Any, Dict, Tuple

from camoufox.sync_api import Camoufox
from playwright.sync_api import sync_playwright

CURRENT_DIR = Path(__file__).resolve().parent
ROOT_DIR = CURRENT_DIR.parent
B2_V6_DIR = ROOT_DIR / "B2-ACC-SCRIPT" / "TEST_V6"
B2_BASE_DIR = ROOT_DIR / "B2-ACC-SCRIPT"

for p in (str(CURRENT_DIR), str(B2_V6_DIR), str(B2_BASE_DIR), str(ROOT_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

cfg = importlib.import_module("00_upstash_config")
otp_reader = importlib.import_module("01_upstash_gmail_otp")

# Import enjin penyelesai Turnstile, Audio Captcha & VLM 512px daripada B2 TEST_V6
try:
    b2_cap = importlib.import_module("02_b2_step01_chromium_v6")
except Exception:
    b2_cap = None

try:
    b2_advisor = importlib.import_module("b2_vlm_llm_advisor_v6")
except Exception:
    b2_advisor = None

EDGE_LINUX_BINARY = Path("/usr/bin/microsoft-edge")
EDGE_UPSTASH_PROFILE = cfg.TEMP_DIR / "edge_upstash_profile"
MYT = timezone(timedelta(hours=8))

_QWERTY_NEIGHBORS = {
    "a": "sqw", "b": "vgn", "c": "xdf", "d": "ser", "e": "wrd",
    "f": "drt", "g": "fty", "h": "gyu", "i": "uok", "j": "hui",
    "k": "jlo", "l": "kop", "m": "njk", "n": "bmj", "o": "ipl",
    "p": "ol", "q": "wa", "r": "etf", "s": "awd", "t": "ryg",
    "u": "yij", "v": "cfg", "w": "qes", "x": "zsd", "y": "tuh",
    "z": "asx", "0": "9o", "1": "2q", "2": "13", "3": "24",
    "4": "35", "5": "46", "6": "57", "7": "68", "8": "79", "9": "80",
}


def human_pause(min_s: float = 0.6, max_s: float = 1.6) -> None:
    time.sleep(random.uniform(min_s, max_s))


def human_type_natural(locator, text: str, allow_typo: bool = True) -> None:
    """Menaip teks dengan ritme manusiawi serta pembetulan kesilapan kecil rawak."""
    try:
        locator.scroll_into_view_if_needed()
    except Exception:
        pass
    try:
        box = locator.bounding_box()
        if box and box.get("width", 0) > 0 and box.get("height", 0) > 0:
            tx = box["x"] + box["width"] * random.uniform(0.28, 0.72)
            ty = box["y"] + box["height"] * random.uniform(0.32, 0.68)
            locator.page.mouse.move(tx + random.uniform(-30, 30), ty + random.uniform(-18, 18), steps=random.randint(8, 14))
            time.sleep(random.uniform(0.12, 0.28))
            locator.page.mouse.move(tx, ty, steps=random.randint(6, 10))
    except Exception:
        pass

    human_pause(0.25, 0.6)
    locator.click()
    human_pause(0.2, 0.45)

    typo_indices = set()
    if allow_typo and len(text) >= 6:
        eligible = [i for i, ch in enumerate(text) if ch.lower() in _QWERTY_NEIGHBORS and 1 <= i < len(text) - 2]
        if eligible:
            typo_indices = set(random.sample(eligible, 1))

    for idx, ch in enumerate(text):
        if idx in typo_indices:
            wrong_ch = random.choice(_QWERTY_NEIGHBORS[ch.lower()])
            if ch.isupper():
                wrong_ch = wrong_ch.upper()
            locator.type(wrong_ch, delay=random.randint(95, 185))
            time.sleep(random.uniform(0.3, 0.65))
            locator.press("Backspace")
            time.sleep(random.uniform(0.18, 0.4))
        locator.type(ch, delay=random.randint(85, 190))

    human_pause(0.3, 0.75)


def human_click_element(page, locator) -> bool:
    """Menggerakkan kursor secara lembut ke sasaran dan menekan elemen terus."""
    try:
        locator.scroll_into_view_if_needed()
    except Exception:
        pass
    try:
        box = locator.bounding_box()
        if box and box.get("width", 0) > 0 and box.get("height", 0) > 0:
            tx = box["x"] + box["width"] * random.uniform(0.3, 0.7)
            ty = box["y"] + box["height"] * random.uniform(0.3, 0.7)
            page.mouse.move(tx + random.uniform(-28, 28), ty + random.uniform(-16, 16), steps=random.randint(7, 12))
            time.sleep(random.uniform(0.12, 0.25))
            page.mouse.move(tx, ty, steps=random.randint(5, 9))
            human_pause(0.25, 0.55)
    except Exception:
        pass
    try:
        locator.click(timeout=6000)
        return True
    except Exception:
        try:
            locator.click(force=True)
            return True
        except Exception:
            return False


def save_step_failure_bundle(page, stage_tag: str) -> None:
    """Menyimpan 1 .html, 1 .json lengkap, dan 1 .jpg mampat (menimpa fail sama tanpa duplikasi)."""
    try:
        cfg.TEMP_DIR.mkdir(parents=True, exist_ok=True)
        html_path = cfg.TEMP_DIR / "gemini_ref_dom.html"
        json_path = cfg.TEMP_DIR / "gemini_ref_state.json"
        jpg_path = cfg.TEMP_DIR / "gemini_ref_screen.jpg"

        html_path.write_text(page.content(), encoding="utf-8")
        page.screenshot(path=str(jpg_path), type="jpeg", quality=60, full_page=False)

        info = page.evaluate("""() => {
            const links = Array.from(document.querySelectorAll('a[href]'))
                .map(a => ({text: (a.innerText || '').trim().slice(0, 80), href: a.getAttribute('href') || ''}))
                .filter(x => x.href.includes('/redis') || x.href.includes('/vector') || x.href.includes('/qstash'));
            const monacoVals = (window.monaco && window.monaco.editor && window.monaco.editor.getModels)
                ? window.monaco.editor.getModels().map(m => m.getValue())
                : [];
            return {
                url: window.location.href,
                title: document.title,
                service_links: links.slice(0, 30),
                monaco_models: monacoVals,
                body_text: ((document.body && document.body.innerText) || '').slice(0, 6000)
            };
        }""")
        info["stage_tag"] = stage_tag
        json_path.write_text(json.dumps(info, indent=2, ensure_ascii=False), encoding="utf-8")
        print(f"[📦] [RUJUKAN GEMINI] Dikemas kini (3 fail tunggal): gemini_ref_dom.html, gemini_ref_state.json, gemini_ref_screen.jpg")
    except Exception as exc:
        print(f"[*] Amaran simpan rujukan Gemini ({stage_tag}): {exc}")

def resolve_upstash_challenges_and_verify(page, stage_tag: str = "UPSTASH_AUTH") -> None:
    """
    Menangani Cloudflare Turnstile, reCAPTCHA Audio Pintar, dan pengesahan visual VLM 512px
    (menggunakan enjin terbukti daripada B2 TEST_V6).
    """
    # 1. Semak & klik Cloudflare Turnstile jika muncul pada bingkai
    has_turnstile = False
    try:
        for fr in page.frames:
            f_url = (fr.url or "").lower()
            if "challenges.cloudflare.com" in f_url or "turnstile" in f_url:
                has_turnstile = True
                break
        body_l = (page.evaluate("""() => (document.body && document.body.innerText) || ''""") or "").lower()
        if "just a moment" in body_l or "verify you are human" in body_l or "checking your browser" in body_l:
            has_turnstile = True
    except Exception:
        pass

    if has_turnstile:
        print(f"[*] [TURNSTILE] Cabaran Cloudflare Turnstile dikesan pada '{stage_tag}'...")
        if b2_cap and hasattr(b2_cap, "resolve_cloudflare_turnstile"):
            b2_cap.resolve_cloudflare_turnstile(page, max_retries=8)
        else:
            for _ in range(8):
                for fr in page.frames:
                    if "challenges.cloudflare.com" in (fr.url or "").lower() or "turnstile" in (fr.url or "").lower():
                        chk = fr.query_selector("input[type=checkbox], .ctp-checkbox-label, #challenge-stage")
                        if chk:
                            chk.click()
                            page.wait_for_timeout(2000)
                page.wait_for_timeout(1500)

    # 2. Semak jika reCAPTCHA (checkbox / audio / gambar) muncul
    has_recaptcha = False
    try:
        for fr in page.frames:
            f_url = (fr.url or "").lower()
            if "recaptcha/api2/anchor" in f_url or "recaptcha/api2/bframe" in f_url or "recaptcha/enterprise" in f_url:
                has_recaptcha = True
                break
    except Exception:
        pass

    if has_recaptcha and b2_cap and hasattr(b2_cap, "solve_captcha_target"):
        print(f"[*] [AUDIO CAPTCHA] Cabaran reCAPTCHA dikesan pada '{stage_tag}' — memulakan penyelesai pintar...")
        solved = b2_cap.solve_captcha_target(page, target_mode="signup", max_attempts=4)
        if solved:
            print(f"[✓] [AUDIO CAPTCHA] Cabaran reCAPTCHA disahkan selesai pada '{stage_tag}'!")

    # 3. Pengesahan visual VLM 512px jika masih ada sisa halangan Captcha
    if (has_turnstile or has_recaptcha) and b2_advisor and hasattr(b2_advisor, "get_b2_observer"):
        try:
            obs = b2_advisor.get_b2_observer()
            if obs.enabled:
                vlm_res = obs.inspect_captcha_screen(page, context_note=f"upstash_stage={stage_tag}")
                if vlm_res.get("ok"):
                    v_data = vlm_res.get("data") or {}
                    p_state = str(v_data.get("page_state") or "").upper()
                    cap_vis = v_data.get("captcha_visible")
                    print(f"[✓] [VLM VERIFY] Status skrin '{stage_tag}': state={p_state}, captcha_visible={cap_vis}")
                    if cap_vis is True and b2_cap and hasattr(b2_cap, "solve_captcha_target"):
                        b2_cap.solve_captcha_target(page, target_mode="signup", max_attempts=2)
        except Exception as v_exc:
            print(f"[*] Info pengesahan VLM Upstash: {v_exc}")


class _BrowserBundle:
    """Pemegang kitar hayat bersih untuk sama ada Camoufox Stealth atau Real Edge."""

    def __init__(self, engine: str):
        self.engine = engine
        self._cm = None
        self._pw = None
        self.browser = None
        self.context = None
        self.page = None

    def start(self) -> Tuple[Any, Any]:
        if self.engine == "edge":
            if not EDGE_LINUX_BINARY.exists():
                raise FileNotFoundError(f"Binari Microsoft Edge tidak ditemui: {EDGE_LINUX_BINARY}")
            EDGE_UPSTASH_PROFILE.mkdir(parents=True, exist_ok=True)
            self._pw = sync_playwright().start()
            self.context = self._pw.chromium.launch_persistent_context(
                user_data_dir=str(EDGE_UPSTASH_PROFILE),
                executable_path=str(EDGE_LINUX_BINARY),
                headless=False,
                viewport={"width": 960, "height": 600},
                locale="en-US",
                ignore_default_args=["--enable-automation"],
                args=[
                    "--no-sandbox",
                    "--disable-blink-features=AutomationControlled",
                    "--window-size=960,600",
                    "--window-position=50,50",
                    "--lang=en-US",
                    "--no-first-run",
                    "--no-default-browser-check",
                    "--disable-sync",
                    "--disable-save-password-bubble",
                ],
            )
            self.page = self.context.pages[0] if self.context.pages else self.context.new_page()
            print("[✓] [REAL EDGE B2-ENGINE] Pelayar Microsoft Edge asli (960x600, en-US) bersedia.")
            return self.context, self.page

        # Lalai: Camoufox Stealth GeoIP US + locale="en-US" (sama seperti Pelayar 1 B2)
        self._cm = Camoufox(headless=False, geoip=True, locale="en-US", i_know_what_im_doing=True)
        self.browser = self._cm.__enter__()
        self.context = self.browser.new_context(
            viewport={"width": 1280, "height": 720},
            locale="en-US",
        )
        self.page = self.context.new_page()
        print("[✓] [CAMOUFOX STEALTH B2-ENGINE] Pelayar Camoufox (GeoIP US, locale=en-US, 1280x720) bersedia.")
        return self.context, self.page

    def close(self) -> None:
        if self.engine == "edge":
            try:
                if self.context:
                    self.context.close()
            except Exception:
                pass
            try:
                if self._pw:
                    self._pw.stop()
            except Exception:
                pass
        else:
            try:
                if self.context:
                    self.context.close()
            except Exception:
                pass
            try:
                if self._cm:
                    self._cm.__exit__(None, None, None)
            except Exception:
                pass


def launch_upstash_browser(engine: str = "") -> Tuple[_BrowserBundle, Any, Any]:
    """Melancarkan pelayar pilihan ('camoufox' GeoIP US atau 'edge' sebenar)."""
    chosen = (engine or cfg.DEFAULT_BROWSER_ENGINE or "camoufox").strip().lower()
    if chosen not in ("camoufox", "edge"):
        chosen = "camoufox"
    bundle = _BrowserBundle(chosen)
    ctx, pg = bundle.start()
    return bundle, ctx, pg


def ensure_clean_logged_out_session(context, page) -> None:
    """
    Memastikan tiada sesi akaun Upstash sebelumnya yang masih aktif:
    1. Menyemak papan pemuka / menu profil untuk klik Log Out jika kelihatan.
    2. Mengosongkan kuki & storan upstash.com supaya pendaftaran baharu bersih.
    """
    print("[*] [SESI BERSIH] Menyemak & membersihkan sesi Upstash sebelumnya...")
    try:
        page.goto("https://console.upstash.com/home", wait_until="domcontentloaded", timeout=20000)
        human_pause(0.8, 1.5)
        resolve_upstash_challenges_and_verify(page, stage_tag="CLEAN_SESSION_HOME")
    except Exception:
        pass

    cur_url = str(page.url or "").lower()
    if "/auth/" not in cur_url:
        try:
            avatar_btn = page.locator(
                'button[data-track="Account menu"]:visible, button[role="profile"]:visible, header button:last-of-type'
            ).first
            if avatar_btn.is_visible(timeout=2000):
                avatar_btn.click(force=True)
                human_pause(0.5, 1.0)
                logout_item = page.locator(
                    '[role="menuitem"]:has-text("Log out"), [role="menuitem"]:has-text("Logout"), '
                    '[role="menuitem"]:has-text("Sign out"), button:has-text("Log out")'
                ).first
                if logout_item.is_visible(timeout=2000):
                    logout_item.click(force=True)
                    human_pause(1.0, 1.8)
                    print("[✓] [SESI BERSIH] Butang Log Out papan pemuka diklik.")
        except Exception:
            pass

    try:
        page.goto("https://console.upstash.com/auth/sign-in", wait_until="domcontentloaded", timeout=20000)
        resolve_upstash_challenges_and_verify(page, stage_tag="CLEAN_SESSION_SIGNIN")
        page.evaluate(
            """() => {
                try { window.localStorage.clear(); } catch (_) {}
                try { window.sessionStorage.clear(); } catch (_) {}
            }"""
        )
    except Exception:
        pass

    try:
        all_cookies = context.cookies()
        preserved = [c for c in all_cookies if "upstash.com" not in str(c.get("domain") or "").lower()]
        context.clear_cookies()
        if preserved:
            context.add_cookies(preserved)
    except Exception:
        pass

    try:
        page.goto("https://console.upstash.com/auth/sign-in", wait_until="domcontentloaded", timeout=20000)
        human_pause(0.8, 1.4)
        resolve_upstash_challenges_and_verify(page, stage_tag="SIGNIN_GATE")
    except Exception:
        pass
    print("[✓] [SESI BERSIH] Sedia di gerbang /auth/sign-in tanpa sesi lama.")


def _fill_6digit_verification_code(page, otp_code: str) -> None:
    """Mengisi kod pengesahan 6-digit ke dalam kotak split OTP Upstash dan menekan Submit."""
    digits = [ch for ch in str(otp_code).strip() if ch.isdigit()]
    if len(digits) != 6:
        raise ValueError(f"Kod OTP mesti 6 digit, diterima: '{otp_code}'")

    otp_inputs = page.locator(
        'input[maxlength="1"]:visible, input[inputmode="numeric"]:visible, form input[type="text"]:visible'
    )
    count = otp_inputs.count()

    if count >= 6:
        first_box = otp_inputs.nth(0)
        first_box.click()
        human_pause(0.2, 0.45)
        for idx, d in enumerate(digits):
            box = otp_inputs.nth(idx)
            box.fill("")
            box.type(d, delay=random.randint(90, 170))
            time.sleep(random.uniform(0.08, 0.2))
    else:
        single_box = page.locator("input:visible").first
        single_box.wait_for(state="visible", timeout=8000)
        human_type_natural(single_box, "".join(digits), allow_typo=False)

    human_pause(0.5, 1.0)
    resolve_upstash_challenges_and_verify(page, stage_tag="BEFORE_OTP_SUBMIT")

    submit_btn = page.locator('button[type="submit"]:visible, button:visible:has-text("Submit")').first
    submit_btn.wait_for(state="visible", timeout=8000)
    print("[*] Menghantar kod pengesahan 6-digit (Submit)...")
    human_click_element(page, submit_btn)


def refresh_and_dismiss_popups(page) -> None:
    """Refresh halaman setiap kali bertukar paparan (hilangkan Save Password form) & tutup sepanduk kuki (X)."""
    try:
        page.reload(wait_until="domcontentloaded", timeout=30000)
        try:
            page.wait_for_load_state("networkidle", timeout=12000)
        except Exception:
            pass
        human_pause(1.8, 2.8)
    except Exception:
        pass

    # Tekan butang X jika sepanduk kuki / notifikasi muncul
    cookie_close_selectors = [
        'button[aria-label*="close" i]:visible',
        'button[aria-label*="dismiss" i]:visible',
        '[class*="cookie" i] button:visible',
        '[id*="cookie" i] button:visible',
        'button:visible:has-text("Accept")',
        'button:visible:has-text("Got it")',
    ]
    for sel in cookie_close_selectors:
        try:
            btn = page.locator(sel).first
            if btn.is_visible(timeout=250):
                btn.click(force=True)
                human_pause(0.3, 0.6)
        except Exception:
            pass


def _is_on_upstash_dashboard(page) -> bool:
    """Menyemak sama ada pelayar sudah berada di papan pemuka Upstash (URL atau elemen DOM)."""
    cur_u = str(page.url or "").lower()
    if "console.upstash.com/home" in cur_u or ("console.upstash.com/" in cur_u and "/auth/" not in cur_u):
        return True
    try:
        return page.locator('[data-testid="nav-home"], a[href="/redis"], button[data-track="Account menu"]').first.is_visible(timeout=150)
    except Exception:
        return False


def _attempt_login_first(page, target_email: str, password: str) -> str:
    """
    Cuba log masuk dahulu di /auth/sign-in sebelum memulakan pendaftaran baharu:
    - 'LOGGED_IN'      -> Akaun sudah wujud & berjaya terus ke papan pemuka!
    - 'OTP_REQUIRED'   -> Akaun wujud tetapi meminta kod pengesahan 6-digit.
    - 'NO_ACCOUNT'     -> Akaun belum berdaftar (teruskan ke Sign Up).
    """
    print(f"[*] [SEMAK LOGIN DAHULU] Mencuba log masuk sedia ada bagi: {target_email}...")
    if "/auth/sign-in" not in str(page.url or "").lower():
        page.goto("https://console.upstash.com/auth/sign-in", wait_until="domcontentloaded", timeout=25000)
        human_pause(0.8, 1.4)

    resolve_upstash_challenges_and_verify(page, stage_tag="PRE_LOGIN_CHECK")

    email_in = page.locator('input[type="email"]:visible, input[name="email"]:visible').first
    pass_in = page.locator('input[type="password"]:visible, input[name="password"]:visible').first
    email_in.wait_for(state="visible", timeout=10000)

    email_in.fill("")
    human_type_natural(email_in, target_email, allow_typo=False)
    pass_in.fill("")
    human_type_natural(pass_in, password, allow_typo=False)

    resolve_upstash_challenges_and_verify(page, stage_tag="BEFORE_PRE_LOGIN_CLICK")

    login_click_ts = time.time()
    login_btn = page.locator('button[type="submit"]:visible, button:visible:has-text("Log In")').first
    login_btn.wait_for(state="visible", timeout=8000)
    print(f"[*] Menekan butang 'Log In' pada {otp_reader.fmt_myt(login_click_ts)}...")
    human_click_element(page, login_btn)

    not_found_loc = page.get_by_text(
        re.compile(r"couldn'?t find|not found|no account|does not exist|invalid email|user not found|incorrect", re.IGNORECASE)
    ).first
    otp_text_loc = page.get_by_text(re.compile(r"6 digit verification code|verification code", re.IGNORECASE)).first
    otp_box_loc = page.locator('input[maxlength="1"]:visible').first
    otp_prompt_loc = otp_text_loc.or_(otp_box_loc).first

    deadline = time.time() + 18.0
    while time.time() < deadline:
        if _is_on_upstash_dashboard(page):
            print(f"[✓] [LOGIN BERJAYA] Akaun '{target_email}' sudah wujud & terus masuk ke papan pemuka!")
            return "LOGGED_IN"
        try:
            if not_found_loc.is_visible(timeout=150):
                print(f"[ℹ] Akaun '{target_email}' belum wujud di Upstash — beralih ke pendaftaran baharu...")
                return "NO_ACCOUNT"
        except Exception:
            pass
        try:
            if otp_prompt_loc.is_visible(timeout=150):
                print("[*] Akaun meminta kod 6-digit semasa Log In. Mengambil kod baharu...")
                otp_code = otp_reader.wait_for_upstash_otp(
                    target_email=target_email,
                    min_timestamp_utc=login_click_ts,
                    timeout_seconds=300,
                    poll_interval=10,
                )
                _fill_6digit_verification_code(page, otp_code)
                d_end = time.time() + 45.0
                while time.time() < d_end:
                    if _is_on_upstash_dashboard(page):
                        return "LOGGED_IN"
                    time.sleep(0.35)
        except Exception:
            pass
        time.sleep(0.35)

    if _is_on_upstash_dashboard(page):
        return "LOGGED_IN"
    return "NO_ACCOUNT"


def register_or_login_upstash_account(context, page, acc_spec: Dict[str, Any]) -> bool:
    """
    Aliran Pintar Langkah 1-8 Upstash:
    1. Bersihkan sesi lama & cuba Log In dahulu (jika akaun sudah disahkan 2FA sebelum ini).
    2. Jika tiada akaun -> klik 'Create an account' -> isi Email & Password -> klik 'Sign Up'.
    3. Kunci masa tepat selepas klik 'Sign Up' (paparan MYT) -> ambil kod 6-digit baharu -> Submit.
    4. Sahkan tiba di https://console.upstash.com/home.
    """
    target_email = acc_spec["email"]
    password = acc_spec["password"]
    idx_str = acc_spec["index"]

    print("\n" + "=" * 72)
    print(f"🔐 [LANGKAH 1-8 UPSTASH] Pengesahan Akaun [{idx_str}]: {target_email}")
    print("=" * 72)

    ensure_clean_logged_out_session(context, page)

    # Langkah 1: Cuba Log In dahulu jika akaun sudah tercipta sebelum ini
    login_status = _attempt_login_first(page, target_email, password)
    if login_status == "LOGGED_IN":
        human_pause(0.8, 1.5)
        return True

    # Langkah 2: Tiada akaun -> Klik 'Create an account' untuk pendaftaran baharu
    create_acc_link = page.locator('a:visible:has-text("Create an account"), button:visible:has-text("Create an account")').first
    if create_acc_link.is_visible(timeout=4000):
        print("[*] Mengklik pautan 'Create an account'...")
        human_click_element(page, create_acc_link)
        human_pause(0.8, 1.5)
    else:
        page.goto("https://console.upstash.com/auth/sign-up", wait_until="domcontentloaded", timeout=25000)
        human_pause(0.8, 1.5)

    resolve_upstash_challenges_and_verify(page, stage_tag="SIGNUP_FORM_OPEN")

    # Langkah 3-4: Isi Email & Password pada halaman /auth/sign-up
    email_input = page.locator('input[type="email"]:visible, input[name="email"]:visible, input[placeholder*="Email" i]:visible').first
    pass_input = page.locator('input[type="password"]:visible, input[name="password"]:visible').first

    try:
        email_input.wait_for(state="visible", timeout=10000)
        pass_input.wait_for(state="visible", timeout=10000)
    except Exception as exc:
        save_step_failure_bundle(page, f"acc{idx_str}_signup_form_missing")
        raise RuntimeError(f"Medan borang Sign Up Upstash tidak ditemui: {exc}") from exc

    print(f"[*] Mengisi emel pendaftaran baharu: {target_email}")
    email_input.fill("")
    human_type_natural(email_input, target_email, allow_typo=False)

    print("[*] Mengisi kata laluan akaun (dari UPSTASH_PASSWORD)...")
    pass_input.fill("")
    human_type_natural(pass_input, password, allow_typo=False)

    resolve_upstash_challenges_and_verify(page, stage_tag="BEFORE_SIGNUP_CLICK")

    # Jika sesi Login terdahulu baru selesai redirect ke papan pemuka, teruskan tanpa mencari Sign Up
    if _is_on_upstash_dashboard(page):
        refresh_and_dismiss_popups(page)
        print(f"[✓] [LOGIN REDIRECT SELESAI] Akaun [{idx_str}] ({target_email}) sudah aktif di papan pemuka: {page.url}")
        return True

    signup_btn = page.locator(
        'button[type="submit"]:visible, button:visible:has-text("Sign Up"), button:visible:has-text("Log In")'
    ).first
    try:
        signup_btn.wait_for(state="visible", timeout=12000)
    except Exception:
        if _is_on_upstash_dashboard(page):
            refresh_and_dismiss_popups(page)
            return True
        pass_input.press("Enter")
        signup_btn = None

    # Set masa rujukan tepat pada saat menekan pendaftaran (MYT)
    otp_cutoff_ts = time.time()
    if signup_btn is not None:
        print(f"[*] Menekan butang 'Sign Up' pada {otp_reader.fmt_myt(otp_cutoff_ts)}...")
        human_click_element(page, signup_btn)

    otp_text_loc = page.get_by_text(re.compile(r"6 digit verification code|verification code sent", re.IGNORECASE)).first
    otp_box_loc = page.locator('input[maxlength="1"]:visible').first
    otp_prompt_locator = otp_text_loc.or_(otp_box_loc).first

    screen_state = "UNKNOWN"
    deadline = time.time() + 18.0
    while time.time() < deadline:
        if _is_on_upstash_dashboard(page):
            screen_state = "HOME_READY"
            break
        try:
            if otp_prompt_locator.is_visible(timeout=150):
                screen_state = "OTP_REQUIRED"
                break
        except Exception:
            pass
        time.sleep(0.35)

    if screen_state == "UNKNOWN":
        resolve_upstash_challenges_and_verify(page, stage_tag="AFTER_SIGNUP_CLICK")
        try:
            if otp_prompt_locator.is_visible(timeout=2500):
                screen_state = "OTP_REQUIRED"
        except Exception:
            pass

    if screen_state != "HOME_READY":
        if screen_state != "OTP_REQUIRED":
            try:
                otp_prompt_locator.wait_for(state="visible", timeout=8000)
            except Exception as exc:
                save_step_failure_bundle(page, f"acc{idx_str}_otp_screen_missing")
                raise RuntimeError(f"Skrin pengesahan 6-digit tidak muncul selepas Sign Up: {exc}") from exc

        print("[*] Skrin pengesahan 6-digit aktif. Mengambil kod OTP segar daripada Gmail...")
        otp_code = otp_reader.wait_for_upstash_otp(
            target_email=target_email,
            min_timestamp_utc=otp_cutoff_ts,
            timeout_seconds=300,
            poll_interval=10,
        )
        _fill_6digit_verification_code(page, otp_code)

        dash_deadline = time.time() + 45.0
        arrived = False
        while time.time() < dash_deadline:
            if _is_on_upstash_dashboard(page):
                arrived = True
                break
            time.sleep(0.35)

        if not arrived and _is_on_upstash_dashboard(page):
            arrived = True

        if not arrived:
            save_step_failure_bundle(page, f"acc{idx_str}_post_otp_home_missing")
            raise RuntimeError(f"Pelayar tidak beralih ke console.upstash.com/home selepas hantar OTP ({page.url}).")

    refresh_and_dismiss_popups(page)
    print(f"[✓] [BERJAYA] Akaun [{idx_str}] ({target_email}) berjaya masuk ke papan pemuka: {page.url}")
    return True


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Upstash Auth & 6-Digit OTP Signup Module")
    parser.add_argument("--dry-run", action="store_true", help="Semak keserasian modul & konfigurasi tanpa membuka pelayar.")
    parser.add_argument("--browser", type=str, default="", choices=["", "camoufox", "edge"], help="Enjin pelayar: camoufox (lalai) atau edge.")
    parser.add_argument("--index", type=int, default=1, help="Indeks akaun sasaran untuk ujian langsung.")
    parser.add_argument("--run-live", action="store_true", help="Jalankan ujian pendaftaran langsung untuk satu akaun (--index).")
    args = parser.parse_args()

    if args.dry_run:
        q = cfg.get_accounts_queue()
        print(json.dumps({
            "ok": True,
            "module": "02_upstash_auth_signup",
            "default_browser_engine": cfg.DEFAULT_BROWSER_ENGINE,
            "b2_captcha_solver_linked": bool(b2_cap),
            "b2_vlm_advisor_linked": bool(b2_advisor),
            "edge_binary_exists": EDGE_LINUX_BINARY.exists(),
            "accounts_loaded": len(q),
            "first_account_email": q[0]["email"] if q else None,
        }, indent=2, ensure_ascii=False))
    elif args.run_live:
        spec = cfg.build_account_spec(args.index)
        bundle, ctx, pg = launch_upstash_browser(args.browser)
        try:
            register_or_login_upstash_account(ctx, pg, spec)
        finally:
            bundle.close()

import os
import sys
import json
import time
import random
import argparse
import importlib
from pathlib import Path
from X00_llm_client_a1 import llm_get_selector_sync

CURRENT_DIR = Path(__file__).resolve().parent           # .../B2-ACC-SCRIPT/TEST_A1
PARENT_DIR = CURRENT_DIR.parent                         # .../B2-ACC-SCRIPT
ROOT_DIR = PARENT_DIR.parent                            # .../stremio-sub-addon
TEST_DIR = PARENT_DIR / "TEST"

for p in [str(CURRENT_DIR), str(PARENT_DIR), str(ROOT_DIR), str(TEST_DIR)]:
    if p not in sys.path:
        sys.path.insert(0, p)

b2_advisor = importlib.import_module("X09_vlm_llm_advisor_a1")
step01_cap = importlib.import_module("X02_b2_step01_chromium_a1")


def _smart_pause(min_s: float = 0.7, max_s: float = 1.9) -> None:
    """Jeda ritme manusia pintar (pantas tetapi semula jadi)."""
    time.sleep(random.uniform(min_s, max_s))


def dismiss_cookie_banner_smart(page) -> bool:
    """Menutup banner kuki OneTrust ('Accept All Cookies' / X) jika menghalang paparan."""
    for sel in (
        '#onetrust-accept-btn-handler',
        'button:has-text("Accept All Cookies")',
        'button.onetrust-close-btn-handler',
        '#onetrust-banner-sdk button[aria-label="Close"]',
    ):
        try:
            btn = page.locator(sel).first
            if btn.is_visible(timeout=400):
                btn.click(force=True)
                print("[✓] [COOKIE GUARD] Banner kuki ditutup.")
                _smart_pause(0.4, 0.8)
                return True
        except Exception:
            continue
    return False


def _human_bezier_click(page, locator) -> bool:
    """Menggerakkan kursor secara lengkung organik ke elemen sasaran sebelum mengklik."""
    dismiss_cookie_banner_smart(page)
    try:
        locator.scroll_into_view_if_needed()
    except Exception:
        pass
    try:
        box = locator.bounding_box()
        if box and box.get("width", 0) > 0 and box.get("height", 0) > 0:
            tx = box["x"] + box["width"] * random.uniform(0.32, 0.68)
            ty = box["y"] + box["height"] * random.uniform(0.32, 0.68)
            page.mouse.move(tx + random.uniform(-35, 35), ty + random.uniform(-20, 20), steps=random.randint(8, 14))
            time.sleep(random.uniform(0.15, 0.35))
            page.mouse.move(tx, ty, steps=random.randint(6, 12))
            _smart_pause(0.35, 0.85)
            page.mouse.click(tx, ty, delay=random.randint(55, 125))
            return True
    except Exception:
        pass
    try:
        locator.click(force=True)
        return True
    except Exception:
        return False



def _llm_selector(page, objective: str, context: str, fallback_selectors: list, element_name: str):
    """Get selector via LLM, fallback to hardcoded list. Raises if all fail."""
    print(f"[*] [LLM] Minta selector untuk {element_name}...")
    llm_selector, confidence, reasoning = llm_get_selector_sync(
        page, objective=objective, context=context, max_nodes=150
    )
    if llm_selector and confidence > 0.5:
        for frame in page.frames:
            try:
                loc = frame.locator(llm_selector).first
                if loc.is_visible(timeout=2000):
                    print(f"[✓] [LLM] {element_name}: {llm_selector} (conf: {confidence:.2f})")
                    return loc, frame
            except Exception:
                continue
        print(f"[!] [LLM] {element_name} selector not visible, fallback...")
    # Fallback
    for sel in fallback_selectors:
        for frame in page.frames:
            try:
                loc = frame.locator(sel).first
                if loc.is_visible(timeout=1000):
                    print(f"[✓] [FALLBACK] {element_name}: {sel}")
                    return loc, frame
            except Exception:
                continue
    # All failed - raise with context
    raise Exception(f"[{element_name}] All selectors failed. LLM: {llm_selector} (conf: {confidence}), Fallbacks: {fallback_selectors}")


def _solve_login_captcha_if_any(page, observer, resolve_turnstile, stage_tag: str) -> None:
    """Menyelesaikan Turnstile atau popup reCAPTCHA audio semasa log masuk sebelum 2FA."""
    try:
        step01_cap.resolve_cloudflare_turnstile(page, max_retries=3)
    except Exception:
        resolve_turnstile(page)

    has_cap = False
    try:
        for fr in page.frames:
            f_url = (fr.url or "").lower()
            if "recaptcha/api2/bframe" in f_url or "recaptcha/api2/anchor" in f_url:
                has_cap = True
                break
    except Exception:
        pass

    if not has_cap:
        try:
            vlm_rep = observer.inspect_setup_or_2fa_screen(page, stage_name=stage_tag)
            v_data = (vlm_rep.get("data") or {}) if isinstance(vlm_rep, dict) else {}
            obs_txt = json.dumps(v_data).lower()
            if v_data.get("captcha_visible") or "recaptcha" in obs_txt or "audio" in obs_txt or "challenge" in obs_txt:
                has_cap = True
        except Exception:
            pass

    if has_cap:
        print(f"[*] [CAPTCHA LOGIN] Menyelesaikan pop-up audio/Captcha pada '{stage_tag}'...")
        step01_cap.solve_captcha_target(page, target_mode="signup", max_attempts=5)
        _smart_pause(1.2, 2.4)


def run_step03(page, target_email: str, b2_password: str, email_handler, human_delay, human_type, resolve_turnstile):
    """Langkah 3 (V6): Log masuk di user_signin.htm (Next -> Password), tunggu skrin 2FA, ambil kod OTP & masuk Dashboard."""
    print("\n---> [LANGKAH 3 - V6] Log Masuk & Pengesahan Kod 2FA...")
    observer = b2_advisor.get_b2_observer()

    try:
        page.bring_to_front()
    except Exception:
        pass

    dismiss_cookie_banner_smart(page)

    # Jika Backblaze sudah terus membawa pelayar ke papan pemuka bucket selepas Create Account
    if "b2_buckets.htm" in str(page.url or "").lower():
        print("[✓] Pelayar sudah berada di Papan Pemuka Buckets secara automatik!")
        return

    # Jika pelayar belum berada di user_signin.htm, navigasikan terus
    if "user_signin.htm" not in str(page.url or "").lower():
        page.goto("https://secure.backblaze.com/user_signin.htm", wait_until="domcontentloaded", timeout=20000)
        _smart_pause(1.0, 2.0)
        if "b2_buckets.htm" in str(page.url or "").lower():
            print("[✓] Kuki sesi aktif disahkan — terus tiba di Papan Pemuka Buckets!")
            return

    dismiss_cookie_banner_smart(page)
    resolve_turnstile(page)

    # 1. Pastikan medan emel diisi dengan tepat
    email_field, _ = _llm_selector(
        page,
        objective="Find the email input field on Backblaze sign-in page",
        context="Backblaze user_signin.htm, need email field",
        fallback_selectors=['#email-field:visible', 'input[name="email-field"]:visible', 'input[type="email"]:visible'],
        element_name="email field"
    )
    if email_field and email_field.is_visible(timeout=8000):
        val = (email_field.input_value() or "").strip()
        if not val or target_email.lower() not in val.lower():
            email_field.fill("")
            human_type(email_field, target_email)
            _smart_pause(0.6, 1.3)
        else:
            print(f"[✓] Medan emel sedia terisi: {val}")

    def _wait_dom_ready_poll(check_fn, max_wait_s: float = 4.5) -> bool:
        deadline = time.time() + max_wait_s
        while time.time() < deadline:
            try:
                if check_fn():
                    return True
            except Exception:
                pass
            time.sleep(0.25)
        return False

    # 2. Klik Butang 'Next' dengan pengesahan peralihan pantas ke kotak kata laluan
    pass_field, _ = _llm_selector(
        page,
        objective="Find the password input field on Backblaze sign-in page",
        context="Backblaze sign-in, after email, need password field",
        fallback_selectors=['input[type="password"]:not(.hidden-password-field):visible', 'input#password-field:visible', 'input[name*="password" i]:visible'],
        element_name="password field"
    )
    next_btn, _ = _llm_selector(
        page,
        objective="Find the Next button on Backblaze sign-in page",
        context="Backblaze sign-in, email filled, need to click Next",
        fallback_selectors=['button:visible:has-text("Next")', '#submit-button:visible', 'input[type="submit"]:visible'],
        element_name="Next button"
    )

    if not pass_field.is_visible(timeout=400) and next_btn.is_visible(timeout=4000):
        print("[*] Mengklik butang 'Next'...")
        _human_bezier_click(page, next_btn)
        _wait_dom_ready_poll(lambda: pass_field.is_visible(timeout=150), max_wait_s=3.5)

    # Semakan susulan pantas jika klik pertama pada 'Next' belum membuka medan kata laluan
    if not pass_field.is_visible(timeout=300):
        dismiss_cookie_banner_smart(page)
        if next_btn.is_visible(timeout=1000):
            print("[*] Mencuba klik semula 'Next' / tekan Enter...")
            _human_bezier_click(page, next_btn)
            _wait_dom_ready_poll(lambda: pass_field.is_visible(timeout=150), max_wait_s=2.5)
        if not pass_field.is_visible(timeout=300) and email_field.is_visible(timeout=600):
            email_field.press("Enter")
            _wait_dom_ready_poll(lambda: pass_field.is_visible(timeout=150), max_wait_s=2.5)

    # 3. Masukkan Kata Laluan
    try:
        pass_field.wait_for(state="visible", timeout=6000)
    except Exception:
        _solve_login_captcha_if_any(page, observer, resolve_turnstile, stage_tag="STEP03_PASSWORD_FIELD_CHECK")
        pass_field.wait_for(state="visible", timeout=6000)

    human_type(pass_field, b2_password)
    _smart_pause(0.35, 0.75)

    # 4. Klik Log Masuk (Sign In) & kesan kotak 2FA atau papan pemuka segera
    signin_btn, _ = _llm_selector(
        page,
        objective="Find the Sign In button on Backblaze sign-in page",
        context="Backblaze sign-in, password filled, need to click Sign In",
        fallback_selectors=['button:visible:has-text("Sign in")', 'button:visible:has-text("Sign In")', '#submit-button:visible'],
        element_name="Sign In button"
    )
    print("[*] Mengklik butang 'Sign In'...")
    _human_bezier_click(page, signin_btn)
    code_probe, _ = _llm_selector(
        page,
        objective="Find the 2FA verification code input field",
        context="Backblaze 2FA screen, need OTP input field",
        fallback_selectors=['input[name="code"]:visible', 'input[id*="code" i]:visible', 'input[autocomplete="one-time-code"]:visible'],
        element_name="2FA code field (probe)"
    )
    _wait_dom_ready_poll(
        lambda: code_probe.is_visible(timeout=150) or ("b2_buckets.htm" in str(page.url or "").lower()),
        max_wait_s=6.5,
    )

    # 5. Tunggu Kotak Input Kod 2FA Muncul di Skrin SEBELUM Meminta OTP dari Gmail
    print("[*] Menunggu kotak input kod 2FA muncul di skrin...")
    code_field, _ = _llm_selector(
        page,
        objective="Find the 2FA verification code input field",
        context="Backblaze 2FA screen, need OTP input field",
        fallback_selectors=['input[name="code"]:visible', 'input[id*="code" i]:visible', 'input[autocomplete="one-time-code"]:visible'],
        element_name="2FA code field"
    )
    try:
        code_field.wait_for(state="visible", timeout=15000)
    except Exception:
        _solve_login_captcha_if_any(page, observer, resolve_turnstile, stage_tag="STEP03_2FA_INPUT_CHECK")
        try:
            code_field.wait_for(state="visible", timeout=15000)
        except Exception:
            b2_advisor.save_v6_diagnostic_bundle(page, "step03_2fa_box_missing")
            code_field.wait_for(state="visible", timeout=8000)

    print("[✓] Kotak kod 2FA ditemui di skrin! Mengambil kod pengesahan daripada Gmail...")
    _smart_pause(0.8, 1.5)

    # 6. Ambil kod OTP dari Gmail & isi
    otp_code = email_handler.wait_for_2fa_code(target_email, timeout_seconds=300, poll_interval=20)
    human_type(code_field, otp_code)
    _smart_pause(0.8, 1.8)

    try:
        trust_chk, _ = _llm_selector(
            page,
            objective="Find the 'Trust this device' or 'Remember me' checkbox",
            context="Backblaze 2FA screen, after code entry, optional trust checkbox",
            fallback_selectors=['input[type="checkbox"]:visible', '.toggle:visible'],
            element_name="trust checkbox"
        )
        if trust_chk.is_visible(timeout=1500):
            trust_chk.check(force=True)
    except Exception:
        pass

    enter_code_btn, _ = _llm_selector(
        page,
        objective="Find the Enter Code / Submit button for 2FA",
        context="Backblaze 2FA screen, code entered, need to submit",
        fallback_selectors=['button:visible:has-text("Enter Code")', 'input[value="Enter Code"]:visible'],
        element_name="Enter Code button"
    )
    _human_bezier_click(page, enter_code_btn)

    # 7. Tunggu sehingga tiba di papan pemuka bucket
    try:
        page.wait_for_url("**/b2_buckets.htm*", timeout=22000)
    except Exception:
        vlm_dash = observer.inspect_setup_or_2fa_screen(page, stage_name="STEP03_POST_2FA_DASHBOARD_CHECK")
        if vlm_dash.get("ok") and vlm_dash.get("data", {}).get("page_state") != "B2_BUCKETS_DASHBOARD":
            if enter_code_btn.is_visible(timeout=1500):
                _human_bezier_click(page, enter_code_btn)
        page.wait_for_url("**/b2_buckets.htm*", timeout=15000)

    _smart_pause(1.2, 2.5)
    print("[✓] Berjaya melepasi 2FA dan tiba di Papan Pemuka Buckets!")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="B2 V6 Step 03 Login & 2FA Verification")
    parser.add_argument("--dry-run", action="store_true", help="Semak keserasian modul tanpa buka pelayar.")
    args = parser.parse_args()
    if args.dry_run:
        obs = b2_advisor.get_b2_observer()
        print(json.dumps({
            "ok": True,
            "module": "X05_b2_step03_login_2fa_a1",
            "mode": "DRY_RUN",
            "observer_enabled": obs.enabled,
        }, indent=2, ensure_ascii=False))

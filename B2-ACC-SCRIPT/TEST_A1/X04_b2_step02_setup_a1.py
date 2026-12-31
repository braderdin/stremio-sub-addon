import os
import sys
import json
import time
import random
import argparse
import importlib
from pathlib import Path
from X00_llm_client_a1 import llm_get_selector_sync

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

b2_advisor = importlib.import_module("X09_vlm_llm_advisor_a1")
step01_cap = importlib.import_module("X02_b2_step01_chromium_a1")


def dismiss_cookie_banner_smart(page, human_delay=None) -> bool:
    """Menutup banner kuki OneTrust ('Accept All Cookies' / butang X) jika menghalang paparan."""
    selectors = [
        '#onetrust-accept-btn-handler',
        'button:has-text("Accept All Cookies")',
        'button.onetrust-close-btn-handler',
        '#onetrust-banner-sdk button[aria-label="Close"]',
    ]
    for sel in selectors:
        try:
            btn = page.locator(sel).first
            if btn.is_visible(timeout=500):
                btn.click(force=True)
                print("[✓] [COOKIE GUARD] Banner kuki ditutup secara automatik.")
                if callable(human_delay):
                    human_delay(0.4, 0.9)
                else:
                    time.sleep(0.5)
                return True
        except Exception:
            continue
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
    for sel in fallback_selectors:
        for frame in page.frames:
            try:
                loc = frame.locator(sel).first
                if loc.is_visible(timeout=1000):
                    print(f"[✓] [FALLBACK] {element_name}: {sel}")
                    return loc, frame
            except Exception:
                continue
    raise Exception(f"[{element_name}] All selectors failed. LLM: {llm_selector} (conf: {confidence}), Fallbacks: {fallback_selectors}")


def _organic_move_and_click(page, locator, human_delay) -> bool:
    dismiss_cookie_banner_smart(page, human_delay)
    """Menggerakkan kursor secara lembut ke sasaran sebelum mengklik."""
    try:
        locator.scroll_into_view_if_needed()
    except Exception:
        pass
    try:
        box = locator.bounding_box()
        if box and box.get("width", 0) > 0 and box.get("height", 0) > 0:
            tx = box["x"] + box["width"] * random.uniform(0.32, 0.68)
            ty = box["y"] + box["height"] * random.uniform(0.32, 0.68)
            page.mouse.move(tx + random.uniform(-40, 40), ty + random.uniform(-25, 25), steps=random.randint(10, 18))
            time.sleep(random.uniform(0.2, 0.45))
            page.mouse.move(tx, ty, steps=random.randint(8, 14))
            human_delay(0.6, 1.4)
            page.mouse.click(tx, ty, delay=random.randint(65, 145))
            return True
    except Exception:
        pass
    try:
        locator.click()
        return True
    except Exception:
        return False


def _is_page_forbidden(page) -> bool:
    """Menyemak sama ada pelayan memulangkan halaman sekatan 'Forbidden' (HTTP 403)."""
    try:
        body_txt = (page.evaluate("() => (document.body && document.body.innerText) || ''") or "").strip().lower()
        if body_txt == "forbidden" or (len(body_txt) < 120 and "forbidden" in body_txt):
            return True
    except Exception:
        pass
    return False


def _warmup_backblaze_domains(page, human_delay, resolve_turnstile) -> None:
    """Melawat domain utama & gerbang signin Backblaze untuk kuki WAF sebelum buka pautan emel."""
    try:
        print("[*] [V6 WARM-UP] Menyediakan kuki WAF di www.backblaze.com & secure.backblaze.com...")
        page.goto("https://www.backblaze.com/", wait_until="domcontentloaded", timeout=30000)
        human_delay(1.8, 3.2)
        resolve_turnstile(page, max_retries=4)

        page.goto("https://secure.backblaze.com/user_signin.htm", wait_until="domcontentloaded", timeout=30000)
        human_delay(2.0, 3.5)
        resolve_turnstile(page, max_retries=4)
    except Exception as exc:
        print(f"[*] Info warm-up domain sebelum pengaktifan: {exc}")


def _has_recaptcha_or_security_gate(target_page) -> bool:
    """Mengesan sama ada bingkai reCAPTCHA (anchor/bframe) atau halaman Security Check muncul."""
    try:
        title_l = (target_page.title() or "").lower()
        if "security check" in title_l:
            return True
        for fr in target_page.frames:
            f_url = (fr.url or "").lower()
            if "recaptcha/api2/bframe" in f_url or "recaptcha/enterprise/bframe" in f_url:
                return True
            if "recaptcha/api2/anchor" in f_url or "recaptcha/enterprise/anchor" in f_url:
                return True
        body_l = (target_page.evaluate("() => (document.body && document.body.innerText) || ''") or "").lower()
        if "not so fast" in body_l or "security check" in body_l:
            return True
    except Exception:
        pass
    return False


def _clear_post_email_captcha_layers(target_page, observer, resolve_turnstile, stage_tag: str) -> None:
    """Menyelesaikan Cloudflare Turnstile & popup reCAPTCHA audio menggunakan pengesanan DOM + VLM 512px."""
    try:
        step01_cap.resolve_cloudflare_turnstile(target_page, max_retries=3)
    except Exception:
        resolve_turnstile(target_page)

    captcha_detected = _has_recaptcha_or_security_gate(target_page)
    if not captcha_detected:
        # Jika borang kata laluan belum kelihatan, minta VLM 512px periksa skrin secara visual
        pass_probe, _ = _llm_selector(
        target_page,
        objective="Find the password input field for account creation",
        context="Backblaze account setup page, need to enter new password",
        fallback_selectors=['#create-account-password', 'input[type="password"]'],
        element_name="password field (probe)"
    )
        try:
            if not pass_probe.is_visible(timeout=2500):
                vlm_rep = observer.inspect_setup_or_2fa_screen(target_page, stage_name=stage_tag)
                v_data = (vlm_rep.get("data") or {}) if isinstance(vlm_rep, dict) else {}
                p_state = str(v_data.get("page_state") or "").upper()
                obs_txt = json.dumps(v_data).lower()
                if (
                    v_data.get("captcha_visible")
                    or "CAPTCHA" in p_state
                    or "SECURITY" in p_state
                    or "recaptcha" in obs_txt
                    or "audio" in obs_txt
                    or "challenge" in obs_txt
                ):
                    print(f"[👁️ VLM] Pop-up Captcha/Security dikesan pada peringkat '{stage_tag}'!")
                    captcha_detected = True
        except Exception:
            pass

    if captcha_detected:
        print(f"[*] [CAPTCHA SELEPAS EMEL] Memulakan penyelesai Turnstile & 5 lapisan audio ({stage_tag})...")
        try:
            step01_cap.resolve_cloudflare_turnstile(target_page, max_retries=3)
        except Exception:
            pass
        mode = "gate" if "security check" in (target_page.title() or "").lower() else "signup"
        step01_cap.solve_captcha_target(target_page, target_mode=mode, max_attempts=5)
        time.sleep(random.uniform(2.0, 3.5))
        try:
            step01_cap.resolve_cloudflare_turnstile(target_page, max_retries=2)
        except Exception:
            pass


# -------------------------------------------------------------
# Fungsi Turnstile Setup V6 (selepas kata laluan, sebelum Next)
# -------------------------------------------------------------
def _wait_for_password_field(page, timeout_s: float = 8.0) -> bool:
    """Tunggu medan kata laluan muncul ATAU Turnstile aktif."""
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        try:
            if page.locator('input[type="password"]:visible').first.is_visible(timeout=500):
                return True
            for frame in page.frames:
                if "turnstile" in (frame.url or "").lower():
                    return True
        except Exception:
            pass
        time.sleep(0.25)
    return False

def resolve_cloudflare_turnstile_setup(page, max_retries: int = 15):
    """Klik Turnstile Cloudflare semasa Setup Kata Laluan."""
    for _ in range(max_retries):
        try:
            for frame in page.frames:
                if "challenges.cloudflare.com" in frame.url or "turnstile" in frame.url:
                    chk = frame.query_selector('input[type=checkbox], .ctp-checkbox-label')
                    if chk:
                        print('[*] [SETUP TURNSTILE] Mengklik cabaran Cloudflare...')
                        chk.click()
                        page.wait_for_timeout(2500)
            content = page.content().lower()
            if "just a moment" not in content and "attention required" not in content:
                break
        except Exception:
            continue
        page.wait_for_timeout(2000)

def run_step02(page, activation_link: str, b2_password: str, human_delay, human_type, resolve_turnstile):
    """Langkah 2 (V6): Buka pautan pengaktifan tanpa Forbidden, set kata laluan, pilih US West, tanda syarat, klik Create Account."""
    print("\n---> [LANGKAH 2 - V6] Penetapan Kata Laluan & Wilayah US West...")
    observer = b2_advisor.get_b2_observer()

    # Buka tab baharu bersih (tanpa referer pihak ketiga seperti github.io) seakan klik dari Gmail
    target_page = page
    try:
        target_page = page.context.new_page()
        print("[*] [TAB BAHARU V6] Membuka tab baharu bersih untuk pautan pengaktifan e-mel...")
    except Exception:
        target_page = page

    for attempt in range(1, 4):
        print(f"[*] Membuka pautan pengaktifan (cubaan #{attempt}/3)...")
        try:
            target_page.goto(
                activation_link,
                wait_until="domcontentloaded",
                timeout=35000,
            )
        except Exception as nav_exc:
            print(f"[!] Info navigasi pautan pengaktifan: {nav_exc}")

        human_delay(2.5, 4.5)
        _clear_post_email_captcha_layers(target_page, observer, resolve_turnstile, stage_tag=f"STEP02_AFTER_LINK_TRY_{attempt}")

        if not _is_page_forbidden(target_page):
            break

        print(f"[!] Sekatan 'Forbidden' dikesan pada cubaan #{attempt}! Memerhati dengan VLM 512px...")
        b2_advisor.save_v6_diagnostic_bundle(target_page, f"step02_forbidden_try{attempt}")
        vlm_rep = observer.inspect_setup_or_2fa_screen(target_page, stage_name=f"STEP02_FORBIDDEN_TRY_{attempt}")
        observer.consult_llm_supervisor(
            stage_name=f"STEP02_FORBIDDEN_TRY_{attempt}",
            current_url=str(target_page.url or activation_link),
            vlm_report=vlm_rep,
            extra_context="Server returned HTTP 403 Forbidden when opening email activation_link.",
        )
        time.sleep(random.uniform(5.0, 8.0))
        try:
            target_page.goto("https://www.backblaze.com/", wait_until="domcontentloaded", timeout=25000)
            human_delay(2.0, 3.5)
        except Exception:
            pass

    if _is_page_forbidden(target_page):
        b2_advisor.save_v6_diagnostic_bundle(target_page, "step02_forbidden_final")
        raise RuntimeError("Halaman pautan pengaktifan Backblaze masih memulangkan 'Forbidden' selepas 3 cubaan pemulihan.")

    # 1. Isi Kata Laluan Utama & Pengesahan
    pass_input = target_page.locator('#create-account-password, input[type="password"]').first
    try:
        pass_input.wait_for(state="visible", timeout=10000)
    except Exception:
        _clear_post_email_captcha_layers(target_page, observer, resolve_turnstile, stage_tag="STEP02_PASSWORD_NOT_VISIBLE")
        pass_input.wait_for(state="visible", timeout=12000)

    def _fast_pause(min_s: float = 0.35, max_s: float = 0.85) -> None:
        time.sleep(random.uniform(min_s, max_s))

    def _wait_setup_transition(max_wait_s: float = 7.5) -> bool:
        """Memantau pertukaran halaman sebenar selepas klik Create Account setiap 0.35s."""
        deadline = time.time() + max_wait_s
        while time.time() < deadline:
            cur_u = str(target_page.url or "").lower()
            if "account_setup.htm" not in cur_u:
                return True
            try:
                if target_page.locator('#email-field:visible, input[name="code"]:visible').first.is_visible(timeout=150):
                    return True
            except Exception:
                pass
            time.sleep(0.35)
        return "account_setup.htm" not in str(target_page.url or "").lower()

    human_type(pass_input, b2_password)
    _fast_pause(0.35, 0.75)

    confirm_input, _ = _llm_selector(
        target_page,
        objective="Find the confirm password input field (second password field)",
        context="Backblaze account setup, need to re-enter password for confirmation",
        fallback_selectors=['#create-account-reenter-password', 'input[type="password"]'],
        element_name="confirm password field"
    )
    if confirm_input.is_visible(timeout=2000):
        human_type(confirm_input, b2_password)
        _fast_pause(0.35, 0.75)

    # 2. Pilih Wilayah Storan US West (Fallback US East)
    try:
        region_select, _ = _llm_selector(
        target_page,
        objective="Find the region dropdown/select for bucket storage location",
        context="Backblaze account setup, need to select US West region",
        fallback_selectors=['#storage-region-select', '.ant-select-selection-search-input', '.ant-select-selector'],
        element_name="region select"
    )
        if region_select.is_visible(timeout=2500):
            _organic_move_and_click(target_page, region_select, lambda a, b: _fast_pause(0.25, 0.55))
            _fast_pause(0.4, 0.85)
            us_west_option, _ = _llm_selector(
                target_page,
                objective="Find the US West option in the region dropdown",
                context="Backblaze region dropdown open, need to click US West",
                fallback_selectors=['.ant-select-item-option-content:has-text("US West")', 'div[title*="US West" i]'],
                element_name="US West option"
            )
            if us_west_option.is_visible(timeout=3000):
                _organic_move_and_click(target_page, us_west_option, lambda a, b: _fast_pause(0.25, 0.5))
                print("[✓] Wilayah US West dipilih.")
            else:
                print("[ℹ] Pilihan US West tidak wujud, kekal pada lalai (US East).")
                target_page.keyboard.press("Escape")
    except Exception as e:
        print(f"[!] Pemilihan wilayah: {e}")

    # 2b. Turnstile Setup V6 (selepas Langkah 2, sebelum Langkah 3)
    if _wait_for_password_field(target_page, timeout_s=8.0):
        resolve_cloudflare_turnstile_setup(target_page, max_retries=15)

    # 3. Tandakan Checkbox Terma (Terms of Service) & sahkan berjaya ditanda
    print("[*] Menandakan persetujuan Terma Perkhidmatan...")
    tos_checkbox, _ = _llm_selector(
        target_page,
        objective="Find the Terms of Service checkbox",
        context="Backblaze account setup, need to accept Terms of Service",
        fallback_selectors=['.ant-checkbox-input', 'input[type="checkbox"]'],
        element_name="TOS checkbox"
    )
    try:
        if not tos_checkbox.is_checked():
            tos_checkbox.check(force=True)
    except Exception:
        pass
    try:
        if not tos_checkbox.is_checked():
            tos_label, _ = _llm_selector(
                target_page,
                objective="Find the Terms of Service label to click",
                context="Backblaze account setup, checkbox not directly clickable, click label instead",
                fallback_selectors=['.ant-checkbox', 'label:has-text("Terms of Service")'],
                element_name="TOS label"
            )
            _organic_move_and_click(target_page, tos_label, lambda a, b: _fast_pause(0.25, 0.5))
    except Exception:
        pass
    _fast_pause(0.35, 0.75)


    # 4. Hantar Borang Create Account & sahkan peralihan halaman sebenar
    create_btn, _ = _llm_selector(
        target_page,
        objective="Find the Create Account submit button",
        context="Backblaze account setup, all fields filled, need to submit form",
        fallback_selectors=['button[type="submit"]:has-text("Create Account")', 'button:has-text("Create Account")'],
        element_name="Create Account button"
    )
    create_btn.wait_for(state="visible", timeout=8000)
    _organic_move_and_click(target_page, create_btn, lambda a, b: _fast_pause(0.3, 0.65))

    transitioned = _wait_setup_transition(max_wait_s=7.5)
    if not transitioned and _has_recaptcha_or_security_gate(target_page):
        print("[!] Pop-up Captcha/Turnstile dikesan selepas klik 'Create Account'! Menyelesaikan...")
        step01_cap.resolve_cloudflare_turnstile(target_page, max_retries=3)
        step01_cap.solve_captcha_target(target_page, target_mode="signup", max_attempts=5)
        transitioned = _wait_setup_transition(max_wait_s=6.0)

    # Semak pantas jika halaman masih di account_setup.htm: cuba klik semula terus dahulu sebelum VLM
    if not transitioned and "account_setup.htm" in str(target_page.url or "").lower() and create_btn.is_visible(timeout=1000):
        print("[!] Halaman masih di account_setup.htm — mencuba klik semula 'Create Account'...")
        _organic_move_and_click(target_page, create_btn, lambda a, b: _fast_pause(0.25, 0.55))
        transitioned = _wait_setup_transition(max_wait_s=6.5)

    if not transitioned and "account_setup.htm" in str(target_page.url or "").lower() and create_btn.is_visible(timeout=1000):
        print("[!] Masih di account_setup.htm — memeriksa dengan VLM...")
        vlm_sub = observer.inspect_setup_or_2fa_screen(target_page, stage_name="STEP02_CREATE_BTN_CHECK")
        if vlm_sub.get("ok") and vlm_sub.get("data", {}).get("page_state") == "ACCOUNT_SETUP_PASSWORD_FORM":
            _organic_move_and_click(target_page, create_btn, lambda a, b: _fast_pause(0.25, 0.55))
            _wait_setup_transition(max_wait_s=6.5)

    print("[✓] Borang Create Account berjaya dihantar.")
    return target_page


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="B2 V6 Step 02 Setup Password & Region")
    parser.add_argument("--dry-run", action="store_true", help="Semak keserasian modul & advisor VLM/LLM tanpa buka pelayar.")
    args = parser.parse_args()

    if args.dry_run:
        obs = b2_advisor.get_b2_observer()
        print(json.dumps({
            "ok": True,
            "module": "X04_b2_step02_setup_a1",
            "mode": "DRY_RUN",
            "observer_enabled": obs.enabled,
            "vlm_dim_px": b2_advisor.VLM_TARGET_DIM_PX,
        }, indent=2, ensure_ascii=False))


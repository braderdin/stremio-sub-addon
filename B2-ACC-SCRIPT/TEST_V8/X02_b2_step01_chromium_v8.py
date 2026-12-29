import os
import sys
import time
import json
import random
import argparse
import importlib
import tempfile
import urllib.request
from pathlib import Path

# Kebergantungan Pengecaman Audio Asal V2
import pydub
import speech_recognition

# Enjin Pelayar Microsoft Edge Stealth (Playwright)
from playwright.sync_api import sync_playwright

# -------------------------------------------------------------
# Penyelarasan Jalur Direktori (sys.path)
# -------------------------------------------------------------
CURRENT_DIR = Path(__file__).resolve().parent           # .../B2-ACC-SCRIPT/TEST_V8
PARENT_DIR = CURRENT_DIR.parent                         # .../B2-ACC-SCRIPT
ROOT_DIR = PARENT_DIR.parent                            # .../stremio-sub-addon
TEST_DIR = PARENT_DIR / "TEST"

for p in [str(CURRENT_DIR), str(PARENT_DIR), str(ROOT_DIR), str(TEST_DIR)]:
    if p not in sys.path:
        sys.path.insert(0, p)

# Pengurus Sesi Redis, VLM Advisor & Bahasa en-US (V8 Edge Only)
b2_session = importlib.import_module("X08_redis_session_v8")
b2_advisor = importlib.import_module("X09_vlm_llm_advisor_v8")
FORCED_BROWSER_LOCALE = b2_session.FORCED_BROWSER_LOCALE
EDGE_LINUX_BINARY = Path("/usr/bin/microsoft-edge")
EDGE_STEALTH_INIT_JS = """
(() => {
  try {
    Object.defineProperty(navigator, 'webdriver', { get: () => undefined });
  } catch (_) {}
  try {
    Object.defineProperty(navigator, 'language', { get: () => 'en-US' });
    Object.defineProperty(navigator, 'languages', { get: () => ['en-US', 'en'] });
  } catch (_) {}
  try {
    if (!window.chrome) {
      window.chrome = { runtime: {} };
    }
  } catch (_) {}
})();
"""


# -------------------------------------------------------------
# Ritme Manusiawi & Pengendalian Input Emel Presisi
# -------------------------------------------------------------
def human_delay(min_s: float = 1.5, max_s: float = 4.5):
    time.sleep(random.uniform(min_s, max_s))


def robust_human_type(locator, page, text: str):
    """
    Menaip emel mengikut ritme manusiawi dan mencetuskan acara DOM penuh
    bagi menghapuskan ralat merah 'Please enter a valid email address'.
    """
    locator.scroll_into_view_if_needed()
    locator.click()
    human_delay(0.8, 2.5)

    # Kosongkan medan input terlebih dahulu
    locator.fill("")
    time.sleep(0.5)

    # Taip satu persatu aksara
    locator.press_sequentially(text, delay=random.randint(110, 200))
    human_delay(1.0, 2.8)

    # Semak sekiranya ada aksara tertinggal
    if locator.input_value() != text:
        print(f"[!] Emel tidak lengkap. Mengisi semula nilai tepat: {text}")
        locator.fill(text)
        human_delay(1.0, 3.0)

    # Cetuskan event agar validasi borang React Backblaze mengiktiraf emel
    try:
        locator.dispatch_event("input")
        locator.dispatch_event("change")
        locator.press("Tab")
    except Exception:
        pass
    human_delay(1.0, 3.5)

    # Semak jika amaran merah masih wujud
    err_notice = page.locator("text=/Please enter a valid email address/i").first
    try:
        if err_notice.is_visible(timeout=1000):
            print("[!] Ralat merah dikesan. Memaksa pengemaskinian status borang...")
            locator.fill(text)
            locator.dispatch_event("input")
            locator.dispatch_event("change")
            locator.press("Tab")
            human_delay(1.0, 3.5)
    except Exception:
        pass


# -------------------------------------------------------------
# Sistem Pengekstrakan & Suntikan Token reCAPTCHA V2
# -------------------------------------------------------------
def get_recaptcha_token(page) -> str:
    """Mengambil token g-recaptcha-response dari DOM."""
    try:
        return page.evaluate("""() => {
            const el = document.querySelector('#emailRecaptcha textarea[name="g-recaptcha-response"]')
                       || document.querySelector('textarea[name="g-recaptcha-response"]')
                       || document.getElementById('g-recaptcha-response');
            return el ? el.value : '';
        }""")
    except Exception:
        return ""


def apply_recaptcha_token_to_page(page, token: str):
    """Menghantar token kepada sistem Backblaze mengikut jenis halangan."""
    if not token:
        return

    print(f"[✓] Token reCAPTCHA diperoleh: {token[:25]}...")
    page_title = page.title().lower()
    page_html = page.content().lower()

    if "security check" in page_title or "not so fast" in page_html:
        print("[✓] Menghantar token pengesahan onSubmit ke Backblaze...")
        page.evaluate("token => { if (typeof onSubmit === 'function') onSubmit(token); }", token)
        human_delay(3.0, 5.0)
    else:
        print("[✓] Menyuntik token ke dalam window.emailFormIframe...")
        page.evaluate("""token => {
            if (window.emailFormIframe && typeof window.emailFormIframe.updateProps === 'function') {
                window.emailFormIframe.updateProps({ fieldValues: { formCaptchaToken: token } });
            }
        }""", token)
        human_delay(3.0, 5.0)


def resolve_cloudflare_turnstile(page, max_retries: int = 15):
    """Pemeriksaan dan klik cabaran Cloudflare Turnstile."""
    for _ in range(max_retries):
        try:
            for frame in page.frames:
                if "challenges.cloudflare.com" in frame.url or "turnstile" in frame.url:
                    chk = frame.query_selector("input[type=checkbox], .ctp-checkbox-label, #challenge-stage")
                    if chk:
                        print("[*] Mengklik cabaran Cloudflare Turnstile...")
                        chk.click()
                        page.wait_for_timeout(3000)

            content = page.content().lower()
            if "just a moment" not in content and "attention required" not in content:
                break
        except Exception:
            pass
        page.wait_for_timeout(3000)


# -------------------------------------------------------------
# Enjin Automatik Pengecaman Suara Pintar + Pengesan VLM 512px
# -------------------------------------------------------------
def _is_captcha_popup_visible_dom(page) -> bool:
    """Menyemak secara pantas sama ada bframe cabaran gambar/audio masih terbuka pada DOM."""
    for frame in page.frames:
        f_url = (frame.url or "").lower()
        if "recaptcha" in f_url and "bframe" in f_url:
            try:
                is_open = frame.evaluate(
                    """() => {
                        const sels = ['#audio-response', '.rc-audiochallenge', '#rc-imageselect', '.rc-doscaptcha-header'];
                        for (const s of sels) {
                            const el = document.querySelector(s);
                            if (el) {
                                const st = window.getComputedStyle(el);
                                const r = el.getBoundingClientRect();
                                if (st.display !== 'none' && st.visibility !== 'hidden' && r.width > 10 && r.height > 10) {
                                    return true;
                                }
                            }
                        }
                        return false;
                    }"""
                )
                if is_open:
                    return True
            except Exception:
                continue
    return False


def _verify_captcha_cleared_with_vlm(page, target_mode: str, attempt: int) -> bool:
    """
    Mengambil snapshot selepas penyelesaian audio dan menelitinya dengan VLM 512px.
    Memulangkan True jika pop-up Captcha sudah hilang/selesai (tidak perlu ulang percubaan).
    """
    token = get_recaptcha_token(page)
    dom_popup_open = _is_captcha_popup_visible_dom(page)

    if token and not dom_popup_open:
        apply_recaptcha_token_to_page(page, token)
        return True

    try:
        observer = b2_advisor.get_b2_observer()
        if observer.enabled:
            vlm_res = observer.inspect_captcha_screen(
                page,
                context_note=f"mode={target_mode}, post_audio_attempt={attempt}"
            )
            if vlm_res.get("ok"):
                v_data = vlm_res.get("data") or {}
                p_state = str(v_data.get("page_state") or "").upper()
                cap_vis = v_data.get("captcha_visible")
                ch_mode = str(v_data.get("challenge_mode") or "").upper()

                if (
                    p_state == "CAPTCHA_SOLVED_OR_CLEAR"
                    or cap_vis is False
                    or (ch_mode == "NONE" and not dom_popup_open)
                ):
                    print(f"[✓] [VLM CAPTCHA] Pop-up disahkan sudah hilang/selesai selepas cubaan #{attempt}!")
                    if token:
                        apply_recaptcha_token_to_page(page, token)
                    return True

                print(f"[!] [VLM CAPTCHA] Pop-up susulan masih dikesan (state={p_state}, mode={ch_mode}). Meneruskan...")
                return False
    except Exception as v_exc:
        print(f"[*] Info semakan VLM Captcha: {v_exc}")

    return bool(token and not dom_popup_open)


def solve_captcha_target(page, target_mode: str = "signup", max_attempts: int = 4) -> bool:
    """
    Penyelesai Audio Pintar dengan Pemerhati Snapshot VLM 512px:
    1. Jika kotak semak Captcha belum ditanda & pop-up belum terbuka -> klik kotak semak.
    2. Jika pop-up gambar terbuka -> tunggu 1.5-2.5s, buat-buat klik 1-4 petak gambar
       secara terus (tanpa Verify), tunggu 1-3s baru klik ikon telinga (audio).
    3. Tunggu 1-3s sebelum muat turun audio, tunggu 1-3s lagi sebelum taip & Verify.
    4. Ambil snapshot & teliti guna VLM: jika sudah hilang, terus tamat tanpa ulang 2-5 kali.
    """
    print(f"[*] [PENYELESAI CAPTCHA] Menangani cabaran mod: {target_mode.upper()}...")

    for attempt in range(1, max_attempts + 1):
        print(f"[*] Percubaan penyelesaian #{attempt}/{max_attempts}...")

        # 1. Kenal pasti anchor frame yang sepadan
        anchor_frame = None
        for frame in page.frames:
            f_url = frame.url.lower()
            if "recaptcha" in f_url and "anchor" in f_url and "size=invisible" not in f_url:
                if target_mode == "signup" and "sa=signup" in f_url:
                    anchor_frame = frame
                    break
                elif target_mode == "gate" and ("sa=login" in f_url or "sa=signup" not in f_url):
                    anchor_frame = frame
                    break

        if not anchor_frame:
            for frame in page.frames:
                f_url = frame.url.lower()
                if "recaptcha" in f_url and "anchor" in f_url and "size=invisible" not in f_url:
                    anchor_frame = frame
                    break

        # 2. Klik kotak semakan anchor hanya jika pop-up cabaran belum terbuka
        if anchor_frame and not _is_captcha_popup_visible_dom(page):
            try:
                chk = anchor_frame.locator("#recaptcha-anchor, .recaptcha-checkbox").first
                if chk.is_visible(timeout=2500):
                    if chk.get_attribute("aria-checked") != "true":
                        print(f"[*] Mengklik kotak semak Captcha ({target_mode})...")
                        chk.click(force=True)
                        human_delay(1.8, 3.0)

                    if chk.get_attribute("aria-checked") == "true":
                        print(f"[✓] Kotak semak {target_mode} disahkan hijau!")
                        token = get_recaptcha_token(page)
                        apply_recaptcha_token_to_page(page, token)
                        return True
            except Exception:
                pass

        token = get_recaptcha_token(page)
        if token and not _is_captcha_popup_visible_dom(page):
            apply_recaptcha_token_to_page(page, token)
            return True

        # 3. Cari bframe cabaran (ikon fon kepala / gambar)
        bframe = None
        for _ in range(6):
            for frame in page.frames:
                f_url = frame.url.lower()
                if "recaptcha" in f_url and "bframe" in f_url:
                    bframe = frame
                    break
            if bframe:
                break
            page.wait_for_timeout(1500)

        if not bframe:
            if _verify_captcha_cleared_with_vlm(page, target_mode, attempt):
                return True
            continue

        # 4. Mekanisme Pintar: Simulasi klik 1-4 gambar dahulu sebelum ikon telinga
        try:
            resp_input = bframe.locator("#audio-response").first
            audio_already_open = False
            try:
                audio_already_open = resp_input.is_visible(timeout=800)
            except Exception:
                audio_already_open = False

            if not audio_already_open:
                tiles = bframe.locator("td.rc-imageselect-tile")
                tile_count = tiles.count()
                if tile_count > 0:
                    human_delay(1.5, 2.5)
                    pick_n = min(tile_count, random.randint(1, 4))
                    chosen_tiles = random.sample(range(tile_count), pick_n)
                    print(f"[*] Pop-up gambar dikesan — buat-buat klik {pick_n} petak gambar (tanpa Verify)...")
                    for t_idx in chosen_tiles:
                        try:
                            t_loc = tiles.nth(t_idx)
                            if t_loc.is_visible(timeout=1000):
                                t_loc.click(force=True)
                                time.sleep(random.uniform(0.35, 0.85))
                        except Exception:
                            continue

                print("[*] Menunggu 1-3 saat sebelum klik ikon telinga (audio)...")
                human_delay(1.0, 3.0)

                audio_btn = bframe.locator("#recaptcha-audio-button").first
                if audio_btn.is_visible(timeout=5000):
                    print("[*] Menekan butang audio reCAPTCHA (ikon fon kepala)...")
                    audio_btn.click(force=True)
                    human_delay(1.0, 3.0)

            dos_err = bframe.locator(".rc-doscaptcha-header, .rc-audiochallenge-error-message").first
            if dos_err.is_visible(timeout=1500):
                print("[!] Google mengehadkan audio ('automated queries'). Bertenang seketika...")
                human_delay(5.0, 8.0)
                reload_btn = bframe.locator("#recaptcha-reload-button").first
                if reload_btn.is_visible(timeout=2000):
                    reload_btn.click(force=True)
                    human_delay(1.5, 3.0)
                continue

            # 5. Tunggu 1-3 saat sebelum muat turun audio MP3
            print("[*] Menunggu 1-3 saat sebelum memuat turun audio...")
            human_delay(1.0, 3.0)

            audio_url = None
            audio_el = bframe.locator(".rc-audiochallenge-tdownload-link, a[href*='payload/audio.mp3'], a[href*='audio']").first
            if audio_el.is_visible(timeout=4000):
                audio_url = audio_el.get_attribute("href")
            else:
                audio_src = bframe.locator("audio#player, #audio-source").first
                if audio_src.count() > 0:
                    audio_url = audio_src.get_attribute("src")

            if audio_url:
                print("[+] Memuat turun audio MP3 dan menukar ke format WAV...")
                temp_dir = tempfile.gettempdir()
                mp3_file = os.path.join(temp_dir, f"cap_{random.randint(1000, 9999)}.mp3")
                wav_file = os.path.join(temp_dir, f"cap_{random.randint(1000, 9999)}.wav")

                try:
                    req = urllib.request.Request(
                        audio_url,
                        headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}
                    )
                    with urllib.request.urlopen(req) as resp, open(mp3_file, "wb") as f_out:
                        f_out.write(resp.read())

                    sound = pydub.AudioSegment.from_mp3(mp3_file)
                    sound.export(wav_file, format="wav")

                    recognizer = speech_recognition.Recognizer()
                    with speech_recognition.AudioFile(wav_file) as src:
                        audio_data = recognizer.record(src)
                        transcribed_text = recognizer.recognize_google(audio_data)  # type: ignore[attr-defined]

                    print(f"[✓] Teks audio berjaya dikesan: '{transcribed_text}'")

                    # 6. Tunggu 1-3 saat lagi sebelum menaip & Verify
                    print("[*] Menunggu 1-3 saat sebelum menaip jawapan audio...")
                    human_delay(1.0, 3.0)

                    resp_input = bframe.locator("#audio-response").first
                    if resp_input.is_visible(timeout=3000):
                        resp_input.fill(transcribed_text)
                        human_delay(0.8, 1.8)
                        bframe.locator("#recaptcha-verify-button").first.click(force=True)
                        human_delay(1.5, 2.5)

                        # 7. Terus snapshot & teliti guna VLM: jika sudah hilang, berhenti serta-merta
                        if _verify_captcha_cleared_with_vlm(page, target_mode, attempt):
                            return True
                finally:
                    if os.path.exists(mp3_file):
                        os.remove(mp3_file)
                    if os.path.exists(wav_file):
                        os.remove(wav_file)
        except Exception as ae:
            print(f"[*] Info percubaan audio: {ae}")

        # Semakan VLM akhir pusingan sebelum memulakan percubaan seterusnya
        if _verify_captcha_cleared_with_vlm(page, target_mode, attempt):
            return True

    return False


# -------------------------------------------------------------
# Alur Pendaftaran Utama Pelayar 1 (Camoufox Stealth + Sesi Redis V6)
# -------------------------------------------------------------
def run_step01_chromium(target_email: str) -> bool:
    """
    Pelayar 1 (Enjin Camoufox Stealth V6):
    - Bersaiz kemas 1280x720, dikunci locale='en-US' supaya bahasa tidak berubah.
    - Pada larian ulangan, memuatkan kuki tersimpan daripada Redis & klik Log Out
      terlebih dahulu sebelum memulakan pendaftaran akaun baharu.
    - Menangani Captcha Gerbang (Lapisan 1).
    - Mencari kotak emel & menangani Captcha Sebelum Taip (Lapisan 2).
    - Menaip emel & menangani Captcha Selepas Taip (Lapisan 3).
    - Klik 'Get Started Free' & memantau Captcha sehingga 'sign-up-thank-you' (Lapisan 4).
    - Jeda 10 saat sebelum menutup pelayar secara bersih.
    """
    print("\n" + "=" * 75)
    print("🌐 [PELAYAR 1: MICROSOFT EDGE STEALTH V8] Memulakan Pendaftaran Awal")
    print(f"👉 Sasaran Emel: {target_email} | Bahasa: {FORCED_BROWSER_LOCALE}")
    print("=" * 75)

    if not EDGE_LINUX_BINARY.exists():
        raise FileNotFoundError(f"Binari Microsoft Edge tidak ditemui: {EDGE_LINUX_BINARY}")

    saved_state = b2_session.load_b2_session_from_redis()
    if saved_state:
        print(f"[✓] [REDIS EDGE] Memuatkan {len(saved_state.get('cookies') or [])} kuki dari {b2_session.REDIS_B2_SESSION_KEY}")
    else:
        print(f"[*] [REDIS EDGE] Tiada kuki tersimpan dalam {b2_session.REDIS_B2_SESSION_KEY} (mula bersih).")

    pw = sync_playwright().start()
    browser = pw.chromium.launch(
        executable_path=str(EDGE_LINUX_BINARY),
        headless=False,
        ignore_default_args=["--enable-automation"],
        args=[
            "--no-sandbox",
            "--disable-blink-features=AutomationControlled",
            "--window-size=1280,720",
            "--window-position=40,40",
            "--lang=en-US",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-sync",
            "--hide-crash-restore-bubble",
            "--disable-save-password-bubble",
        ],
    )
    try:
        context_kwargs = {
            "viewport": {"width": 1280, "height": 720},
            "locale": FORCED_BROWSER_LOCALE,
            "extra_http_headers": {"Accept-Language": "en-US,en;q=0.9"},
        }
        if isinstance(saved_state, dict) and saved_state:
            context_kwargs["storage_state"] = saved_state

        context = browser.new_context(**context_kwargs)
        context.add_init_script(EDGE_STEALTH_INIT_JS)
        b2_session.inject_b2_session_scripts(context, saved_state)
        page = context.new_page()

        try:
            # -------------------------------------------------------------
            # [LAPISAN 0 (V6): SEMAK KUKI LAMA & AUTO LOG OUT SEBELUM DAFTAR]
            # -------------------------------------------------------------
            if saved_state:
                b2_session.ensure_logged_out_before_signup(page, context, human_delay)

            # -------------------------------------------------------------
            # [LAPISAN 1: PINTU MASUK & KESELAMATAN GERBANG]
            # -------------------------------------------------------------
            target_url = "https://www.backblaze.com/sign-up/cloud-storage?referrer=getstarted"
            print(f"[*] Membuka laman pendaftaran: {target_url}")
            page.goto(target_url, wait_until="load", timeout=60000)
            human_delay(2.5, 4.0)

            resolve_cloudflare_turnstile(page)

            page_title = page.title().lower()
            page_html = page.content().lower()
            if "security check" in page_title or "not so fast" in page_html or page.locator("#captcha-form").count() > 0:
                print("[!] Sekatan 'Security Check' dikesan di pintu masuk!")
                solve_captcha_target(page, target_mode="gate")
                print("[*] Memuat semula laman pendaftaran...")
                page.reload(wait_until="load")
                human_delay(1.5, 4.0)

            # Tutup banner cookie sekiranya muncul
            try:
                cookie_btn = page.locator("#onetrust-accept-btn-handler, button:has-text('Accept All Cookies')").first
                if cookie_btn.is_visible(timeout=2000):
                    print("[*] Menutup banner cookie...")
                    cookie_btn.click()
                    human_delay(1.5, 4.5)
            except Exception:
                pass

            # -------------------------------------------------------------
            # [LAPISAN 2: MENGESAN KOTAK EMEL & SEMAKAN CAPTCHA SEBELUM TAIP]
            # -------------------------------------------------------------
            email_locator = None
            target_frame = page
            selectors = [
                'input[type="email"]',
                'input[name="email"]',
                'input[id*="email" i]',
                'input[placeholder*="email" i]'
            ]

            print("[*] Mengesan kotak medan emel...")
            start_search = time.time()
            while time.time() - start_search < 35:
                for frame in page.frames:
                    for sel in selectors:
                        try:
                            loc = frame.locator(sel).first
                            if loc.is_visible():
                                email_locator = loc
                                target_frame = frame
                                break
                        except Exception:
                            continue
                    if email_locator:
                        break
                if email_locator:
                    break
                page.wait_for_timeout(2000)

            if not email_locator:
                raise TimeoutError("Kotak medan emel tidak ditemui pada borang pendaftaran.")

            # Periksa jika captcha sudah aktif sebelum menaip
            if page.locator("#emailRecaptcha").is_visible():
                print("[!] Captcha dikesan aktif sebelum menaip! Menyelesaikan sekarang...")
                solve_captcha_target(page, target_mode="signup")
                human_delay(1.5, 3.5)

            print(f"[✓] Kotak emel ditemui! Menaip sasaran: {target_email}")
            robust_human_type(email_locator, page, target_email)

            # -------------------------------------------------------------
            # [LAPISAN 3: SEMAKAN CAPTCHA SEBELUM MENEKAN BUTANG (PRE-SUBMIT)]
            # -------------------------------------------------------------
            if page.locator("#emailRecaptcha").is_visible():
                print("[!] Captcha muncul sebaik sahaja emel diisi! Menyelesaikan...")
                solve_captcha_target(page, target_mode="signup")
                human_delay(1.5, 3.5)

            # -------------------------------------------------------------
            # [LAPISAN 4: SERAHAN PINTAR + REFRESH PEMULIHAN + PEMANTAU VLM]
            # -------------------------------------------------------------
            def _find_email_box_fresh():
                em_selectors = [
                    'input[type="email"]',
                    'input[name="email"]',
                    'input[id*="email" i]',
                    'input[placeholder*="email" i]',
                ]
                for frm in [page, *page.frames]:
                    for sel in em_selectors:
                        try:
                            loc = frm.locator(sel).first
                            if loc.is_visible(timeout=1000):
                                return loc, frm
                        except Exception:
                            continue
                return None, page

            def _find_submit_button():
                btn_selectors = (
                    'button#form-submit, button:has-text("Get Started Free"), '
                    'input[value="Get Started Free"], button[type="submit"]:has-text("Get Started")'
                )
                for frm in [target_frame, page, *page.frames]:
                    try:
                        cand = frm.locator(btn_selectors).first
                        if cand.is_visible(timeout=1200):
                            return cand
                    except Exception:
                        continue
                return None

            def _click_get_started_smart(attempt_num: int = 1) -> bool:
                btn = _find_submit_button()
                if btn is None:
                    print("[!] Butang 'Get Started Free' tidak kelihatan pada DOM semasa.")
                    return False
                try:
                    btn.scroll_into_view_if_needed(timeout=3000)
                except Exception:
                    pass

                try:
                    if attempt_num == 1:
                        print("[*] Menekan butang 'Get Started Free' (klik standard)...")
                        btn.click(timeout=5000)
                    elif attempt_num == 2:
                        print("[*] Menekan semula butang 'Get Started Free' (klik koordinat tetikus + Enter)...")
                        box = btn.bounding_box()
                        if box:
                            page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
                            time.sleep(0.25)
                            page.mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
                        else:
                            btn.click(force=True, timeout=5000)
                        try:
                            if email_locator is not None:
                                email_locator.press("Enter")
                        except Exception:
                            pass
                    else:
                        print(f"[*] Menekan semula butang 'Get Started Free' (percubaan #{attempt_num} JS + requestSubmit)...")
                        btn.evaluate(
                            "(el) => { el.scrollIntoView({block: 'center'}); el.click(); "
                            "if (el.form && typeof el.form.requestSubmit === 'function') { el.form.requestSubmit(); } }"
                        )
                    return True
                except Exception as click_exc:
                    print(f"[!] Info klik butang 'Get Started Free' (#{attempt_num}): {click_exc}")
                    try:
                        btn.evaluate("(el) => el.click()")
                        return True
                    except Exception:
                        return False

            def _reload_refill_and_submit(reload_num: int) -> bool:
                nonlocal email_locator, target_frame
                print(f"\n[🔄] [REFRESH PEMULIHAN #{reload_num}] Memuat semula halaman pendaftaran untuk segarkan borang & skrip...")
                try:
                    page.goto(target_url, wait_until="load", timeout=45000)
                except Exception:
                    page.reload(wait_until="load", timeout=45000)
                human_delay(2.0, 3.5)

                resolve_cloudflare_turnstile(page, max_retries=1)
                try:
                    c_btn = page.locator("#onetrust-accept-btn-handler, button:has-text('Accept All Cookies')").first
                    if c_btn.is_visible(timeout=1500):
                        c_btn.click()
                        human_delay(0.8, 1.5)
                except Exception:
                    pass

                fresh_em, fresh_frm = _find_email_box_fresh()
                if fresh_em is None:
                    print("[!] Kotak emel belum muncul selepas refresh halaman.")
                    return False
                email_locator = fresh_em
                target_frame = fresh_frm

                if page.locator("#emailRecaptcha").is_visible():
                    solve_captcha_target(page, target_mode="signup")
                    human_delay(1.0, 2.0)

                print(f"[*] Mengisi semula emel selepas refresh: {target_email}")
                robust_human_type(email_locator, page, target_email)
                human_delay(1.0, 2.0)

                if page.locator("#emailRecaptcha").is_visible():
                    solve_captcha_target(page, target_mode="signup")
                    human_delay(1.0, 2.0)

                return _click_get_started_smart(1)

            click_attempts = 1
            reload_attempts = 0
            _click_get_started_smart(click_attempts)
            human_delay(2.5, 4.0)

            print("[*] Memantau proses pendaftaran sehingga tiba di 'sign-up-thank-you' (had 180 saat)...")
            start_watchdog = time.time()
            last_vlm_check_ts = 0.0
            reached_thank_you = False

            while time.time() - start_watchdog < 180:
                curr_url = page.url.lower()
                if "sign-up-thank-you" in curr_url:
                    print(f"[✓] Pendaftaran BERJAYA! Tiba di halaman konfirmasi: {page.url}")
                    reached_thank_you = True
                    break

                # Semak juga melalui teks DOM halaman jika SPA sudah bertukar ke paparan Thank You tanpa ubah URL
                try:
                    body_txt = page.inner_text("body", timeout=1500).lower()
                    if (
                        "thank you for signing up" in body_txt
                        or "we've sent an activation email" in body_txt
                        or "sent an activation email" in body_txt
                    ):
                        print("[✓] [DOM THANK-YOU] Paparan pengesahan pendaftaran dikesan pada kandungan halaman!")
                        reached_thank_you = True
                        break
                except Exception:
                    pass

                # 1. Semak sekiranya #emailRecaptcha muncul selepas submit
                email_recaptcha_el = page.locator("#emailRecaptcha").first
                try:
                    if email_recaptcha_el.is_visible(timeout=1500):
                        print("[!] Captcha borang (#emailRecaptcha) aktif! Menyelesaikan...")
                        solve_captcha_target(page, target_mode="signup")
                        human_delay(1.5, 3.0)
                        click_attempts += 1
                        if _click_get_started_smart(click_attempts):
                            human_delay(1.5, 3.5)
                except Exception:
                    pass

                # 2. Semak jika terlompat ke sekatan Security Check
                if "security check" in page.title().lower() or "not so fast" in page.content().lower():
                    print("[!] Sekatan Security Check dikesan! Menyelesaikan...")
                    solve_captcha_target(page, target_mode="gate")
                    human_delay(1.5, 3.5)

                # 3. Semak Turnstile
                resolve_cloudflare_turnstile(page, max_retries=1)

                # 4. Pengesahan VLM (baca sub-kamus 'data') + Pemulihan Klik / Refresh Halaman
                elapsed_wd = time.time() - start_watchdog
                if elapsed_wd >= 7.0 and (time.time() - last_vlm_check_ts) >= 12.0:
                    last_vlm_check_ts = time.time()
                    vlm_raw: dict = {}
                    try:
                        observer = b2_advisor.get_b2_observer()
                        if observer.enabled:
                            vlm_raw = observer.inspect_email_and_submit_state(page, target_email) or {}
                    except Exception as vlm_exc:
                        print(f"[!] [VLM SUBMIT] Info pemerhati: {vlm_exc}")

                    raw_sub = vlm_raw.get("data")
                    vlm_data: dict = raw_sub if isinstance(raw_sub, dict) else vlm_raw
                    p_state = str(vlm_data.get("page_state") or "").upper()
                    btn_still_there = _find_submit_button() is not None

                    # Sahkan Thank You hanya jika URL berubah ATAU butang daftar sudah hilang dari DOM
                    if (vlm_data.get("thank_you_reached") or p_state == "SIGNUP_THANK_YOU_REACHED") and (
                        "sign-up-thank-you" in page.url.lower() or not btn_still_there
                    ):
                        print("[✓] [VLM SUBMIT] VLM + DOM mengesahkan paparan 'Thank You' sudah muncul!")
                        reached_thank_you = True
                        break

                    if vlm_data.get("captcha_blocking") or p_state == "CAPTCHA_BLOCKING_SUBMIT":
                        print("[!] [VLM SUBMIT] Captcha dikesan menghalang serahan! Menyelesaikan...")
                        solve_captcha_target(page, target_mode="signup")
                        human_delay(1.5, 3.0)
                        click_attempts += 1
                        _click_get_started_smart(click_attempts)
                        human_delay(1.5, 3.5)
                        continue

                    if vlm_data.get("validation_error_visible") or p_state == "EMAIL_VALIDATION_ERROR":
                        print("[!] [VLM SUBMIT] Ralat pengesahan emel dikesan! Menaip semula emel & klik...")
                        try:
                            robust_human_type(email_locator, page, target_email)
                            human_delay(1.0, 2.0)
                        except Exception:
                            pass
                        click_attempts += 1
                        _click_get_started_smart(click_attempts)
                        human_delay(1.5, 3.5)
                        continue

                    if btn_still_there and "sign-up" in page.url.lower():
                        # Jika sudah 2x klik gagal berganjak, muat semula (refresh) halaman + masuk emel + klik!
                        if click_attempts >= 2 and reload_attempts < 3:
                            reload_attempts += 1
                            click_attempts = 1
                            _reload_refill_and_submit(reload_attempts)
                            human_delay(2.0, 3.5)
                        else:
                            print(
                                f"[!] [PEMULIHAN KLIK V8] Borang masih terbuka pada {int(elapsed_wd)}s "
                                f"(vlm_state={p_state or 'FORM_OPEN'}). Mengesahkan input & klik semula..."
                            )
                            try:
                                curr_val = str(email_locator.input_value(timeout=1500) or "").strip()
                                if curr_val.lower() != target_email.lower():
                                    print("[*] Medan emel kosong/berubah — mengisi semula sasaran emel...")
                                    robust_human_type(email_locator, page, target_email)
                                    human_delay(0.8, 1.5)
                            except Exception:
                                pass
                            click_attempts += 1
                            _click_get_started_smart(click_attempts)
                            human_delay(2.0, 3.5)

                page.wait_for_timeout(2500)

            if not reached_thank_you:
                raise TimeoutError("Pendaftaran gagal tiba di laman 'sign-up-thank-you' dalam tempoh 180 saat.")

            # -------------------------------------------------------------
            # [LAPISAN 5: BUKA GOOGLE.COM, SIMPAN KUKI BERSIH KE REDIS & JEDA 10 SAAT]
            # -------------------------------------------------------------
            print("\n[*] [NAVIGASI BERSIH] Membuka https://www.google.com/ sebelum kemas kini kuki Redis...")
            try:
                page.goto("https://www.google.com/", wait_until="domcontentloaded", timeout=30000)
                human_delay(1.2, 2.5)
            except Exception as nav_exc:
                print(f"[!] [NAVIGASI BERSIH] Info buka Google: {nav_exc}")

            print("[*] [REDIS EDGE] Mengeksport, menyemak kesihatan & menggabungkan kuki ke Redis...")
            try:
                fresh_state = b2_session.export_b2_browser_state(context, page)
                kept_cookies = [
                    c for c in (fresh_state.get("cookies") or [])
                    if isinstance(c, dict) and "backblaze.com" not in str(c.get("domain") or "").lower()
                ]
                new_google = [
                    c for c in kept_cookies
                    if "google." in str(c.get("domain") or "").lower()
                ]
                orig_cookies = (saved_state.get("cookies") or []) if isinstance(saved_state, dict) else []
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
                    fresh_state["cookies"] = kept_cookies
                    fresh_state["origins"] = [
                        o for o in (fresh_state.get("origins") or [])
                        if isinstance(o, dict) and "backblaze.com" not in str(o.get("origin") or "").lower()
                    ]
                    merged_state = b2_session.merge_storage_states(saved_state, fresh_state) or fresh_state
                    merged_cookies = [
                        c for c in (merged_state.get("cookies") or [])
                        if isinstance(c, dict) and "backblaze.com" not in str(c.get("domain") or "").lower()
                    ]
                    merged_state["cookies"] = merged_cookies
                    merged_state["cookie_domains"] = sorted({str(c.get("domain") or "") for c in merged_cookies if c.get("domain")})
                    merged_state["cookie_names"] = sorted({str(c.get("name") or "") for c in merged_cookies if c.get("name")})
                    save_res = b2_session.save_b2_session_to_redis(
                        merged_state,
                        account_email=target_email,
                        stage_label="EDGE_STEP01_MERGED_CLEAN",
                    )
                    print(
                        f"[✓] [REDIS EDGE] ok={save_res.get('ok')} | "
                        f"{save_res.get('cookies_count')} kuki digabung (Google={len(new_google)}) "
                        f"-> {save_res.get('redis_key')}"
                    )
                else:
                    print(
                        f"[!] [REDIS EDGE] Kuki baharu tidak melepasi semakan kesihatan "
                        f"(Google={len(new_google)}/{len(orig_google)}, auth_intact={auth_intact}) — "
                        f"simpanan Redis sedia ada dikekalkan."
                    )
            except Exception as save_exc:
                print(f"[!] [REDIS EDGE] Gagal kemas kini sesi: {save_exc}")

            print("\n" + "=" * 65)
            print("⏳ [SELESAI] Halaman thank-you dicapai! Menunggu 10 saat sebelum menutup pelayar...")
            print("=" * 65)
            for s in range(10, 0, -1):
                print(f"   Pelayar Edge Sesi 1 akan ditutup dalam masa {s} saat...", end="\r")
                time.sleep(1)
            print("\n[✓] Jeda 10 saat selesai. Menutup Pelayar Edge Sesi 1 secara bersih.\n")
            return True

        finally:
            try:
                page.close()
                context.close()
            except Exception:
                pass
    finally:
        try:
            browser.close()
        except Exception:
            pass
        try:
            pw.stop()
        except Exception:
            pass


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="B2 V8 Step 01: Edge Stealth Signup + Redis Session")
    parser.add_argument("--dry-run", action="store_true", help="Semak keserasian modul & sesi Redis tanpa buka pelayar.")
    parser.add_argument("--email", type=str, default="test@example.com", help="Emel ujian jika dijalankan terus.")
    args = parser.parse_args()

    if args.dry_run:
        st = b2_session.load_b2_session_from_redis()
        print(json.dumps({
            "ok": True,
            "module": "X02_b2_step01_chromium_v8",
            "mode": "DRY_RUN",
            "storage_mode": "REDIS_ONLY",
            "browser_engine": "microsoft-edge",
            "edge_binary_exists": EDGE_LINUX_BINARY.exists(),
            "forced_locale": FORCED_BROWSER_LOCALE,
            "redis_key": b2_session.REDIS_B2_SESSION_KEY,
            "saved_session_exists": bool(st),
            "saved_cookies_count": len(st.get("cookies") or []) if isinstance(st, dict) else 0,
        }, indent=2, ensure_ascii=False))
    else:
        run_step01_chromium(args.email)

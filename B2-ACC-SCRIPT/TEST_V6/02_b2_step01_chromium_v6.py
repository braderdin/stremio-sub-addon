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

# Enjin Pelayar Stealth Camoufox
from camoufox.sync_api import Camoufox

# -------------------------------------------------------------
# Penyelarasan Jalur Direktori (sys.path)
# -------------------------------------------------------------
CURRENT_DIR = Path(__file__).resolve().parent           # .../B2-ACC-SCRIPT/TEST_V6
PARENT_DIR = CURRENT_DIR.parent                         # .../B2-ACC-SCRIPT
ROOT_DIR = PARENT_DIR.parent                            # .../stremio-sub-addon
TEST_DIR = PARENT_DIR / "TEST"

for p in [str(CURRENT_DIR), str(PARENT_DIR), str(ROOT_DIR), str(TEST_DIR)]:
    if p not in sys.path:
        sys.path.insert(0, p)

# Pengurus Sesi Redis & Bahasa en-US (V6)
b2_session = importlib.import_module("b2_redis_session_v6")
FORCED_BROWSER_LOCALE = b2_session.FORCED_BROWSER_LOCALE


# -------------------------------------------------------------
# Ritme Manusiawi, Gerakan Tetikus & Pengendalian Input Emel Presisi
# -------------------------------------------------------------
_QWERTY_NEIGHBORS = {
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


def bezier_mouse_move(page, target_x: float, target_y: float) -> None:
    """Menggerakkan tetikus mengikut lengkung Cubic Bezier dengan kelajuan organik (bukan garis lurus)."""
    try:
        vp = page.viewport_size or {"width": 1366, "height": 768}
        start_x = random.uniform(120, max(300, float(vp.get("width", 1366)) - 120))
        start_y = random.uniform(120, max(250, float(vp.get("height", 768)) - 120))
        c1_x = start_x + (target_x - start_x) * random.uniform(0.2, 0.45) + random.uniform(-90, 90)
        c1_y = start_y + (target_y - start_y) * random.uniform(0.1, 0.4) + random.uniform(-70, 70)
        c2_x = start_x + (target_x - start_x) * random.uniform(0.55, 0.85) + random.uniform(-55, 55)
        c2_y = start_y + (target_y - start_y) * random.uniform(0.6, 0.9) + random.uniform(-45, 45)

        steps = random.randint(18, 30)
        for i in range(1, steps + 1):
            t = i / float(steps)
            # Ease-in-out supaya perlahan ketika mula & ketika menghampiri sasaran
            eased = t * t * (3.0 - 2.0 * t)
            inv = 1.0 - eased
            bx = (inv ** 3) * start_x + 3 * (inv ** 2) * eased * c1_x + 3 * inv * (eased ** 2) * c2_x + (eased ** 3) * target_x
            by = (inv ** 3) * start_y + 3 * (inv ** 2) * eased * c1_y + 3 * inv * (eased ** 2) * c2_y + (eased ** 3) * target_y
            if i < steps:
                bx += random.uniform(-1.5, 1.5)
                by += random.uniform(-1.5, 1.5)
            page.mouse.move(bx, by)
            time.sleep(random.uniform(0.008, 0.024))
    except Exception:
        pass


def human_mouse_move_and_click(page, locator, pause_before=(3.0, 6.0)) -> bool:
    """Menggerakkan kursor tetikus secara lengkung Cubic Bezier ke elemen sasaran sebelum mengklik."""
    try:
        locator.scroll_into_view_if_needed()
    except Exception:
        pass

    try:
        box = locator.bounding_box()
        if box and box.get("width", 0) > 0 and box.get("height", 0) > 0:
            tx = box["x"] + box["width"] * random.uniform(0.30, 0.70)
            ty = box["y"] + box["height"] * random.uniform(0.30, 0.70)
            bezier_mouse_move(page, tx, ty)
            human_delay(*pause_before)
            page.mouse.click(tx, ty, delay=random.randint(85, 175))
            return True
    except Exception:
        pass

    try:
        human_delay(*pause_before)
        locator.click(delay=random.randint(85, 175))
        return True
    except Exception:
        return False


def _type_with_natural_typos(locator, text: str) -> None:
    """Menaip aksara demi aksara dengan simulasi tersalah taip kecil dan pembetulan Backspace."""
    eligible_positions = [i for i, ch in enumerate(text) if ch.lower() in _QWERTY_NEIGHBORS and 1 <= i < len(text) - 1]
    typo_count = 2 if len(eligible_positions) >= 10 else (1 if eligible_positions else 0)
    typo_indices = set(random.sample(eligible_positions, typo_count)) if typo_count > 0 else set()

    for idx, ch in enumerate(text):
        if idx in typo_indices:
            wrong_pool = _QWERTY_NEIGHBORS[ch.lower()]
            wrong_ch = random.choice(wrong_pool)
            if ch.isupper():
                wrong_ch = wrong_ch.upper()
            locator.type(wrong_ch, delay=random.randint(110, 210))
            time.sleep(random.uniform(0.45, 0.95))
            locator.press("Backspace")
            time.sleep(random.uniform(0.25, 0.55))

        locator.type(ch, delay=random.randint(115, 230))
        if random.random() < 0.14:
            time.sleep(random.uniform(0.35, 0.85))


def robust_human_type(locator, page, text: str):
    """
    Menaip emel mengikut ritme manusiawi (gerakan tetikus + silap taip & betulkan)
    serta mencetuskan acara DOM penuh bagi menghapuskan ralat merah.
    """
    human_mouse_move_and_click(page, locator, pause_before=(3.0, 6.0))

    # Kosongkan medan input terlebih dahulu
    locator.fill("")
    time.sleep(random.uniform(0.6, 1.2))

    # Taip satu persatu aksara dengan simulasi tersalah taip & pembetulan Backspace
    _type_with_natural_typos(locator, text)
    human_delay(3.0, 6.0)

    # Semak sekiranya ada aksara tertinggal
    if locator.input_value() != text:
        print(f"[!] Emel tidak lengkap. Mengisi semula nilai tepat: {text}")
        locator.fill("")
        time.sleep(0.5)
        locator.press_sequentially(text, delay=random.randint(120, 210))
        human_delay(3.0, 6.0)

    # Cetuskan event agar validasi borang React Backblaze mengiktiraf emel
    try:
        locator.dispatch_event("input")
        locator.dispatch_event("change")
        locator.press("Tab")
    except Exception:
        pass
    human_delay(3.0, 6.0)

    # Semak jika amaran merah masih wujud
    err_notice = page.locator("text=/Please enter a valid email address/i").first
    try:
        if err_notice.is_visible(timeout=1000):
            print("[!] Ralat merah dikesan. Memaksa pengemaskinian status borang...")
            locator.fill(text)
            locator.dispatch_event("input")
            locator.dispatch_event("change")
            locator.press("Tab")
            human_delay(3.0, 6.0)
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
# Enjin Automatik Pengecaman Suara & Fallback Captcha V2
# -------------------------------------------------------------
def _is_bframe_challenge_open(bframe) -> bool:
    """Menyemak sama ada tetingkap cabaran gambar/audio sedang terbuka supaya tidak ter-reset."""
    if bframe is None:
        return False
    try:
        return bool(
            bframe.evaluate(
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
        )
    except Exception:
        return False


def _pretend_click_image_tiles(page, bframe) -> None:
    """
    Ritme manusia: tunggu 2-3 saat selepas cabaran gambar muncul, kemudian
    buat-buat klik 2-3 petak gambar secara rawak TANPA menekan Verify.
    """
    try:
        tiles = bframe.locator("td.rc-imageselect-tile")
        total_tiles = tiles.count()
        if total_tiles <= 0:
            return
        human_delay(2.0, 3.0)
        pick_cnt = min(total_tiles, random.randint(2, 3))
        chosen = random.sample(range(total_tiles), pick_cnt)
        print(f"[*] Buat-buat klik {pick_cnt} petak gambar dahulu (tanpa submit)...")
        for idx in chosen:
            tile_loc = tiles.nth(idx)
            if tile_loc.is_visible(timeout=1200):
                human_mouse_move_and_click(page, tile_loc, pause_before=(0.5, 1.1))
                time.sleep(random.uniform(0.4, 0.9))
    except Exception as exc:
        print(f"[*] Info buat-buat klik gambar: {exc!r}")


def _solve_single_captcha_layer(page, target_mode: str, layer_num: int) -> bool:
    """Menyelesaikan satu lapisan pop-up Captcha mengikut urutan ritme tepat pengguna."""
    anchor_frame = None
    bframe = None
    for frame in page.frames:
        f_url = frame.url.lower()
        if "recaptcha" in f_url and "anchor" in f_url and "size=invisible" not in f_url:
            if target_mode == "signup" and "sa=signup" in f_url:
                anchor_frame = frame
            elif target_mode == "gate" and ("sa=login" in f_url or "sa=signup" not in f_url):
                anchor_frame = frame
        elif "recaptcha" in f_url and "bframe" in f_url:
            bframe = frame

    if not anchor_frame:
        for frame in page.frames:
            f_url = frame.url.lower()
            if "recaptcha" in f_url and "anchor" in f_url and "size=invisible" not in f_url:
                anchor_frame = frame
                break

    bframe_already_open = _is_bframe_challenge_open(bframe)

    # 1. Klik kotak semak anchor hanya jika pop-up cabaran belum terbuka
    if anchor_frame and not bframe_already_open:
        try:
            chk = anchor_frame.locator("#recaptcha-anchor, .recaptcha-checkbox").first
            if chk.is_visible(timeout=3000):
                if chk.get_attribute("aria-checked") != "true":
                    print(f"[*] [Lapisan {layer_num}] Mengklik kotak semak Captcha ({target_mode})...")
                    human_mouse_move_and_click(page, chk, pause_before=(1.5, 2.8))
                    human_delay(2.0, 3.0)

                if chk.get_attribute("aria-checked") == "true":
                    token = get_recaptcha_token(page)
                    if token:
                        apply_recaptcha_token_to_page(page, token)
                    return True
        except Exception:
            pass

    token = get_recaptcha_token(page)
    if token:
        apply_recaptcha_token_to_page(page, token)
        return True

    # 2. Tunggu bframe pop-up muncul
    if not bframe:
        for _ in range(8):
            for frame in page.frames:
                f_url = frame.url.lower()
                if "recaptcha" in f_url and "bframe" in f_url:
                    bframe = frame
                    break
            if bframe:
                break
            page.wait_for_timeout(1500)

    if not bframe:
        return False

    # 3. Jika mod gambar sedang terpapar: tunggu 2-3s, buat-buat klik 2-3 gambar tanpa submit,
    #    kemudian tunggu 2-4s baru klik ikon fon kepala (audio)
    resp_input = bframe.locator("#audio-response").first
    audio_ready = False
    try:
        audio_ready = resp_input.is_visible(timeout=1000)
    except Exception:
        audio_ready = False

    if not audio_ready:
        if bframe.locator("#rc-imageselect, td.rc-imageselect-tile").count() > 0:
            _pretend_click_image_tiles(page, bframe)

        print(f"[*] [Lapisan {layer_num}] Menunggu 2-4 saat sebelum klik ikon telinga (audio)...")
        human_delay(2.0, 4.0)
        audio_btn = bframe.locator("#recaptcha-audio-button").first
        if audio_btn.is_visible(timeout=5000):
            print(f"[*] [Lapisan {layer_num}] Mengklik ikon telinga reCAPTCHA...")
            human_mouse_move_and_click(page, audio_btn, pause_before=(0.6, 1.2))
        else:
            return False

    # Semak sekatan automated queries (bertenang 8-14s, jangan spam klik reload)
    try:
        dos_err = bframe.locator(".rc-doscaptcha-header, .rc-audiochallenge-error-message").first
        if dos_err.is_visible(timeout=2000):
            cooldown_s = random.uniform(8.0, 14.0)
            print(f"[!] Google mengehadkan audio sementara — bertenang {cooldown_s:.1f}s dengan gerakan semula jadi...")
            bezier_mouse_move(page, random.uniform(250, 950), random.uniform(200, 620))
            time.sleep(cooldown_s)
            reload_btn = bframe.locator("#recaptcha-reload-button").first
            if reload_btn.is_visible(timeout=2500):
                human_mouse_move_and_click(page, reload_btn, pause_before=(2.0, 3.5))
            return False
    except Exception:
        pass

    # 4. Tunggu 3-5 saat sebelum muat turun audio
    print(f"[*] [Lapisan {layer_num}] Menunggu 3-5 saat sebelum muat turun audio...")
    human_delay(3.0, 5.0)

    audio_url = None
    try:
        extracted_url = bframe.evaluate(
            """() => {
                const dl = document.querySelector('.rc-audiochallenge-tdownload-link');
                if (dl && dl.href) return dl.href;
                const srcEl = document.querySelector('#audio-source, audio#player, audio');
                if (srcEl && (srcEl.src || srcEl.currentSrc)) return srcEl.src || srcEl.currentSrc;
                return '';
            }"""
        )
        if extracted_url and str(extracted_url).startswith("http"):
            audio_url = str(extracted_url)
    except Exception:
        audio_url = None

    if not audio_url:
        print("[!] URL audio MP3 tidak ditemui dalam bframe.")
        return False

    print(f"[+] [Lapisan {layer_num}] Memuat turun audio MP3 dan menukar ke WAV...")
    temp_dir = tempfile.gettempdir()
    mp3_file = os.path.join(temp_dir, f"cap_{random.randint(1000, 9999)}.mp3")
    wav_file = os.path.join(temp_dir, f"cap_{random.randint(1000, 9999)}.wav")

    try:
        audio_bytes = None
        try:
            api_resp = page.request.get(audio_url, timeout=20000)
            if api_resp.ok:
                audio_bytes = api_resp.body()
        except Exception:
            audio_bytes = None

        if not audio_bytes:
            req = urllib.request.Request(
                audio_url,
                headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:128.0) Gecko/20100101 Firefox/128.0"}
            )
            with urllib.request.urlopen(req, timeout=20) as resp:
                audio_bytes = resp.read()

        with open(mp3_file, "wb") as f_out:
            f_out.write(audio_bytes)

        try:
            import imageio_ffmpeg
            ff_exe = imageio_ffmpeg.get_ffmpeg_exe()
            if ff_exe:
                pydub.AudioSegment.converter = ff_exe
        except Exception:
            pass

        sound = pydub.AudioSegment.from_mp3(mp3_file)
        sound.export(wav_file, format="wav")

        recognizer = speech_recognition.Recognizer()
        with speech_recognition.AudioFile(wav_file) as src:
            audio_data = recognizer.record(src)
            transcribed_text = recognizer.recognize_google(audio_data)

        print(f"[✓] [Lapisan {layer_num}] Teks audio didengar: '{transcribed_text}'")

        # 5. Tunggu 2-4 saat baru taip apa yang didengar & klik Verify
        print(f"[*] [Lapisan {layer_num}] Menunggu 2-4 saat sebelum menaip jawapan audio...")
        human_delay(2.0, 4.0)

        resp_input = bframe.locator("#audio-response").first
        if resp_input.is_visible(timeout=3000):
            human_mouse_move_and_click(page, resp_input, pause_before=(0.5, 1.0))
            resp_input.fill("")
            _type_with_natural_typos(resp_input, transcribed_text)
            human_delay(1.5, 2.8)
            verify_btn = bframe.locator("#recaptcha-verify-button").first
            human_mouse_move_and_click(page, verify_btn, pause_before=(0.6, 1.3))
            human_delay(2.5, 4.0)
            return True
    except Exception as ae:
        print(f"[*] Info percubaan audio [Lapisan {layer_num}]: {ae!r}")
        try:
            reload_btn = bframe.locator("#recaptcha-reload-button").first
            if reload_btn.is_visible(timeout=2000):
                human_mouse_move_and_click(page, reload_btn, pause_before=(1.0, 2.0))
        except Exception:
            pass
    finally:
        if os.path.exists(mp3_file):
            os.remove(mp3_file)
        if os.path.exists(wav_file):
            os.remove(wav_file)

    return False


def solve_captcha_target(page, target_mode: str = "signup", max_attempts: int = 5) -> bool:
    """
    Penyelesai Khusus dengan Fallback Pop-Up Captcha Berbilang Lapisan (Maksimum 5 Lapisan):
    - Menyelesaikan lapisan semasa mengikut urutan manusiawi.
    - Menyemak sama ada pop-up Captcha baharu muncul selepas Verify dan menyambung sehingga max 5 lapisan.
    """
    max_layers = max(5, int(max_attempts))
    print(f"[*] [PENYELESAI CAPTCHA] Mod: {target_mode.upper()} (Fallback sehingga {max_layers} lapisan)...")

    for layer in range(1, max_layers + 1):
        print(f"[*] --- Memproses Lapisan Captcha #{layer}/{max_layers} ---")
        _solve_single_captcha_layer(page, target_mode=target_mode, layer_num=layer)

        # Semak token pengesahan selepas lapisan selesai
        token = get_recaptcha_token(page)
        bframe_still_open = False
        for frame in page.frames:
            f_url = frame.url.lower()
            if "recaptcha" in f_url and "bframe" in f_url and _is_bframe_challenge_open(frame):
                bframe_still_open = True
                break

        if token and not bframe_still_open:
            print(f"[✓] Captcha berjaya diselesaikan pada Lapisan #{layer} (tiada pop-up susulan)!")
            apply_recaptcha_token_to_page(page, token)
            return True

        if bframe_still_open:
            print(f"[!] Pop-up Captcha susulan dikesan selepas Lapisan #{layer}! Meneruskan ke lapisan seterusnya...")
            human_delay(2.0, 3.0)

    token = get_recaptcha_token(page)
    if token:
        apply_recaptcha_token_to_page(page, token)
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
    print("🦊 [PELAYAR 1: CAMOUFOX STEALTH V6] Memulakan Pendaftaran Awal")
    print(f"👉 Sasaran Emel: {target_email} | Bahasa: {FORCED_BROWSER_LOCALE}")
    print("=" * 75)

    saved_state = b2_session.load_b2_session_from_redis()

    with Camoufox(
        headless=False,
        os="windows",
        geoip=True,
        locale=FORCED_BROWSER_LOCALE,
        humanize=True,
        block_webrtc=True,
        i_know_what_im_doing=True,
    ) as browser:
        context_kwargs = {
            "locale": FORCED_BROWSER_LOCALE,
            "extra_http_headers": {"Accept-Language": "en-US,en;q=0.9"},
        }
        if saved_state:
            context_kwargs["storage_state"] = saved_state

        context = browser.new_context(**context_kwargs)
        b2_session.inject_b2_session_scripts(context, saved_state)
        page = context.new_page()

        try:
            # -------------------------------------------------------------
            # [LAPISAN 0 (V6): SEMAK KUKI LAMA, WARM-UP & AUTO LOG OUT]
            # -------------------------------------------------------------
            if saved_state:
                b2_session.ensure_logged_out_before_signup(page, context, human_delay)
                b2_session.warmup_session_naturally(page, human_delay)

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
            # [LAPISAN 4: SERAHAN & GELUNG PEMANTAU SEHINGGA THANK-YOU]
            # -------------------------------------------------------------
            submit_btn = target_frame.locator('button:has-text("Get Started Free"), input[value="Get Started Free"], button#form-submit').first
            if not submit_btn.is_visible():
                submit_btn = page.locator('button:has-text("Get Started Free"), input[value="Get Started Free"]').first

            print("[*] Menggerakkan tetikus & menekan butang 'Get Started Free'...")
            human_mouse_move_and_click(page, submit_btn, pause_before=(3.0, 6.0))
            human_delay(3.0, 6.0)

            print("[*] Memantau proses pendaftaran sehingga tiba di 'sign-up-thank-you' (had 180 saat)...")
            start_watchdog = time.time()
            reached_thank_you = False

            while time.time() - start_watchdog < 180:
                curr_url = page.url.lower()
                if "sign-up-thank-you" in curr_url:
                    print(f"[✓] Pendaftaran BERJAYA! Tiba di halaman konfirmasi: {page.url}")
                    reached_thank_you = True
                    break

                # 1. Semak sekiranya #emailRecaptcha muncul selepas submit
                email_recaptcha_el = page.locator("#emailRecaptcha").first
                try:
                    if email_recaptcha_el.is_visible(timeout=2000):
                        print("[!] Captcha borang (#emailRecaptcha) aktif! Menyelesaikan...")
                        solve_captcha_target(page, target_mode="signup")
                        human_delay(1.5, 3.5)

                        # Tekan butang submit semula jika butang aktif kembali
                        for frame in page.frames:
                            sub = frame.locator('button#form-submit, button:has-text("Get Started Free")').first
                            if sub.is_visible(timeout=2000):
                                print("[*] Menekan semula butang 'Get Started Free' selepas token dihantar...")
                                sub.click()
                                human_delay(1.5, 4.0)
                                break
                except Exception:
                    pass

                # 2. Semak jika terlompat ke sekatan Security Check
                if "security check" in page.title().lower() or "not so fast" in page.content().lower():
                    print("[!] Sekatan Security Check dikesan! Menyelesaikan...")
                    solve_captcha_target(page, target_mode="gate")
                    human_delay(1.5, 4.0)

                # 3. Semak Turnstile
                resolve_cloudflare_turnstile(page, max_retries=1)

                page.wait_for_timeout(3000)

            if not reached_thank_you:
                raise TimeoutError("Pendaftaran gagal tiba di laman 'sign-up-thank-you' dalam tempoh 180 saat.")

            # -------------------------------------------------------------
            # [LAPISAN 5: JEDA 10 SAAT SEBELUM TUTUP PELAYAR]
            # -------------------------------------------------------------
            print("\n" + "=" * 65)
            print("⏳ [SELESAI] Halaman thank-you dicapai! Menunggu 10 saat sebelum menutup pelayar...")
            print("=" * 65)
            for s in range(10, 0, -1):
                print(f"   Pelayar Camoufox akan ditutup dalam masa {s} saat...", end="\r")
                time.sleep(1)
            print("\n[✓] Jeda 10 saat selesai. Menutup Pelayar 1 secara bersih.\n")
            return True

        finally:
            try:
                page.close()
                context.close()
            except Exception:
                pass


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="B2 V6 Step 01: Camoufox Signup + Redis Session")
    parser.add_argument("--dry-run", action="store_true", help="Semak keserasian modul & sesi Redis tanpa buka pelayar.")
    parser.add_argument("--email", type=str, default="test@example.com", help="Emel ujian jika dijalankan terus.")
    args = parser.parse_args()

    if args.dry_run:
        st = b2_session.load_b2_session_from_redis()
        print(json.dumps({
            "ok": True,
            "module": "02_b2_step01_chromium_v6",
            "mode": "DRY_RUN",
            "forced_locale": FORCED_BROWSER_LOCALE,
            "redis_key": b2_session.REDIS_B2_SESSION_KEY,
            "saved_session_exists": bool(st),
            "saved_cookies_count": len(st.get("cookies") or []) if isinstance(st, dict) else 0,
        }, indent=2, ensure_ascii=False))
    else:
        run_step01_chromium(args.email)

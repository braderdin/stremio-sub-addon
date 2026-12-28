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



            page_title = page.title().lower()
            page_html = page.content().lower()
            if "security check" in page_title or "not so fast" in page_html or page.locator("#captcha-form").count() > 0:
                print("[!] Sekatan 'Security Check' dikesan di pintu masuk!")
                solve_captcha_target(page, target_mode="gate")
                print("[*] Memuat semula laman pendaftaran...")
                page.reload(wait_until="load")
                human_delay(1.5, 4.0)




            # Periksa jika captcha sudah aktif sebelum menaip
            if page.locator("#emailRecaptcha").is_visible():
                print("[!] Captcha dikesan aktif sebelum menaip! Menyelesaikan sekarang...")
                solve_captcha_target(page, target_mode="signup")
                human_delay(1.5, 3.5)



            # -------------------------------------------------------------
            # [LAPISAN 3: SEMAKAN CAPTCHA SEBELUM MENEKAN BUTANG (PRE-SUBMIT)]
            # -------------------------------------------------------------
            if page.locator("#emailRecaptcha").is_visible():
                print("[!] Captcha muncul sebaik sahaja emel diisi! Menyelesaikan...")
                solve_captcha_target(page, target_mode="signup")
                human_delay(1.5, 3.5)



                # 1. Semak sekiranya #emailRecaptcha muncul selepas submit
                email_recaptcha_el = page.locator("#emailRecaptcha").first
                try:
                    if email_recaptcha_el.is_visible(timeout=2000):
                        print("[!] Captcha borang (#emailRecaptcha) aktif! Menyelesaikan...")
                        solve_captcha_target(page, target_mode="signup")
                        human_delay(1.5, 3.5)


                # 2. Semak jika terlompat ke sekatan Security Check
                if "security check" in page.title().lower() or "not so fast" in page.content().lower():
                    print("[!] Sekatan Security Check dikesan! Menyelesaikan...")
                    solve_captcha_target(page, target_mode="gate")
                    human_delay(1.5, 4.0)

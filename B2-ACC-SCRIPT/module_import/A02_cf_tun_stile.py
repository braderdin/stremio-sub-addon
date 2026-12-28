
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

                    page, target_email, email_handler, human_delay, human_type, resolve_cloudflare_turnstile
                    page, activation_link, B2_PASSWORD, human_delay, human_type, resolve_cloudflare_turnstile
                    page, target_email, B2_PASSWORD, email_handler, human_delay, human_type, resolve_cloudflare_turnstile
                    
            resolve_cloudflare_turnstile(page)


                # 3. Semak Turnstile
                resolve_cloudflare_turnstile(page, max_retries=1)
                    

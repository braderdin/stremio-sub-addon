import os
import sys
import json
import time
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

# Import modul konfigurasi asal, pengurus sesi Redis & modul pekerja Camoufox V6
b2_config = importlib.import_module("00_b2_config")
b2_session = importlib.import_module("X08_redis_session_a1")
camoufox_seed = importlib.import_module("X12_camoufox_cookie_seed_a1")
browser_worker_v6 = importlib.import_module("X01_b2_browser_worker_a1")

# Import modul tugas kecil Pelayar 1 V6 (Camoufox + Sesi Redis + en-US)
step01_chromium = importlib.import_module("X02_b2_step01_chromium_a1")
# Import Turnstile resolver
resolve_cloudflare_turnstile = step01_chromium.resolve_cloudflare_turnstile


def sync_env_file(output_path: Path, all_accounts_dict: dict):
    """Menulis fail .env yang tersusun bagi semua akaun yang berjaya disiapkan."""
    env_file = output_path / "b2_accounts.env"
    lines = []

    # Susun mengikut nombor indeks akaun
    sorted_accs = sorted(all_accounts_dict.values(), key=lambda x: x.get("index", 0))

    for item in sorted_accs:
        acc_num = item.get("acc_num", str(item.get("index", "")))
        lines.append(f"# Account {acc_num} (0GB - 9.5GB)")
        lines.append(f"# {item.get('B2_BUCKET_NAME')}")
        lines.append(f"# {item.get('B2_KEY_NAME')}")
        lines.append(f"B2_ACC{acc_num}_KEY_ID={item.get('B2_KEY_ID')}")
        lines.append(f"B2_ACC{acc_num}_APP_KEY={item.get('B2_APP_KEY')}")
        lines.append(f"B2_ACC{acc_num}_BUCKET_NAME={item.get('B2_BUCKET_NAME')}")
        lines.append(f"B2_ACC{acc_num}_BUCKET_ID={item.get('B2_BUCKET_ID')}")
        lines.append(f"B2_ACC{acc_num}_S3_API_ENDPOINT={item.get('B2_S3_API_ENDPOINT')}")
        lines.append(f"B2_ACC{acc_num}_KEY_NAME={item.get('B2_KEY_NAME')}\n")

    with open(env_file, "w", encoding="utf-8") as ef:
        ef.write("\n".join(lines))
    print(f"[+] Fail persekitaran dikemas kini: {env_file}")


def main():
    total_accounts = len(b2_config.ACCOUNTS_QUEUE)
    output_path = b2_config.OUTPUT_DIR
    output_path.mkdir(parents=True, exist_ok=True)
    consolidated_file = output_path / "b2_all_accounts.json"

    all_accounts_map = {}
    if consolidated_file.exists():
        try:
            with open(consolidated_file, "r", encoding="utf-8") as f:
                existing_data = json.load(f)
                if isinstance(existing_data, list):
                    for entry in existing_data:
                        all_accounts_map[entry.get("acc_num")] = entry
                elif isinstance(existing_data, dict):
                    all_accounts_map = existing_data
        except Exception as e:
            print(f"[!] Maklumat bacaan fail JSON sedia ada: {e}")

    print(f"\n=======================================================")
    print(f"⭐ [SUITE V6 HYBRID] Memulakan Automasi bagi {total_accounts} Akaun (Redis + en-US)")
    print(f"=======================================================\n")

    for acc in b2_config.ACCOUNTS_QUEUE:
        idx = acc["index"]
        acc_num = acc["acc_num"]
        email = acc["email"]
        single_file = output_path / f"b2_account_{acc_num}.json"

        print(f"\n" + "=" * 60)
        print(f" Giliran Akaun [{idx}/{total_accounts}]: {email} (Akaun {acc_num})")
        print("=" * 60)

        # Semak jika akaun ini sudah pernah siap sepenuhnya
        if single_file.exists():
            try:
                with open(single_file, "r", encoding="utf-8") as sf:
                    existing_acc = json.load(sf)
                    if existing_acc.get("B2_KEY_ID") and existing_acc.get("B2_APP_KEY"):
                        print(f"[✓] Akaun {acc_num} dikesan telah selesai sebelum ini. Melangkau...")
                        all_accounts_map[acc_num] = existing_acc
                        sync_env_file(output_path, all_accounts_map)
                        continue
            except Exception:
                pass

        try:
            # -------------------------------------------------------------
            # 1. JEDA MULA SKRIP UTAMA (5 - 10 SAAT)
            # -------------------------------------------------------------
            warmup_seconds = random.randint(6, 9)
            print(f"⏳ [SKRIP UTAMA BERMULA] Persediaan sistem selama {warmup_seconds} saat...")
            for remaining in range(warmup_seconds, 0, -1):
                print(f"   Memulakan Pelayar 1 dalam masa {remaining} saat...", end="\r")
                time.sleep(1)
            print(f"\n[✓] Persediaan selesai!\n")

            # -------------------------------------------------------------
            # 2. PELAYAR TUNGGAL CAMOUFOX V6 (960x600):
            #    Daftar Emel & Captcha -> Tunggu Emel Gmail -> Step 2 Setup ->
            #    Step 3 2FA -> Simpan Kuki Redis -> Step 4 Bucket -> Step 5 Keys
            # -------------------------------------------------------------
            saved_edge_redis = b2_session.load_b2_session_from_redis() or {}
            if (
                str(saved_edge_redis.get("last_account_email") or "").lower() == email.lower()
                and str(saved_edge_redis.get("stage_label") or "") == "POST_2FA_VERIFIED"
            ):
                print(f"[✓] [RESUME PINTAR V7] Sesi Edge '{email}' (POST_2FA_VERIFIED) sudah tersedia di Redis. Terus ke Pelayar 2 (Bucket & Keys)!")
            else:
                step01_chromium.run_step01_chromium(email)
            print("\n🌐 [PELAYAR 2: MICROSOFT EDGE SEBENAR V6] Memulakan Pekerja V6 (960x600)...")
            result = browser_worker_v6.process_b2_account(acc)
            result["acc_num"] = acc_num

            # Simpan rekod fail JSON individu
            with open(single_file, "w", encoding="utf-8") as f:
                json.dump(result, f, indent=4)
            print(f"[+] Fail individu disimpan: {single_file}")

            # Kemas kini fail JSON gabungan
            all_accounts_map[acc_num] = result
            sorted_results = sorted(all_accounts_map.values(), key=lambda x: x.get("index", 0))
            with open(consolidated_file, "w", encoding="utf-8") as cf:
                json.dump(sorted_results, cf, indent=4)
            print(f"[+] Fail gabungan b2_all_accounts.json dikemas kini.")

            # Kemas kini fail .env
            sync_env_file(output_path, all_accounts_map)

            # Jeda masa rehat sebelum akaun seterusnya
            cooldown_seconds = 10.0
            print(f"[⏳] Berehat seketika selama {int(cooldown_seconds)} saat sebelum akaun berikutnya...")
            time.sleep(cooldown_seconds)

        except Exception as e:
            print("\n" + "!" * 80)
            print(f"🚨 HENTI KECEMASAN (Fail-Fast): Akaun [{idx}] ({email}) GAGAL diproses!")
            print(f"Punca Ralat: {e}")
            print(f"🛑 Skrip dihentikan untuk semakan.")
            print("!" * 80 + "\n")
            sys.exit(1)

    print(f"\n[🎉] SELESAI! Kesemua akaun telah berjaya diproses.")
    print(f"    ├─ JSON Gabungan : {consolidated_file}")
    print(f"    └─ Format .ENV   : {output_path / 'b2_accounts.env'}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="B2 Suite V6 Hybrid Runner")
    parser.add_argument("--dry-run", action="store_true", help="Semak keserasian penuh semua modul hibrid tanpa buka pelayar.")
    args = parser.parse_args()

    if args.dry_run:
        camoufox_st = camoufox_seed.load_camoufox_state_from_redis()
        edge_st = b2_session.load_b2_session_from_redis()
        print(json.dumps({
            "ok": True,
            "module": "X10_run_all_hybrid_a1",
            "mode": "DRY_RUN",
            "total_accounts_in_queue": len(b2_config.ACCOUNTS_QUEUE),
            "forced_locale": b2_session.FORCED_BROWSER_LOCALE,
            "camoufox_redis_key": camoufox_seed.CAMOUFOX_REDIS_KEY,
            "camoufox_session_exists": bool(camoufox_st),
            "camoufox_cookies_count": len(camoufox_st.get("cookies") or []) if isinstance(camoufox_st, dict) else 0,
            "edge_redis_key": b2_session.REDIS_B2_SESSION_KEY,
            "edge_session_exists": bool(edge_st),
            "edge_cookies_count": len(edge_st.get("cookies") or []) if isinstance(edge_st, dict) else 0,
            "step01_module": step01_chromium.__name__,
            "worker_module": browser_worker_v6.__name__,
        }, indent=2, ensure_ascii=False))
    else:
        main()

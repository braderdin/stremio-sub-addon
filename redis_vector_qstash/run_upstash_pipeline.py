#!/usr/bin/env python3
"""
Orkestrator Utama: Automasi Penuh Upstash (Redis + Vector + QStash -> upstash_acc.env)
Menggabungkan modul 00 hingga 06 secara berurutan dengan:
- Semakan automatik akaun yang sudah lengkap dalam upstash_acc.env (langkau secara selamat).
- Pembersihan sesi & log keluar automatik sebelum dan selepas setiap akaun.
- Penyimpanan snapshot diagnostik (.png, .html, .json) apabila berlaku ralat UI.
"""

from __future__ import annotations

import argparse
import importlib
import json
import random
import sys
import time
from pathlib import Path
from typing import Any, Dict, List

CURRENT_DIR = Path(__file__).resolve().parent
if str(CURRENT_DIR) not in sys.path:
    sys.path.insert(0, str(CURRENT_DIR))

cfg = importlib.import_module("00_upstash_config")
auth_mod = importlib.import_module("02_upstash_auth_signup")
redis_mod = importlib.import_module("03_upstash_redis_builder")
vector_mod = importlib.import_module("04_upstash_vector_builder")
qstash_mod = importlib.import_module("05_upstash_qstash_extractor")
writer_mod = importlib.import_module("06_upstash_env_writer")


def run_single_account_pipeline(context, page, acc_spec: Dict[str, Any]) -> Dict[str, str]:
    """Menjalankan aliran penuh Langkah 1-15 & terus kemas kini key_output/upstash_acc.env selepas setiap kunci."""
    auth_mod.register_or_login_upstash_account(context, page, acc_spec)
    merged_creds: Dict[str, str] = {}

    redis_creds = redis_mod.create_and_extract_redis(page, acc_spec)
    merged_creds.update(redis_creds)
    writer_mod.upsert_account_to_env(acc_spec, merged_creds, target_path=cfg.OUTPUT_ENV_PATH)

    vector_creds = vector_mod.create_and_extract_vector(page, acc_spec)
    merged_creds.update(vector_creds)
    writer_mod.upsert_account_to_env(acc_spec, merged_creds, target_path=cfg.OUTPUT_ENV_PATH)

    qstash_creds = qstash_mod.extract_qstash_us_region(page, acc_spec)
    merged_creds.update(qstash_creds)
    writer_mod.upsert_account_to_env(acc_spec, merged_creds, target_path=cfg.OUTPUT_ENV_PATH)

    auth_mod.ensure_clean_logged_out_session(context, page)
    return merged_creds


def main() -> None:
    parser = argparse.ArgumentParser(description="Orkestrator Penuh Upstash Redis + Vector + QStash")
    parser.add_argument("--dry-run", action="store_true", help="Semak barisan akaun & keserasian semua modul tanpa buka pelayar.")
    parser.add_argument("--index", type=str, default="", help="Jalankan satu indeks/prefix khusus sahaja (cth: 001).")
    parser.add_argument("--browser", type=str, default="", choices=["", "camoufox", "edge"], help="Enjin pelayar: camoufox (GeoIP US) atau edge (sebenar).")
    parser.add_argument("--force", action="store_true", help="Jalankan semula walaupun akaun sudah lengkap dalam upstash_acc.env.")
    args = parser.parse_args()

    queue: List[Dict[str, Any]] = cfg.get_accounts_queue()
    if args.index.strip():
        target_tag = args.index.strip()
        queue = [
            a for a in queue
            if a["index"] == target_tag or a["index"].lstrip("0") == target_tag.lstrip("0") or a["env_prefix"] == target_tag.upper()
        ]

    if args.dry_run:
        completed = writer_mod.get_completed_account_indices(cfg.OUTPUT_ENV_PATH)
        print(json.dumps({
            "ok": True,
            "module": "run_upstash_pipeline",
            "mode": "DRY_RUN",
            "output_env_path": str(cfg.OUTPUT_ENV_PATH),
            "queue_total": len(queue),
            "completed_indices": completed,
            "queue_preview": [
                {
                    "index": a["index"],
                    "env_prefix": a["env_prefix"],
                    "email": a["email"],
                    "redis_name": a["redis_name"],
                    "vector_name": a["vector_name"],
                    "qstash_name": a["qstash_name"],
                }
                for a in queue
            ],
        }, indent=2, ensure_ascii=False))
        return

    if not queue:
        print("[!] Tiada akaun sepadan dalam senarai giliran.")
        return

    print("\n" + "=" * 75)
    print(f"🚀 [UPSTASH SUITE] Memulakan Automasi bagi {len(queue)} Akaun -> {cfg.OUTPUT_ENV_PATH.name}")
    print("=" * 75)

    bundle, context, page = auth_mod.launch_upstash_browser(args.browser)
    try:
        for pos, acc_spec in enumerate(queue, 1):
            idx_str = acc_spec["index"]
            email_addr = acc_spec["email"]

            if not args.force and writer_mod.is_account_completed_in_env(acc_spec, cfg.OUTPUT_ENV_PATH):
                print(f"[✓] Akaun [{idx_str}] ({email_addr}) sudah lengkap dalam upstash_acc.env. Melangkau...")
                continue

            print(f"\n>>> Memproses Giliran [{pos}/{len(queue)}]: Akaun [{idx_str}] ({email_addr})")
            run_single_account_pipeline(context, page, acc_spec)
            print(f"[🎉] SELESAI! Akaun [{idx_str}] ({email_addr}) berjaya disimpan ke upstash_acc.env!")

            if pos < len(queue):
                rest_s = random.uniform(4.0, 7.5)
                print(f"[⏳] Berehat {rest_s:.1f}s sebelum akaun seterusnya...")
                time.sleep(rest_s)
    finally:
        bundle.close()


if __name__ == "__main__":
    main()

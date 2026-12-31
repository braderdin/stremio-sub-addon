# -*- coding: utf-8 -*-
# ==============================================================================
# PEMBERITAHUAN PENTING (RUJUKAN MASA DEPAN - F11 — PROJEK: PLAYGROUND-CANVAS)
# ------------------------------------------------------------------------------
# Modul   : F11_hf_openrouter_client.py
# Tujuan  : Klien Python modular berpusat untuk memanggil MANA-MANA model
#           OpenRouter melalui proxy HF Space (`opr_proxy`) dengan:
#             - TIADA hardcode `model` ID atau `base_url` dalam modul ini.
#             - Rotasi kunci `+1` Redis atomik (namespace `opr:*`, tahan serentak).
#             - Auto-failover sebelum bait SSE pertama & circuit breaker 5 cubaan.
#             - Sokongan penuh `/v1/chat/completions`, `/opr/chat` (session_id),
#               dan `/v1/responses` (Responses API + multimodal tool output).
#
# Sumber Kredensial (Automatik mengikut urutan):
#   1. Parameter override (`base_url_override`, `token_override`)
#   2. Environment Variable / GitHub Actions Secret:
#        - OPR_HF_BASE_URL
#        - OPR_HF_TOKEN
#   3. Fail tempatan:
#        - /home/braderdin/stremio-sub-addon/.env.local
#   (Tiada token atau URL mentah dicetak dalam log/mesej ralat.)
#
# Parameter Bebas Yang Disokong (`OpenRouterCallConfig` / kwargs):
#   - model              : WAJIB dihantar oleh skrip pemanggil (tiada default).
#   - prompt / messages  : Teks ringkas atau senarai mesej OpenAI penuh.
#   - system_prompt      : Arahan sistem (pilihan).
#   - context_window     : Rujukan bajet konteks projek (`ctx`, pilihan).
#   - max_tokens         : Had token output (`max_output_tokens` untuk /v1/responses).
#   - Sampling           : temperature, top_p, top_k, repetition_penalty,
#                          presence_penalty, frequency_penalty, seed, stop.
#   - Thinking/Reasoning : thinking_mode = "default" | "off" | "none" | "minimal"
#                          | "low" | "medium" | "high" | "xhigh" (atau bool).
#                          Boleh juga set `reasoning_budget` (int token).
#                          Nota: token reasoning berkongsi bajet `max_tokens`.
#   - preset             : Label rujukan output (cth: "chat", "code", "ocr", "custom").
#   - OCR / Vision       : images=[Path/str/data_url/http_url],
#                          ocr_max_px = 384 | 512 | 768 | None (asal).
#                          Skala sisi terpanjang ke had px & simpan sebagai PNG
#                          lossless (compress_level=0 / kualiti 100%, tajam untuk OCR).
#   - Tools & Web Search : `tools`, `tool_choice`, atau `web_search=True` (server
#                          tool rasmi `openrouter:web_search`; elak plugin web /
#                          `:online` yang sudah deprecated).
#   - Mod Sesi           : Tanpa `session_id` -> stateless (OpenAI-compatible).
#                          Dengan `session_id` -> POST /opr/chat (Redis TTL 7 hari).
#   - Streaming          : `stream_chat(...)` pulangkan teks delta masa nyata.
#   - Timeout            : 180s normal / 300s jika `force_long_timeout=True`.
#
# Tag Metadata Output (`result.format_tags()`):
#   <key=#01> <rr=800> <in=25> <out=64> <tok/s=18.2> <redis=ok>
#   <model=provider/nama-model> <preset=code> <think=off> <att=1> <time=3.52s>
#
# Contoh Import Di Projek Lain:
#   from core_mini_engine.F11_hf_openrouter_client import (
#       OpenRouterCallConfig,
#       get_openrouter_client,
#   )
#   client = get_openrouter_client()
#   res = client.chat(
#       model="provider/model-pilihan",
#       prompt="Ringkaskan apa itu REST API.",
#       system_prompt="Jawab padat dalam BM.",
#       cfg=OpenRouterCallConfig(max_tokens=512, thinking_mode="off", preset="chat"),
#   )
#   print(res.text)
#   print(res.format_tags())
#
#   ocr_res = client.ocr(
#       model="provider/model-vl",
#       images=["resit.png"],
#       prompt="Baca teks tepat dalam gambar ini.",
#       ocr_max_px=512,
#   )
#   print(ocr_res.text, ocr_res.format_tags())
# ==============================================================================
from __future__ import annotations

import base64
import io
import json
import mimetypes
import os
import re
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Tuple, Union


# [PENANDA FUNGSI: F11_CONSTANTS]
DEFAULT_ENV_LOCAL_PATH = Path(__file__).resolve().parents[1] / ".env.local"
DEFAULT_TIMEOUT_NORMAL_SEC = 180
DEFAULT_TIMEOUT_LONG_SEC = 300
ALLOWED_OCR_PRESETS_PX = (384, 512, 768)
ALLOWED_IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp"}
ALLOWED_THINKING_EFFORTS = {"minimal", "low", "medium", "high", "xhigh"}


# [PENANDA FUNGSI: F11_ENV_LOADER]
def _parse_env_file(env_path: Path) -> Dict[str, str]:
    values: Dict[str, str] = {}
    if not env_path.exists():
        return values
    for raw_line in env_path.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        k = k.strip()
        v = v.strip().strip('"').strip("'")
        if k:
            values[k] = v
    return values


def _normalize_root_base_url(raw_url: str) -> str:
    url = (raw_url or "").strip().rstrip("/")
    for suffix in ("/v1/chat/completions", "/v1/responses", "/opr/chat", "/v1"):
        if url.endswith(suffix):
            url = url[: -len(suffix)].rstrip("/")
            break
    return url


def resolve_openrouter_hf_credentials(
    env_file: Path = DEFAULT_ENV_LOCAL_PATH,
    base_url_override: Optional[str] = None,
    token_override: Optional[str] = None,
) -> Tuple[str, str, str]:
    """
    Baca OPR_HF_BASE_URL & OPR_HF_TOKEN dari:
      1) parameter override
      2) os.environ (GitHub Secrets / Docker / HF / shell)
      3) .env.local
    Pulangkan (root_base_url, token, source_label).
    """
    url = (base_url_override or os.getenv("OPR_HF_BASE_URL", "")).strip()
    tok = (token_override or os.getenv("OPR_HF_TOKEN", "")).strip()
    source = "override" if (base_url_override and token_override) else "os.environ"

    if (not url or not tok) and env_file.exists():
        env_map = _parse_env_file(env_file)
        if not url:
            url = env_map.get("OPR_HF_BASE_URL", "").strip()
            source = f"file:{env_file.name}"
        if not tok:
            tok = env_map.get("OPR_HF_TOKEN", "").strip()
            source = f"file:{env_file.name}"

    root_url = _normalize_root_base_url(url)
    if not root_url:
        raise RuntimeError(
            "OPR_HF_BASE_URL tidak ditemui dalam os.environ / GitHub Secrets atau .env.local."
        )
    if not tok:
        raise RuntimeError(
            "OPR_HF_TOKEN tidak ditemui dalam os.environ / GitHub Secrets atau .env.local."
        )
    return root_url, tok, source


# [PENANDA FUNGSI: F11_CONFIG_AND_RESULT]
@dataclass
class OpenRouterCallConfig:
    """Konfigurasi bebas per-panggilan untuk mana-mana model OpenRouter."""
    model: str = ""
    context_window: Optional[int] = None
    max_tokens: Optional[int] = None
    temperature: Optional[float] = None
    top_p: Optional[float] = None
    top_k: Optional[int] = None
    repetition_penalty: Optional[float] = None
    presence_penalty: Optional[float] = None
    frequency_penalty: Optional[float] = None
    seed: Optional[int] = None
    stop: Optional[Union[str, List[str]]] = None

    # Reasoning / thinking: "default", "off", "none", "minimal", "low", "medium", "high", "xhigh", True, False
    thinking_mode: Union[str, bool, None] = "default"
    reasoning_budget: Optional[int] = None

    # Label rujukan & mod sesi/streaming
    preset: str = "custom"
    session_id: Optional[str] = None
    force_long_timeout: bool = False
    timeout_sec: Optional[int] = None

    # OCR / Vision
    ocr_max_px: Optional[int] = None  # 384, 512, 768, atau None (saiz asal)
    image_detail: str = "auto"        # "auto" | "low" | "high"

    # Tooling, web search & passthrough tambahan
    tools: Optional[List[Dict[str, Any]]] = None
    tool_choice: Optional[Any] = None
    web_search: Union[bool, Dict[str, Any], None] = None
    response_format: Optional[Dict[str, Any]] = None
    provider: Optional[Dict[str, Any]] = None
    transforms: Optional[List[str]] = None
    extra_body: Dict[str, Any] = field(default_factory=dict)


@dataclass
class OprCallResult:
    """Hasil panggilan OpenRouter lengkap dengan metadata rujukan."""
    text: str
    model: str
    preset: str
    think_label: str
    key_index: Optional[int] = None
    rr_counter: Optional[int] = None
    attempts: int = 1
    in_tokens: Optional[int] = None
    out_tokens: Optional[int] = None
    total_tokens: Optional[int] = None
    elapsed_s: float = 0.0
    wait_applied_s: float = 0.0
    redis_status: str = "unknown"
    finish_reason: Optional[str] = None
    reasoning_text: str = ""
    tool_calls: List[Dict[str, Any]] = field(default_factory=list)
    annotations: List[Dict[str, Any]] = field(default_factory=list)
    raw: Dict[str, Any] = field(default_factory=dict)

    @property
    def tok_per_sec(self) -> Optional[float]:
        if self.out_tokens is None or self.elapsed_s <= 0:
            return None
        return round(self.out_tokens / self.elapsed_s, 1)

    def format_tags(self) -> str:
        key_lbl = f"#{self.key_index:02d}" if isinstance(self.key_index, int) else "?"
        rr_lbl = str(self.rr_counter) if self.rr_counter is not None else "?"
        in_lbl = str(self.in_tokens) if self.in_tokens is not None else "?"
        out_lbl = str(self.out_tokens) if self.out_tokens is not None else "?"
        tps_lbl = f"{self.tok_per_sec:.1f}" if self.tok_per_sec is not None else "n/a"
        return (
            f"<key={key_lbl}> "
            f"<rr={rr_lbl}> "
            f"<in={in_lbl}> "
            f"<out={out_lbl}> "
            f"<tok/s={tps_lbl}> "
            f"<redis={self.redis_status}> "
            f"<model={self.model}> "
            f"<preset={self.preset}> "
            f"<think={self.think_label}> "
            f"<att={self.attempts}> "
            f"<time={self.elapsed_s:.2f}s>"
        )


# [PENANDA FUNGSI: F11_IMAGE_OCR_HELPERS]
def _resize_to_lossless_png_data_url(raw_bytes: bytes, max_px: int) -> Tuple[str, Tuple[int, int]]:
    """
    Ubah saiz imej supaya sisi terpanjang <= max_px (nisbah asal dikekalkan)
    dan eksport sebagai PNG lossless (compress_level=0 / kualiti 100%).
    """
    try:
        from PIL import Image
    except ImportError as exc:
        raise RuntimeError(
            "Pillow diperlukan apabila `ocr_max_px` ditetapkan. Pasang `pip install Pillow`."
        ) from exc

    with Image.open(io.BytesIO(raw_bytes)) as im:
        if im.mode not in ("RGB", "RGBA", "L"):
            im = im.convert("RGB")
        w, h = im.size
        longest = max(w, h)
        if longest > max_px:
            scale = max_px / float(longest)
            new_size = (max(1, int(round(w * scale))), max(1, int(round(h * scale))))
            im = im.resize(new_size, Image.Resampling.LANCZOS)
        out_size = im.size
        buf = io.BytesIO()
        im.save(buf, format="PNG", compress_level=0)
    b64 = base64.b64encode(buf.getvalue()).decode("ascii")
    return f"data:image/png;base64,{b64}", out_size


def _image_to_data_url(
    image: Union[str, Path],
    ocr_max_px: Optional[int] = None,
) -> str:
    if ocr_max_px is not None and ocr_max_px not in ALLOWED_OCR_PRESETS_PX:
        if int(ocr_max_px) < 64:
            raise ValueError(f"`ocr_max_px` tidak sah ({ocr_max_px}). Pilihan disyorkan: {ALLOWED_OCR_PRESETS_PX}.")
        ocr_max_px = int(ocr_max_px)

    if isinstance(image, Path) or (
        isinstance(image, str) and not image.startswith(("http://", "https://", "data:"))
    ):
        p = Path(image)
        if not p.exists():
            raise FileNotFoundError(f"Fail imej tidak dijumpai: {p}")
        if p.suffix.lower() not in ALLOWED_IMAGE_EXTS:
            raise ValueError(f"Format imej tidak disokong ({p.suffix}).")
        raw = p.read_bytes()
        if ocr_max_px is not None:
            data_url, _ = _resize_to_lossless_png_data_url(raw, int(ocr_max_px))
            return data_url
        mime = mimetypes.guess_type(str(p))[0] or "image/png"
        return f"data:{mime};base64," + base64.b64encode(raw).decode("ascii")

    url_str = str(image).strip()
    if ocr_max_px is not None and url_str.startswith("data:") and "," in url_str:
        b64_part = url_str.split(",", 1)[1]
        raw = base64.b64decode(b64_part)
        data_url, _ = _resize_to_lossless_png_data_url(raw, int(ocr_max_px))
        return data_url
    return url_str


# [PENANDA FUNGSI: F11_PAYLOAD_BUILDER]
def _apply_thinking_config(payload: Dict[str, Any], cfg: OpenRouterCallConfig) -> str:
    mode = cfg.thinking_mode
    if mode is None or mode == "default":
        if cfg.reasoning_budget is not None:
            payload["reasoning"] = {"max_tokens": int(cfg.reasoning_budget)}
            return f"budget:{int(cfg.reasoning_budget)}"
        return "default"

    if mode is False or str(mode).strip().lower() in ("off", "none", "false", "0", "disabled"):
        payload["reasoning"] = {"enabled": False}
        return "off"

    if mode is True or str(mode).strip().lower() in ("on", "true", "1", "enabled"):
        r: Dict[str, Any] = {"enabled": True}
        if cfg.reasoning_budget is not None:
            r["max_tokens"] = int(cfg.reasoning_budget)
        payload["reasoning"] = r
        return f"on:{cfg.reasoning_budget}" if cfg.reasoning_budget is not None else "on"

    eff = str(mode).strip().lower()
    if eff in ALLOWED_THINKING_EFFORTS:
        r = {"effort": eff}
        if cfg.reasoning_budget is not None:
            r["max_tokens"] = int(cfg.reasoning_budget)
        payload["reasoning"] = r
        return eff

    return str(mode)


def _merge_tools_with_web_search(
    tools: Optional[List[Dict[str, Any]]],
    web_search: Union[bool, Dict[str, Any], None],
) -> Optional[List[Dict[str, Any]]]:
    merged: List[Dict[str, Any]] = [dict(t) for t in tools] if tools else []
    if web_search:
        ws_tool: Dict[str, Any] = {"type": "openrouter:web_search"}
        if isinstance(web_search, dict):
            ws_tool["parameters"] = dict(web_search)
        if not any(t.get("type") == "openrouter:web_search" for t in merged):
            merged.append(ws_tool)
    return merged or None


def build_chat_payload(
    *,
    model: str,
    messages: List[Dict[str, Any]],
    cfg: OpenRouterCallConfig,
    stream: bool = False,
) -> Tuple[Dict[str, Any], str]:
    m = str(model or cfg.model or "").strip()
    if not m:
        raise ValueError("`model` wajib diisi (F11 tidak mengandungi hardcode model ID).")

    payload: Dict[str, Any] = {
        "model": m,
        "messages": messages,
        "stream": bool(stream),
    }

    for field_name in (
        "max_tokens",
        "temperature",
        "top_p",
        "top_k",
        "repetition_penalty",
        "presence_penalty",
        "frequency_penalty",
        "seed",
        "stop",
        "tool_choice",
        "response_format",
        "provider",
        "transforms",
    ):
        val = getattr(cfg, field_name)
        if val is not None:
            payload[field_name] = val

    merged_tools = _merge_tools_with_web_search(cfg.tools, cfg.web_search)
    if merged_tools:
        payload["tools"] = merged_tools

    think_label = _apply_thinking_config(payload, cfg)

    if cfg.session_id:
        payload["session_id"] = cfg.session_id
    if cfg.force_long_timeout:
        payload["force_long_timeout"] = True
    if cfg.extra_body:
        payload.update(cfg.extra_body)

    return payload, think_label


def _strip_json_fences(text: str) -> str:
    s = (text or "").strip()
    if s.startswith("```"):
        s = re.sub(r"^```[a-zA-Z0-9_-]*\s*", "", s)
        s = re.sub(r"\s*```$", "", s)
    return s.strip()


# [PENANDA FUNGSI: F11_CLIENT]
class OpenRouterHFClient:
    def __init__(
        self,
        root_base_url: str,
        token: str,
        cred_source: str = "env",
        default_timeout_sec: int = DEFAULT_TIMEOUT_NORMAL_SEC,
        check_redis_on_status: bool = True,
    ) -> None:
        self.root_base_url = _normalize_root_base_url(root_base_url)
        self._token = token
        self.cred_source = cred_source
        self.default_timeout_sec = int(default_timeout_sec)
        self.check_redis_on_status = bool(check_redis_on_status)
        self._last_redis_status: str = "unknown"
        self._last_redis_checked_ts: float = 0.0

    @property
    def openai_base_url(self) -> str:
        return f"{self.root_base_url}/v1"

    def _headers(self, *, stream: bool = False) -> Dict[str, str]:
        return {
            "Authorization": f"Bearer {self._token}",
            "Content-Type": "application/json",
            "Accept": "text/event-stream" if stream else "application/json",
        }

    def _resolve_timeout(self, cfg: OpenRouterCallConfig) -> int:
        if cfg.timeout_sec is not None:
            return int(cfg.timeout_sec)
        if cfg.force_long_timeout:
            return DEFAULT_TIMEOUT_LONG_SEC
        return self.default_timeout_sec

    def _http_json(
        self,
        method: str,
        path: str,
        payload: Optional[Dict[str, Any]] = None,
        timeout_sec: int = DEFAULT_TIMEOUT_NORMAL_SEC,
    ) -> Dict[str, Any]:
        url = f"{self.root_base_url}{path}"
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
        req = urllib.request.Request(url, data=data, method=method, headers=self._headers(stream=False))
        try:
            with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", errors="ignore")[:500]
            raise RuntimeError(f"OPR HF HTTP {exc.code} pada {path}: {body}") from exc
        except urllib.error.URLError as exc:
            raise RuntimeError(f"Gagal hubungi OPR HF Proxy ({path}): {exc.reason}") from exc

    def status(self, force_refresh: bool = False) -> Dict[str, Any]:
        data = self._http_json("GET", "/opr/status", timeout_sec=20)
        self._last_redis_status = "ok" if data.get("redis_ping_ok") else "fail"
        self._last_redis_checked_ts = time.monotonic()
        return data

    def _get_redis_tag(self, refresh_ttl_sec: float = 30.0) -> str:
        if not self.check_redis_on_status:
            return "skip"
        now = time.monotonic()
        if self._last_redis_status == "unknown" or (now - self._last_redis_checked_ts) > refresh_ttl_sec:
            try:
                self.status()
            except Exception:
                self._last_redis_status = "fail"
                self._last_redis_checked_ts = now
        return self._last_redis_status

    def list_models(self, *, free_only: bool = False, refresh: bool = False) -> List[Dict[str, Any]]:
        qs = []
        if free_only:
            qs.append("free=true")
        if refresh:
            qs.append("refresh=true")
        path = "/opr/models" + (f"?{'&'.join(qs)}" if qs else "")
        data = self._http_json("GET", path, timeout_sec=30)
        return list(data.get("data") or [])

    def delete_session(self, session_id: str) -> Dict[str, Any]:
        return self._http_json("DELETE", f"/opr/sessions/{session_id}", timeout_sec=20)

    def _build_messages(
        self,
        *,
        prompt: Optional[str] = None,
        system_prompt: Optional[str] = None,
        messages: Optional[List[Dict[str, Any]]] = None,
        images: Optional[List[Union[str, Path]]] = None,
        cfg: OpenRouterCallConfig,
    ) -> List[Dict[str, Any]]:
        built: List[Dict[str, Any]] = []
        if messages is not None:
            built = [dict(m) for m in messages]
            if system_prompt and (not built or built[0].get("role") != "system"):
                built.insert(0, {"role": "system", "content": system_prompt})
            return built

        if system_prompt:
            built.append({"role": "system", "content": system_prompt})

        if images:
            content_parts: List[Dict[str, Any]] = []
            if prompt:
                content_parts.append({"type": "text", "text": prompt})
            for img in images:
                url = _image_to_data_url(img, ocr_max_px=cfg.ocr_max_px)
                img_obj: Dict[str, Any] = {"url": url}
                if cfg.image_detail in ("auto", "low", "high"):
                    img_obj["detail"] = cfg.image_detail
                content_parts.append({"type": "image_url", "image_url": img_obj})
            built.append({"role": "user", "content": content_parts})
        elif prompt is not None:
            built.append({"role": "user", "content": prompt})
        else:
            raise ValueError("Sama ada `prompt` atau `messages` mesti dibekalkan.")
        return built

    def _parse_chat_result(
        self,
        data: Dict[str, Any],
        *,
        model: str,
        preset: str,
        think_label: str,
        elapsed_fallback: float,
    ) -> OprCallResult:
        raw_meta = data.get("opr_meta")
        meta: Dict[str, Any] = raw_meta if isinstance(raw_meta, dict) else {}
        raw_usage = data.get("usage")
        usage: Dict[str, Any] = raw_usage if isinstance(raw_usage, dict) else {}
        choices = data.get("choices") or []
        raw_first = choices[0] if choices else None
        first: Dict[str, Any] = raw_first if isinstance(raw_first, dict) else {}
        raw_msg = first.get("message")
        msg: Dict[str, Any] = raw_msg if isinstance(raw_msg, dict) else {}

        txt = msg.get("content")
        text_out = txt if isinstance(txt, str) else ""
        reasoning = msg.get("reasoning") or msg.get("reasoning_content") or ""
        if not isinstance(reasoning, str):
            reasoning = ""
        tool_calls = list(msg.get("tool_calls") or [])
        annotations = list(msg.get("annotations") or [])

        elapsed = float(meta.get("elapsed_s") or elapsed_fallback)
        return OprCallResult(
            text=text_out,
            model=str(data.get("model") or model),
            preset=preset,
            think_label=think_label,
            key_index=meta.get("key_index"),
            rr_counter=meta.get("rr_counter"),
            attempts=int(meta.get("attempts") or 1),
            in_tokens=usage.get("prompt_tokens"),
            out_tokens=usage.get("completion_tokens"),
            total_tokens=usage.get("total_tokens"),
            elapsed_s=round(elapsed, 3),
            wait_applied_s=float(meta.get("wait_applied_s") or 0.0),
            redis_status=self._get_redis_tag(),
            finish_reason=first.get("finish_reason"),
            reasoning_text=reasoning,
            tool_calls=tool_calls,
            annotations=annotations,
            raw=data,
        )

    def chat(
        self,
        *,
        model: Optional[str] = None,
        prompt: Optional[str] = None,
        system_prompt: Optional[str] = None,
        messages: Optional[List[Dict[str, Any]]] = None,
        images: Optional[List[Union[str, Path]]] = None,
        cfg: Optional[OpenRouterCallConfig] = None,
        print_tags: bool = False,
    ) -> OprCallResult:
        c = cfg or OpenRouterCallConfig()
        target_model = str(model or c.model or "").strip()
        built_msgs = self._build_messages(
            prompt=prompt,
            system_prompt=system_prompt,
            messages=messages,
            images=images,
            cfg=c,
        )
        payload, think_label = build_chat_payload(
            model=target_model,
            messages=built_msgs,
            cfg=c,
            stream=False,
        )
        endpoint = "/opr/chat" if c.session_id else "/v1/chat/completions"
        t0 = time.monotonic()
        data = self._http_json("POST", endpoint, payload=payload, timeout_sec=self._resolve_timeout(c))
        res = self._parse_chat_result(
            data,
            model=target_model,
            preset=c.preset,
            think_label=think_label,
            elapsed_fallback=time.monotonic() - t0,
        )
        if print_tags:
            print(res.format_tags())
        return res

    def generate_text(
        self,
        prompt: str,
        *,
        model: str,
        system_prompt: Optional[str] = None,
        cfg: Optional[OpenRouterCallConfig] = None,
        print_tags: bool = False,
    ) -> str:
        return self.chat(
            model=model,
            prompt=prompt,
            system_prompt=system_prompt,
            cfg=cfg,
            print_tags=print_tags,
        ).text

    def generate_json(
        self,
        prompt: str,
        *,
        model: str,
        schema: Optional[Dict[str, Any]] = None,
        system_prompt: Optional[str] = None,
        cfg: Optional[OpenRouterCallConfig] = None,
        print_tags: bool = False,
    ) -> Dict[str, Any]:
        c = cfg or OpenRouterCallConfig(preset="json", thinking_mode="off")
        if schema is not None and c.response_format is None:
            c.response_format = {
                "type": "json_schema",
                "json_schema": {"name": "response", "strict": True, "schema": schema},
            }
        elif c.response_format is None:
            c.response_format = {"type": "json_object"}
        res = self.chat(
            model=model,
            prompt=prompt,
            system_prompt=system_prompt,
            cfg=c,
            print_tags=print_tags,
        )
        return json.loads(_strip_json_fences(res.text))

    def ocr(
        self,
        *,
        model: str,
        images: List[Union[str, Path]],
        prompt: str = "Baca semua teks tepat dalam gambar ini sahaja.",
        ocr_max_px: Optional[int] = 512,
        max_tokens: int = 1024,
        thinking_mode: Union[str, bool, None] = "off",
        timeout_sec: int = 180,
        print_tags: bool = False,
    ) -> OprCallResult:
        cfg = OpenRouterCallConfig(
            model=model,
            max_tokens=max_tokens,
            temperature=0.0,
            thinking_mode=thinking_mode,
            preset=f"ocr_{ocr_max_px or 'orig'}px",
            ocr_max_px=ocr_max_px,
            timeout_sec=timeout_sec,
        )
        return self.chat(model=model, prompt=prompt, images=images, cfg=cfg, print_tags=print_tags)

    def responses(
        self,
        *,
        model: str,
        input_data: Any,
        max_output_tokens: Optional[int] = None,
        tools: Optional[List[Dict[str, Any]]] = None,
        tool_choice: Optional[Any] = None,
        web_search: Union[bool, Dict[str, Any], None] = None,
        preset: str = "responses",
        timeout_sec: Optional[int] = None,
        extra_body: Optional[Dict[str, Any]] = None,
        print_tags: bool = False,
    ) -> OprCallResult:
        m = str(model or "").strip()
        if not m:
            raise ValueError("`model` wajib diisi untuk /v1/responses.")
        payload: Dict[str, Any] = {"model": m, "input": input_data}
        if max_output_tokens is not None:
            payload["max_output_tokens"] = int(max_output_tokens)
        merged_tools = _merge_tools_with_web_search(tools, web_search)
        if merged_tools:
            payload["tools"] = merged_tools
        if tool_choice is not None:
            payload["tool_choice"] = tool_choice
        if extra_body:
            payload.update(extra_body)

        t0 = time.monotonic()
        data = self._http_json(
            "POST",
            "/v1/responses",
            payload=payload,
            timeout_sec=int(timeout_sec or self.default_timeout_sec),
        )
        raw_meta = data.get("opr_meta")
        meta: Dict[str, Any] = raw_meta if isinstance(raw_meta, dict) else {}
        raw_usage = data.get("usage")
        usage: Dict[str, Any] = raw_usage if isinstance(raw_usage, dict) else {}
        out_text_parts: List[str] = []
        annotations: List[Dict[str, Any]] = []
        for item in data.get("output") or []:
            if isinstance(item, dict) and item.get("type") == "message":
                for part in item.get("content") or []:
                    if isinstance(part, dict) and part.get("type") == "output_text":
                        out_text_parts.append(str(part.get("text") or ""))
                        annotations.extend(part.get("annotations") or [])

        res = OprCallResult(
            text="".join(out_text_parts),
            model=str(data.get("model") or m),
            preset=preset,
            think_label="responses",
            key_index=meta.get("key_index"),
            rr_counter=meta.get("rr_counter"),
            attempts=int(meta.get("attempts") or 1),
            in_tokens=usage.get("input_tokens"),
            out_tokens=usage.get("output_tokens"),
            total_tokens=usage.get("total_tokens"),
            elapsed_s=round(float(meta.get("elapsed_s") or (time.monotonic() - t0)), 3),
            wait_applied_s=float(meta.get("wait_applied_s") or 0.0),
            redis_status=self._get_redis_tag(),
            finish_reason=data.get("status"),
            annotations=annotations,
            raw=data,
        )
        if print_tags:
            print(res.format_tags())
        return res

    def stream_chat(
        self,
        *,
        model: Optional[str] = None,
        prompt: Optional[str] = None,
        system_prompt: Optional[str] = None,
        messages: Optional[List[Dict[str, Any]]] = None,
        images: Optional[List[Union[str, Path]]] = None,
        cfg: Optional[OpenRouterCallConfig] = None,
    ) -> Iterator[str]:
        c = cfg or OpenRouterCallConfig()
        target_model = str(model or c.model or "").strip()
        built_msgs = self._build_messages(
            prompt=prompt,
            system_prompt=system_prompt,
            messages=messages,
            images=images,
            cfg=c,
        )
        payload, _ = build_chat_payload(
            model=target_model,
            messages=built_msgs,
            cfg=c,
            stream=True,
        )
        endpoint = "/opr/chat" if c.session_id else "/v1/chat/completions"
        url = f"{self.root_base_url}{endpoint}"
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(url, data=data, method="POST", headers=self._headers(stream=True))
        with urllib.request.urlopen(req, timeout=self._resolve_timeout(c)) as resp:
            for raw_line in resp:
                line = raw_line.decode("utf-8", errors="ignore").strip()
                if not line or line.startswith(":") or not line.startswith("data:"):
                    continue
                body_str = line[5:].strip()
                if body_str == "[DONE]":
                    break
                try:
                    evt = json.loads(body_str)
                except json.JSONDecodeError:
                    continue
                if isinstance(evt.get("error"), dict):
                    raise RuntimeError(f"OpenRouter SSE error: {evt['error'].get('message')}")
                choices = evt.get("choices") or []
                if choices and isinstance(choices[0], dict):
                    delta = choices[0].get("delta") or {}
                    chunk = delta.get("content")
                    if isinstance(chunk, str) and chunk:
                        yield chunk


# [PENANDA FUNGSI: F11_FACTORY]
def get_openrouter_client(
    *,
    env_file: Path = DEFAULT_ENV_LOCAL_PATH,
    base_url_override: Optional[str] = None,
    token_override: Optional[str] = None,
    default_timeout_sec: int = DEFAULT_TIMEOUT_NORMAL_SEC,
    check_redis_on_status: bool = True,
) -> OpenRouterHFClient:
    root_url, token, src = resolve_openrouter_hf_credentials(
        env_file=env_file,
        base_url_override=base_url_override,
        token_override=token_override,
    )
    return OpenRouterHFClient(
        root_base_url=root_url,
        token=token,
        cred_source=src,
        default_timeout_sec=default_timeout_sec,
        check_redis_on_status=check_redis_on_status,
    )

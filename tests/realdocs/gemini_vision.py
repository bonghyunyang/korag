# -*- coding: utf-8 -*-
"""Gemini 비전 어댑터 (REST, 추가 패키지 불필요).

korag VisionParser의 (png_bytes, prompt) -> str 규격.
키는 GOOGLE_API_KEY 환경변수, 없으면 Windows 레지스트리(HKCU\\Environment)에서 읽는다.
"""
import base64
import json
import os
import subprocess
import time
import urllib.error
import urllib.request

_API = "https://generativelanguage.googleapis.com/v1beta"
_model_cache: str | None = None


def find_key() -> str | None:
    """GOOGLE_API_KEY를 찾는다. 환경변수 먼저, 비어 있으면 Windows 레지스트리. 없으면 None.

    리눅스·맥에는 `reg` 명령이 없다(FileNotFoundError) → 키 없음으로 본다.
    """
    k = os.environ.get("GOOGLE_API_KEY", "").strip()
    if k:
        return k
    try:
        r = subprocess.run(["reg", "query", r"HKCU\Environment", "/v", "GOOGLE_API_KEY"],
                           capture_output=True, text=True)
    except OSError:
        return None
    for line in r.stdout.splitlines():
        parts = line.split()
        if len(parts) >= 3 and parts[0] == "GOOGLE_API_KEY":
            return parts[-1]
    return None


def _key() -> str:
    k = find_key()
    if not k:
        raise RuntimeError("GOOGLE_API_KEY가 환경변수에도 레지스트리에도 없습니다")
    return k


def _pick_model() -> str:
    global _model_cache
    if _model_cache:
        return _model_cache
    req = urllib.request.Request(f"{_API}/models?pageSize=100", headers={"x-goog-api-key": _key()})
    with urllib.request.urlopen(req, timeout=30) as resp:
        models = json.load(resp).get("models", [])
    names = [m["name"].split("/", 1)[1] for m in models
             if "generateContent" in m.get("supportedGenerationMethods", [])]
    flash = [n for n in names
             if "flash" in n and all(x not in n for x in ("preview", "tts", "image", "live", "exp", "omni"))]
    # 무료 티어 쿼터가 넓은 lite 계열 먼저, 그 다음 일반 flash. 각각 최신 버전 우선.
    candidates = sorted((n for n in flash if "lite" in n), reverse=True) + \
                 sorted((n for n in flash if "lite" not in n), reverse=True)
    for cand in candidates:
        probe = json.dumps({"contents": [{"parts": [{"text": "1"}]}]}).encode()
        req = urllib.request.Request(f"{_API}/models/{cand}:generateContent", data=probe, method="POST",
                                     headers={"x-goog-api-key": _key(), "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=30):
                _model_cache = cand
                print(f"[gemini] 모델: {cand}")
                return cand
        except urllib.error.HTTPError as e:
            print(f"[gemini] {cand} 사용 불가 (HTTP {e.code}) → 다음 후보")
    raise RuntimeError(f"쿼터가 있는 flash 모델을 못 찾음: {candidates[:8]}")


def _answer_text(data: dict) -> str:
    """generateContent 응답에서 글만. 막히거나 잘린 답은 이유를 담아 예외로 올린다.

    잘린 글을 그냥 돌려주면 스캔 쪽은 견줄 원문이 없어 검수를 통과해 버린다. 정상 종료(STOP)인데 글이 없으면 빈 쪽이다.
    """
    cands = data.get("candidates") or []
    if not cands:
        raise RuntimeError(f"Gemini 답 없음 (blockReason={(data.get('promptFeedback') or {}).get('blockReason')})")
    reason = cands[0].get("finishReason")
    if reason not in (None, "STOP"):
        raise RuntimeError(f"Gemini 답이 온전하지 않음 (finishReason={reason})")
    return "".join(p.get("text", "") for p in (cands[0].get("content") or {}).get("parts") or [])


def gemini_vision(png: bytes, prompt: str) -> str:
    body = json.dumps({
        "contents": [{"parts": [
            {"text": prompt},
            {"inline_data": {"mime_type": "image/png", "data": base64.b64encode(png).decode()}},
        ]}],
        "generationConfig": {"temperature": 0.0},
    }).encode()
    url = f"{_API}/models/{_pick_model()}:generateContent"
    for attempt in range(4):
        req = urllib.request.Request(url, data=body, method="POST",
                                     headers={"x-goog-api-key": _key(), "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=120) as resp:
                return _answer_text(json.load(resp))
        except urllib.error.HTTPError as e:
            if e.code in (429, 500, 503) and attempt < 3:
                time.sleep(10 * (attempt + 1))  # 무료 티어 분당 제한 대비
                continue
            raise


_embed_model: str | None = None


def _pick_embed_model() -> str:
    global _embed_model
    if _embed_model:
        return _embed_model
    req = urllib.request.Request(f"{_API}/models?pageSize=100", headers={"x-goog-api-key": _key()})
    with urllib.request.urlopen(req, timeout=30) as resp:
        models = json.load(resp).get("models", [])
    cands = sorted(m["name"].split("/", 1)[1] for m in models
                   if "embedContent" in m.get("supportedGenerationMethods", [])
                   and "embedding" in m["name"] and "exp" not in m["name"])
    if not cands:
        raise RuntimeError("임베딩 모델 없음")
    _embed_model = cands[-1]
    print(f"[gemini] 임베딩 모델: {_embed_model}")
    return _embed_model


def gemini_embed(texts: list[str]) -> list[list[float]]:
    """Gemini 임베딩 (batchEmbedContents, 100개씩). HybridIndex의 embed= 규격."""
    model = _pick_embed_model()
    out: list[list[float]] = []
    for i in range(0, len(texts), 100):
        batch = texts[i:i + 100]
        body = json.dumps({"requests": [
            {"model": f"models/{model}", "content": {"parts": [{"text": t[:8000]}]}} for t in batch
        ]}).encode()
        url = f"{_API}/models/{model}:batchEmbedContents"
        for attempt in range(4):
            req = urllib.request.Request(url, data=body, method="POST",
                                         headers={"x-goog-api-key": _key(), "Content-Type": "application/json"})
            try:
                with urllib.request.urlopen(req, timeout=120) as resp:
                    data = json.load(resp)
                out.extend(e["values"] for e in data["embeddings"])
                break
            except urllib.error.HTTPError as e:
                if e.code in (429, 500, 503) and attempt < 3:
                    time.sleep(15 * (attempt + 1))
                    continue
                raise
    return out


if __name__ == "__main__":
    import sys

    from korag import pdfutil
    from korag.parsers.pdf import VISION_PROMPT

    print(gemini_vision(pdfutil.render_png(sys.argv[1], int(sys.argv[2]), 2.0), VISION_PROMPT)[:800])

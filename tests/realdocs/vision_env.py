# -*- coding: utf-8 -*-
"""자가개선 루프·고정 실문서 게이트가 쓸 비전 모델 고르기.

GOOGLE_API_KEY(환경변수 → Windows 레지스트리)가 있으면 Gemini 비전 함수, 없으면 None.
키가 없는 곳(로컬·포크·CI)에서도 하네스가 깨지지 않고 비전 없이 돈다.
테스트는 여기(auto_vision, gemini_vision.find_key)를 바꿔 끼워 네트워크 없이 확인한다.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import gemini_vision  # noqa: E402

NAME = "gemini"  # 결과 row의 "vision" 값


def auto_vision():
    """키가 있으면 `(png, prompt) -> str` 비전 함수, 없으면 None."""
    return gemini_vision.gemini_vision if gemini_vision.find_key() else None

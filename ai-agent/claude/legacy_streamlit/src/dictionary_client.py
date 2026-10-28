#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# 2026-10-21 - 스마트보카 - 외부 영어 사전 API(Free Dictionary API) 호출과 응답 정리
# 파일 위치: src/dictionary_client.py

from __future__ import annotations

import json
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import urlopen

DICTIONARY_URL = "https://api.dictionaryapi.dev/api/v2/entries/en/{word}"
MAX_EXAMPLES = 2


class DictionaryError(Exception):
    """사전 API 호출 실패(네트워크 오류, 서버 오류 등)."""


def fetch_dictionary_info(english: str, timeout: float = 5.0) -> dict | None:
    """단어의 발음 음원 URL과 예문을 가져온다. 사전에 없는 단어면 None."""
    url = DICTIONARY_URL.format(word=quote(english.strip()))
    try:
        with urlopen(url, timeout=timeout) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except HTTPError as error:
        if error.code == 404:
            return None
        raise DictionaryError(f"사전 API 오류 (HTTP {error.code})") from error
    except URLError as error:
        raise DictionaryError("사전 API에 연결할 수 없습니다.") from error

    return parse_dictionary_payload(payload)


def parse_dictionary_payload(payload: list) -> dict:
    """응답에서 음원 URL 하나와 예문 최대 2개를 뽑는다. 없는 값은 빈 값으로 둔다."""
    audio_url = ""
    examples: list[str] = []

    for entry in payload:
        for phonetic in entry.get("phonetics", []):
            if not audio_url and phonetic.get("audio"):
                audio_url = phonetic["audio"]

        for meaning in entry.get("meanings", []):
            for definition in meaning.get("definitions", []):
                example = (definition.get("example") or "").strip()
                if example and len(examples) < MAX_EXAMPLES and example not in examples:
                    examples.append(example)

    return {"audio_url": audio_url, "examples": examples}

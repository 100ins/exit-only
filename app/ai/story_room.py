import json
import os
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, build_opener

from dotenv import dotenv_values

from .gemini import NoRedirect, extract_game


MODEL = "gemini-3.6-flash"
PROMPT = Path(__file__).with_name("prompts") / "story_room.ko.txt"


class StoryGenerationError(ValueError):
    def __init__(self, message, status=502):
        super().__init__(message)
        self.status = status


def build_story_payload(setting):
    return {
        "systemInstruction": {"parts": [{"text": PROMPT.read_text(encoding="utf-8")}]},
        "contents": [{"role": "user", "parts": [{"text": json.dumps({"setting": setting}, ensure_ascii=False)}]}],
        "generationConfig": {"responseMimeType": "application/json", "maxOutputTokens": 12288},
    }


def generate_story_room(setting):
    root = Path(__file__).resolve().parents[2]
    key = (os.getenv("GEMINI_API_KEY") or dotenv_values(root / ".env", encoding="utf-8-sig").get("GEMINI_API_KEY") or "").strip()
    if not key or not key.isascii() or not key.isprintable() or any(char.isspace() for char in key):
        raise StoryGenerationError("서버에 Gemini API 키를 설정하면 방을 생성할 수 있어요.", 503)
    request = Request(
        f"https://generativelanguage.googleapis.com/v1beta/models/{MODEL}:generateContent",
        data=json.dumps(build_story_payload(setting), ensure_ascii=False).encode("utf-8"), method="POST",
        headers={"Content-Type": "application/json; charset=utf-8", "x-goog-api-key": key},
    )
    try:
        with build_opener(NoRedirect).open(request, timeout=55) as response:
            raw = response.read(128_001)
    except HTTPError as error:
        with error:
            status = error.code
        if status == 429:
            raise StoryGenerationError("Gemini 요청 한도에 도달했어요. 잠시 뒤 다시 시도해 주세요.", 429) from None
        if status == 503:
            raise StoryGenerationError("Gemini가 현재 혼잡해요. 아래 예제 방은 바로 체험할 수 있어요.", 503) from None
        if status in (401, 403):
            raise StoryGenerationError("서버의 Gemini 키나 프로젝트 접근 권한을 확인해 주세요.", 503) from None
        raise StoryGenerationError("Gemini가 생성 요청을 처리하지 못했어요.") from None
    except (URLError, TimeoutError, OSError):
        raise StoryGenerationError("Gemini에 연결하지 못했어요. 잠시 뒤 다시 시도해 주세요.", 503) from None

    try:
        if len(raw) > 128_000:
            raise ValueError("Response exceeded the size limit")
        return extract_game(json.loads(raw), {})
    except (ValueError, TypeError, AttributeError, RecursionError):
        raise StoryGenerationError("Gemini의 응답에서 완성된 방 데이터를 읽지 못했어요.") from None

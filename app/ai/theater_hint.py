"""Select vetted theater facts using the player's question."""

import json
from pathlib import Path

from .gemini import extract_game
from .image_story_room import _request_json
from .story_room import StoryGenerationError


MODEL = "gemini-3.5-flash-lite"
TIMEOUT_SECONDS = 180
PROMPT = Path(__file__).with_name("prompts") / "theater_hint.ko.txt"


def choose_hint_topics(question, context, topics):
    """Return up to two eligible fact IDs in the order selected by Gemini."""
    eligible = [{"id": topic["id"], "text": topic["text"]} for topic in topics]
    allowed = {topic["id"] for topic in eligible}
    if not allowed:
        raise StoryGenerationError("이 단계에서 사용할 수 있는 도우미 응답이 없어요.", 422)

    payload = {
        "systemInstruction": {"parts": [{"text": PROMPT.read_text(encoding="utf-8")}]},
        "contents": [{"role": "user", "parts": [{"text": json.dumps({
            "question": question,
            "play_context": context,
            "eligible_topics": eligible,
        }, ensure_ascii=False)}]}],
        "generationConfig": {"responseMimeType": "application/json", "maxOutputTokens": 12288},
    }
    response = _request_json(
        f"models/{MODEL}:generateContent", payload, "도우미", 32_768, TIMEOUT_SECONDS,
        missing_key_message="서버에 Gemini API 키를 설정하면 AI 도우미에게 질문할 수 있어요.",
    )
    try:
        choice = extract_game(response, {})
        if not isinstance(choice, dict) or set(choice) != {"topics"}:
            raise ValueError
        selected = choice["topics"]
        if (not isinstance(selected, list) or len(selected) > 2
                or any(not isinstance(topic, str) or topic not in allowed for topic in selected)
                or len(selected) != len(set(selected))):
            raise ValueError
    except (ValueError, TypeError, AttributeError, RecursionError):
        raise StoryGenerationError("AI 도우미가 질문에 맞는 힌트를 고르지 못했어요.", 502) from None

    if not selected:
        raise StoryGenerationError("지금 조사 중인 장치나 단서에 대해 물어봐 주세요.", 422)
    return selected

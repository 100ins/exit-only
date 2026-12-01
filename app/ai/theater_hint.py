"""Write a theater hint from the player's question and verified game facts."""

import json
import re
import unicodedata
from pathlib import Path

from .gemini import extract_game
from .image_story_room import _request_json
from .story_room import StoryGenerationError


MODEL = "gemini-3.5-flash-lite"
TIMEOUT_SECONDS = 180
PROMPT = Path(__file__).with_name("prompts") / "theater_hint.ko.txt"
INVALID_HINT = "AI 답변을 발견한 단서나 장치 상태와 대조해 확인하지 못했어요. 힌트 횟수는 그대로예요."
REFERENCE = re.compile(r"\[\[([a-z][a-z_0-9]*)\]\]")
RECORD_NAMES = ("수정표", "대본", "복전기록")
WIRING_DETAIL = re.compile(
    r"\d|(?:한|두|세|네|다섯|여섯|첫|마지막)\s*(?:번째\s*)?(?:단자|칸|자리를?)"
    r"|청색|백색|황색|적색|녹색|보라|파란|하얀|흰색|노란|빨간|초록"
    r"|꽂혀|끼워져|연결(?:됐|돼|되어)|비어\s*있(?:어|습|다|네)"
)
SOCKET_NUMBER = r"\d+\s*(?:번(?:째)?)?"
SOCKET_LIST = (rf"(?<![\d+\-]){SOCKET_NUMBER}"
               rf"(?:\s*(?:단자|소켓)?\s*(?:[,·ㆍ]|및|그리고|와|과|랑|하고)\s*{SOCKET_NUMBER})*"
               r"\s*(?:단자|소켓)")
SOCKET_QUESTION = re.compile(SOCKET_LIST)
CONNECTION_QUESTION = re.compile(r"꽂혀|꽂았|끼워져|연결(?:됐|돼|되어)|뭐가\s*있|비어")
SOCKET_PARTICLE = r"(?:에는|에서|에|은|는|이|가|도|들(?:은|이)?)?"
EMPTY_SOCKET_CLAIM = re.compile(
    rf"(?:비어\s*있는|빈)\s+(?P<before>{SOCKET_LIST})(?!(?:[이가은는을를]\s*)?아(?:니|닌|닙))"
    rf"|(?P<after>{SOCKET_LIST}){SOCKET_PARTICLE}\s*(?:아직\s*)?(?:모두\s*)?"
    r"(?:비어\s*있(?:어요|습니다|네요|죠|다|고|으며)|비었(?:어요|습니다)|빈\s*상태(?:예요|입니다))(?![가-힣])"
)
CONNECTED_PREDICATE = (
    r"(?:(?:꽂혀|끼워져|연결되어|연결돼)\s*있(?:어요|습니다|네요|죠|다|고|으며)"
    r"|연결(?:됐어요|됐고|되었습니다|됐습니다))(?![가-힣])"
)


class UnusableTheaterHint(StoryGenerationError):
    """Gemini returned no hint that could be shown to the player."""


def write_theater_hint(question, context, facts):
    if not facts:
        raise StoryGenerationError("이 단계에서 사용할 수 있는 도우미 응답이 없어요.", 422)

    payload = {
        "systemInstruction": {"parts": [{"text": PROMPT.read_text(encoding="utf-8")}]},
        "contents": [{"role": "user", "parts": [{"text": json.dumps({
            "question": question,
            "play_context": context,
            "facts": facts,
        }, ensure_ascii=False)}]}],
        "generationConfig": {"responseMimeType": "application/json", "maxOutputTokens": 12288},
    }
    response = _request_json(
        f"models/{MODEL}:generateContent", payload, "도우미", 32_768, TIMEOUT_SECONDS,
        missing_key_message="서버에 Gemini API 키를 설정하면 AI 도우미에게 질문할 수 있어요.",
    )
    try:
        answer, sources = verify_theater_hint(extract_game(response, {}), question, context, facts)
    except (ValueError, TypeError, AttributeError, RecursionError):
        raise UnusableTheaterHint(INVALID_HINT, 502) from None
    if not answer:
        raise UnusableTheaterHint("지금 조사 중인 장치나 단서에 대해 물어봐 주세요.", 422)
    return answer, sources


def verify_theater_hint(payload, question, context, facts):
    if not isinstance(payload, dict) or set(payload) != {"answer", "sources"}:
        raise ValueError
    answer, sources = payload["answer"], payload["sources"]
    if (not isinstance(answer, str) or len(answer) > 450
            or any(unicodedata.category(char).startswith("C") and char != "\n" for char in answer)
            or not isinstance(sources, list) or len(sources) > 3
            or any(not isinstance(source, str) or source not in facts for source in sources)
            or len(sources) != len(set(sources))):
        raise ValueError
    answer = answer.strip()
    if not answer and not sources:
        return "", ()
    references = REFERENCE.findall(answer)
    prose = REFERENCE.sub("", answer)
    if (not sources or not re.search(r"[가-힣A-Za-z]", prose)
            or "[[" in prose or "]]" in prose or not set(references).issubset(sources)):
        raise ValueError
    verified = set(references)
    if "wiring_options" in context:
        verified.update(verify_direct_wiring(prose, context))
        if context.get("observation") == "patch_unfilled":
            cables = context["current_setup"]["connected_cables"]
            if any(cable is None and f"socket_{number}" in verified for number, cable in enumerate(cables, start=1)):
                verified.add("patch_unfilled")
        if CONNECTION_QUESTION.search(question):
            asked_sockets = {f"socket_{int(number)}" for group in SOCKET_QUESTION.findall(question)
                             for number in re.findall(r"\d+", group)}
            if not (asked_sockets & facts.keys()).issubset(verified):
                raise ValueError
        compact_question = re.sub(r"\s+", "", question)
        for index, name in enumerate(RECORD_NAMES):
            prefix = f"record_{index}_"
            if (name in compact_question and any(source.startswith(prefix) for source in facts)
                    and not any(source.startswith(prefix) for source in sources)):
                raise ValueError
    exact = {source for source in sources if source.startswith("socket_") or source == context.get("observation")}
    if not exact.issubset(verified):
        raise ValueError

    # Literal values and observations come from the same validated snapshot supplied to Gemini.
    return REFERENCE.sub(lambda match: facts[match[1]], answer), tuple(sources)


def verify_direct_wiring(prose, context):
    """Match literal socket claims to the same wiring snapshot used for the prompt."""
    prose = unicodedata.normalize("NFKC", prose)
    cables = (context.get("current_setup") or {}).get("connected_cables", ())
    options = context["wiring_options"]
    verified = set()

    def check(sockets, expected=None, *, connected=False):
        for number in map(int, re.findall(r"\d+", sockets)):
            if not 1 <= number <= len(cables):
                raise ValueError
            actual = cables[number - 1]
            if (actual is not None) != connected or (expected is not None and actual != expected):
                raise ValueError
            verified.add(f"socket_{number}")
        return " "

    prose = EMPTY_SOCKET_CLAIM.sub(lambda match: check(match["before"] or match["after"]), prose)
    labels = "|".join(re.escape(label) for label in options)
    occupied_claim = (rf"(?P<sockets>{SOCKET_LIST}){SOCKET_PARTICLE}\s*"
                      rf"(?:(?:(?P<cable>{labels})|케이블|플러그)(?:이|가)?\s*)?{CONNECTED_PREDICATE}")
    prose = re.sub(occupied_claim, lambda match: check(match["sockets"], match["cable"], connected=True), prose)
    if (WIRING_DETAIL.search(prose) or any(label.split(maxsplit=1)[-1] in prose for label in options)):
        raise ValueError
    return verified

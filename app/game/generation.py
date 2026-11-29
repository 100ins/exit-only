"""Turn Gemini's narrative and observation data into a playable expedition."""

import re
import unicodedata
from itertools import permutations

from .expedition import decode_observations, require_fields, validate_game


DIFFICULTIES = {"beginner": "입문", "normal": "보통", "expert": "숙련"}


def generation_settings(settings):
    if not isinstance(settings, dict):
        raise ValueError("게임 설정은 JSON 객체여야 합니다.")
    count = settings.get("player_count")
    if type(count) not in (int, str) or str(count) not in ("1", "2"):
        raise ValueError("참가 인원은 1 또는 2여야 합니다.")
    difficulty = settings.get("difficulty", "보통")
    if not isinstance(difficulty, str):
        raise ValueError("난이도를 확인하세요.")
    difficulty = DIFFICULTIES.get(difficulty, difficulty)
    if difficulty not in DIFFICULTIES.values():
        raise ValueError("난이도는 입문, 보통, 숙련 중 하나여야 합니다.")
    normalized = {"player_count": int(count), "difficulty": difficulty}
    for field in ("theme", "story", "preferences", "requests"):
        value = settings.get(field, "")
        if not isinstance(value, str):
            raise ValueError(f"{field} 설정은 텍스트여야 합니다.")
        if value.strip():
            normalized[field] = value.strip()
    if "theme" not in normalized:
        raise ValueError("방탈출 테마를 입력하세요.")
    if "requests" in normalized:
        normalized["preferences"] = "\n".join(filter(None, (
            normalized.get("preferences"), normalized.pop("requests")
        )))
    return normalized


def player_guidance(count, difficulty):
    if count == 1:
        instruction = {
            "입문": "관측 기록의 기호를 하나씩 읽고, 보관한 해독표에서 같은 기호의 숫자를 찾아 차례로 입력하세요.",
            "보통": "보관한 해독표와 관측 기록을 대조해 암호를 입력하세요.",
            "숙련": "두 기록이 가리키는 암호를 입력하세요.",
        }[difficulty]
        return instruction, "관측 기록의 첫 기호를 해독표에서 찾으세요. 옆 숫자가 암호의 첫 자리예요. 남은 기호도 같은 순서로 읽으세요."
    instruction = {
        "입문": "B가 관측한 기호를 차례로 불러 주세요. A가 표에서 찾은 숫자를 B가 그 순서대로 입력하세요.",
        "보통": "B의 관측 순서와 A의 해독표를 대조해 암호를 입력하세요.",
        "숙련": "두 방에서 얻은 기록을 대조해 암호를 입력하세요.",
    }[difficulty]
    return instruction, "B가 맨 먼저 본 기호를 A에게 알려 주세요. A의 표에서 그 기호 옆에 적힌 숫자가 첫 자리예요. 나머지 두 자리도 같은 방식으로 찾으세요."


# Common explicit references to extra UI operations in otherwise narrative text.
# A scene may freely describe a key or a clock as scenery.
EXTRA_ACTION = re.compile(
    r"(?:인벤토리|아이템\s*창|소지품\s*창).{0,12}(?:열어|여세요|열면|열고|열자|확인하세요|선택)"
    r"|(?:열쇠|아이템|도구)(?:를|을)\s*(?:찾아야|찾으세요|찾아내세요|주워|주우|줍고|획득해|획득하|수집해|수집하|장착해|장착하)"
    r"|(?:동시에|동시)\s*.{0,12}(?:눌러|누르|눌러야|누른다)"
    r"|(?:시간\s*제한|제한\s*시간).{0,12}(?:이내|안에|초과|지나면)"
)


def _narrative_fields(draft):
    for field in ("title", "briefing", "objective"):
        yield field, draft, field
    yield "puzzle.name", draft["puzzle"], "name"
    for index, room in enumerate(draft["rooms"]):
        for field in ("name", "station", "description", "clue"):
            yield f"rooms.{index}.{field}", room, field


def _clue_leak_pattern(puzzle, answer, *, archived_v2=False):
    # Include spaced/full-width digits and the usual explicit mark-number labels.
    answer_pattern = r"[\s,·→-]*".join(answer)
    readings = "공일이삼사오육칠팔구"
    spoken = r"[\s,·→-]*".join("[공영]" if d == "0" else readings[int(d)] for d in answer)
    mapping = "|".join(
        re.escape(unicodedata.normalize("NFKC", item["symbol"])) +
        r"\s*(?:[=:→(]|은|는)\s*" + item["digit"] + r"(?!\d)"
        for item in puzzle["key"]
    )
    sequence = r"\s*(?:[,·→>/-]\s*|\s+)(?:다음\s*)?".join(
        re.escape(unicodedata.normalize("NFKC", symbol)) for symbol in puzzle["sequence"]
    )
    spoken_end = r"(?=$|[^가-힣]|입니다|이다|이라고|라고|이에요|예요)"
    patterns = [rf"(?<!\d){answer_pattern}(?!\d)", rf"(?<![가-힣]){spoken}{spoken_end}", mapping, sequence]
    if archived_v2:
        return re.compile("|".join(patterns))
    # A wrong answer or an explicitly ordered alternative is also misleading.
    # Bare lists in other orders may just describe the objects in the room.
    symbols = [re.escape(unicodedata.normalize("NFKC", item["symbol"])) for item in puzzle["key"]]
    symbol = "(?:" + "|".join(symbols) + ")"
    assigned_digit = symbol + r"\s*(?:[=:→]\s*[0-9](?!\d)|\(\s*[0-9]\s*\)|[은는]\s*[0-9]번)"
    stated_code = r"(?:암호|정답|비밀번호)\s*(?:은|는|이|가|=|:)?\s*[0-9](?:[\s,·→-]*[0-9]){2}(?!\d)"
    arrow_lists = [r"\s*(?:→|>|다음)\s*".join(order) for order in permutations(symbols)]
    marked_lists = [r"\s*[,·→>/]\s*".join(order) for order in permutations(symbols)]
    stated_order = r"(?:순서|차례)\s*(?:는|가|:|=)?\s*(?:" + "|".join(marked_lists) + ")"
    patterns.extend([assigned_digit, stated_code, stated_order, *arrow_lists])
    return re.compile("|".join(patterns))


def _narrative_issue(text, leak, count):
    text = unicodedata.normalize("NFKC", text)
    if leak.search(text):
        return "게임 설명에 암호, 기호의 숫자 또는 관측 순서를 직접 제시하는 문구가 있습니다."
    if EXTRA_ACTION.search(text):
        return "게임 설명에 지원하지 않는 조작 지시가 있습니다."
    if count == 1 and re.search(r"(?:상대|다른|두 번째)\s*플레이어|두\s*플레이어가\s*각자", text):
        return "1인 게임 설명에 다른 플레이어의 조작이 등장합니다."
    return None


def check_narrative(game, *, archived_v2=False):
    leak = _clue_leak_pattern(game["puzzle"], game["puzzle"]["answer"], archived_v2=archived_v2)
    for _, owner, field in _narrative_fields(game):
        issue = _narrative_issue(owner[field], leak, game["player_count"])
        if issue:
            raise ValueError(issue)


def _replacement_text(field, owner, settings, rooms):
    # These descriptions refer only to objects and records the game displays.
    first = owner.get("role") == "A"
    solo = settings["player_count"] == 1
    if field == "title":
        return "잠긴 출구"
    if field == "briefing":
        return "출구가 잠겨 있다. 두 장소에 단서가 남아 있다." if solo else "두 방의 출구가 잠겨 있다. 방마다 다른 단서가 남아 있다."
    if field == "objective":
        return "두 장소의 기록을 대조해 출구를 연다." if solo else "각자의 기록을 대조해 두 방의 출구를 연다."
    if field == "name":
        if "role" not in owner:
            return "출구 잠금장치"
        name = "해독실" if first else "관측실"
        if any(room is not owner and isinstance(room.get("name"), str) and room["name"].strip() == name
               for room in rooms):
            name = "첫 조사실" if first else "둘째 조사실"
        return name
    if field == "station":
        return "해독 장치" if first else "관측 장치"
    if field == "description":
        return "해독 장치가 보인다." if first else "관측 장치가 보인다."
    return "기호마다 식별 숫자가 적혀 있다." if first else "관측된 기호가 차례로 기록돼 있다."


def repair_narrative(draft, settings, changes):
    """Edit only flagged pre-escape prose on an isolated, structurally repaired draft."""
    settings = generation_settings(settings)
    if not isinstance(draft, dict) or not isinstance(draft.get("puzzle"), dict):
        return
    rooms = draft.get("rooms")
    if not isinstance(rooms, list) or len(rooms) != 2 or not all(isinstance(room, dict) for room in rooms):
        return
    puzzle = draft["puzzle"]
    try:
        answer = decode_observations(puzzle.get("key"), puzzle.get("sequence"))
    except ValueError:
        return  # The strict compiler will report the puzzle error.
    leak = _clue_leak_pattern(puzzle, answer)
    count = settings["player_count"]
    # The renderer supplies actions and observations, but it cannot infer a lost
    # story or the identity of a location from the engine rules.
    anchors = [draft.get(field) for field in ("title", "briefing", "ending")]
    anchors.extend(room.get("name") for room in rooms)
    can_fill = (all(isinstance(value, str) and value.strip() for value in anchors)
                and [room.get("role") for room in rooms] == ["A", "B"]
                and rooms[0]["name"].strip() != rooms[1]["name"].strip())
    for path, owner, field in _narrative_fields(draft):
        original = owner.get(field)
        if original is None or (isinstance(original, str) and not original.strip()):
            if can_fill and (path == "puzzle.name" or field in ("objective", "station", "description", "clue")):
                owner[field] = _replacement_text(field, owner, settings, rooms)
                changes.append({"path": path, "reason": "빈 항목에 실제 게임 동작을 설명하는 로컬 안내를 추가했습니다."})
            continue
        if not isinstance(original, str):
            continue
        issue = _narrative_issue(original, leak, count)
        if not issue:
            continue
        sentences = re.split(r"(?<=[.!?。！？…])(?=\s)|(?<=\n)", original)
        repaired = "".join(s for s in sentences if not _narrative_issue(s, leak, count)).strip()
        if not repaired or _narrative_issue(repaired, leak, count):
            repaired = _replacement_text(field, owner, settings, rooms)
        owner[field] = repaired
        changes.append({"path": path, "reason": issue})


def compile_game(draft, settings, *, archived_v2=False):
    """Keep model-owned facts intact. Build all executable guidance locally."""
    settings = generation_settings(settings)
    count = settings["player_count"]
    require_fields(draft, "title briefing objective ending visual rooms puzzle", "생성 초안")
    puzzle = draft["puzzle"]
    require_fields(puzzle, "name key sequence", "생성 퍼즐")
    answer = decode_observations(puzzle["key"], puzzle["sequence"])
    if list(answer) in (sorted(answer), sorted(answer, reverse=True)):
        raise ValueError("숫자만 정렬해도 암호를 맞힐 수 있습니다.")

    if not isinstance(draft["rooms"], list) or len(draft["rooms"]) != 2:
        raise ValueError("두 장소의 관찰 자료가 필요합니다.")
    actions = ("기록 조사" if count == 1 else "가동", "순서 관측")
    rooms = []
    for room, role, action in zip(draft["rooms"], ("A", "B"), actions):
        require_fields(room, "role name station description clue", "생성 장소")
        if room["role"] != role:
            raise ValueError("장소는 A, B 순서로 하나씩 필요합니다.")
        rooms.append({**room, "action": f"{room['station']} · {action}"})
    instruction, hint = player_guidance(count, settings["difficulty"])
    game = validate_game({
        **draft, "player_count": count, "rooms": rooms,
        "puzzle": {**puzzle, "answer": answer, "instruction": instruction, "hint": hint},
    })
    check_narrative(game, archived_v2=archived_v2)
    return game

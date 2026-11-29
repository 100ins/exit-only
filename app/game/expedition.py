"""Validate published expeditions and handle their player actions."""

import re
import unicodedata


def require_fields(value, names, location):
    if type(value) is not dict or set(value) != set(names.split()):
        raise ValueError(f"{location} 필드 구성이 맞지 않습니다.")


def _text(value, limit, location):
    if type(value) is not str or not value.strip() or len(value) > limit:
        raise ValueError(f"{location}의 글자 수나 형식을 확인하세요.")


def _three_entries(value, location):
    if type(value) is not list or len(value) != 3:
        raise ValueError(f"{location}에 항목이 세 개 필요합니다.")


def validate_game(game):
    """Read both original cooperative games and mode-aware published games."""
    fields = "title briefing objective ending visual rooms puzzle"
    if isinstance(game, dict) and "player_count" in game:
        fields += " player_count"
        if type(game["player_count"]) is not int or game["player_count"] not in (1, 2):
            raise ValueError("게임 인원은 1 또는 2여야 합니다.")
    require_fields(game, fields, "게임")
    for field in ("title", "briefing", "objective", "ending"):
        _text(game[field], 120 if field == "title" else 1200, field)

    visual = game["visual"]
    require_fields(visual, "background accent lighting motif", "시각 설정")
    for field in ("background", "accent"):
        if type(visual[field]) is not str or not re.fullmatch(r"#[0-9a-fA-F]{6}", visual[field]):
            raise ValueError("배경색과 강조색에는 6자리 HEX 색상이 필요합니다.")
    if visual["lighting"] not in ("dim", "soft", "alert"):
        raise ValueError("지원하는 조명을 선택해야 합니다.")
    if visual["motif"] not in ("sonar", "waves", "stars", "stone"):
        raise ValueError("지원하는 장면을 선택해야 합니다.")

    rooms = game["rooms"]
    if type(rooms) is not list or len(rooms) != 2:
        raise ValueError("두 역할의 방이 각각 필요합니다.")
    for room in rooms:
        require_fields(room, "role name description station action clue", "방")
        if room["role"] not in ("A", "B"):
            raise ValueError("방의 담당 역할을 확인하세요.")
        for field in ("name", "station", "action", "description", "clue"):
            _text(room[field], 1200 if field in ("description", "clue") else 120, field)
    if len({room["role"] for room in rooms}) != 2 or len({room["name"].strip() for room in rooms}) != 2:
        raise ValueError("서로 다른 두 역할과 방이 필요합니다.")

    puzzle = game["puzzle"]
    require_fields(puzzle, "name instruction sequence key answer hint", "퍼즐")
    for field in ("name", "instruction", "hint"):
        _text(puzzle[field], 120 if field == "name" else 1200, field)
    expected = decode_observations(puzzle["key"], puzzle["sequence"])
    if puzzle["answer"] != expected:
        raise ValueError("관찰 자료로 계산한 암호와 저장된 정답이 다릅니다.")
    public_text = [game["title"], game["briefing"], game["objective"], puzzle["name"],
                   puzzle["instruction"], puzzle["hint"]]
    for room in rooms:
        public_text.extend(room[field] for field in ("name", "description", "station", "action", "clue"))
    if any(re.search(rf"(?<!\d){expected}(?!\d)", text) for text in public_text):
        raise ValueError("탈출하기 전의 설명에 정답 숫자가 포함되어 있습니다.")
    return game


def decode_observations(key, sequence):
    """Return the exact three-digit solution implied by the two records."""
    _three_entries(key, "해독표")
    _three_entries(sequence, "관측 순서")
    digits = {}
    for entry in key:
        require_fields(entry, "symbol digit", "해독표")
        _text(entry["symbol"], 32, "기호")
        if type(entry["digit"]) is not str or not re.fullmatch(r"[0-9]", entry["digit"]):
            raise ValueError("기호에는 한 자리 숫자가 대응해야 합니다.")
        digits[entry["symbol"]] = entry["digit"]
    for symbol in sequence:
        _text(symbol, 32, "관측 기호")
    unique_symbols = {unicodedata.normalize("NFKC", symbol).strip().casefold() for symbol in digits}
    if len(unique_symbols) != 3 or len(set(digits.values())) != 3:
        raise ValueError("해독표의 기호와 숫자는 각각 중복 없이 세 종류여야 합니다.")
    if set(sequence) != set(digits):
        raise ValueError("관측 순서와 해독표의 기호가 일치해야 합니다.")
    if list(digits) == sequence:
        raise ValueError("해독표의 나열 순서와 관측 순서는 달라야 합니다.")
    return "".join(digits[symbol] for symbol in sequence)


def new_progress(revision):
    return {
        "revision": revision, "role": "A", "holding": False, "scanned": False,
        "solved": False, "escaped": [], "wrong": 0,
    }


def apply_action(progress, game, action, role, code=""):
    """Apply a player action at the current station of a solo or co-op expedition."""
    solo = game.get("player_count", 2) == 1
    if role not in ("A", "B"):
        return "조사할 장소를 다시 선택해 주세요."
    if solo and progress["escaped"]:
        return "이미 탈출했습니다."
    if action == "switch":
        progress["role"] = role
        return ""
    if role != progress["role"]:
        return "지금 보고 있는 방에서 조작해 주세요."
    if role in progress["escaped"]:
        return "이 역할은 이미 탈출했습니다."
    if action == "escape":
        if not progress["solved"]:
            return "잠금장치의 암호를 먼저 해독하세요."
        progress["escaped"].append(role)
        return "탈출 완료." if solo else f"{role} 탈출 완료."
    if progress["solved"]:
        return "출구가 열렸습니다."
    if action == "hold" and role == "A":
        progress["holding"] = True
        if solo:
            return "해독표를 기록했습니다. 다음 장소로 이동하세요."
        return "A의 장치가 켜졌습니다. 해독표를 확인하고 B의 방으로 전환하세요."
    if action == "release" and role == "A" and not solo:
        progress["holding"] = False
        return "A의 장치를 껐습니다."
    if not progress["holding"]:
        if solo:
            return "첫 장소에서 해독표를 먼저 조사하세요."
        return "A가 장치를 작동시켜야 신호가 들어옵니다."
    if action == "scan" and role == "B":
        progress["scanned"] = True
        if solo:
            return "관측 순서를 기록했습니다. 보관한 해독표와 대조하세요."
        return "관측 순서를 기록했습니다. A의 해독표와 대조하세요."
    if action == "solve" and role == "B":
        if not progress["scanned"]:
            return "이곳의 장치에서 관측 순서를 먼저 읽으세요."
        if not re.fullmatch(r"[0-9]{3}", code):
            return "암호는 세 자리 숫자입니다."
        if code != game["puzzle"]["answer"]:
            progress["wrong"] += 1
            return "암호가 맞지 않습니다. 관측 순서대로 해독표를 다시 읽어보세요."
        progress["solved"] = True
        return "암호가 맞습니다. 출구가 열렸습니다." if solo else "암호가 맞습니다. 두 방의 출구가 열렸습니다."
    return "지금 있는 장소에서 할 수 있는 행동을 선택해 주세요."

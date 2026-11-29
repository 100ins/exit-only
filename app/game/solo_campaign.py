"""Validate solo campaign drafts and derive puzzle results from their clues."""

import re
import unicodedata

from .expedition import require_fields
from .generation import EXTRA_ACTION


ART_SLOTS = ("arrival", "observatory", "engineering", "dock")
PUZZLE_KINDS = ("sequence", "code", "choice")
AMBIENCE = ("calm", "fault", "restored")
FOCUS = ("porthole", "samples", "machinery", "submersible")
DEPTH = ("shallow", "deep", "abyss")
LIGHT = ("cool", "warm", "signal")
ROOM_ARCHITECTURES = ("theater", "stone", "industrial", "greenhouse", "city")


def _text(value, limit, location, *, optional=False):
    if type(value) is not str:
        raise ValueError(f"{location}은 텍스트여야 합니다.")
    value = value.strip()
    if len(value) > limit or (not value and not optional):
        raise ValueError(f"{location}은 {limit}자 이내로 입력해야 합니다.")
    if any(unicodedata.category(char).startswith("C") and char not in "\n\t" for char in value):
        raise ValueError(f"{location}에 표시할 수 없는 문자가 있습니다.")
    return value


def _identity(label):
    return " ".join(unicodedata.normalize("NFKC", label).casefold().split())


def _label(value, limit, location):
    label = " ".join(_text(value, limit, location).split())
    if "|" in _identity(label):
        raise ValueError(f"{location}에는 세로줄 문자를 쓸 수 없습니다.")
    return label


def _items(value, count, location):
    if type(value) is not list or len(value) != count:
        raise ValueError(f"{location}에 항목이 {count}개 필요합니다.")
    return value


def _enum(value, allowed, location):
    if value not in allowed:
        raise ValueError(f"{location}에 지원하지 않는 값이 있습니다.")
    return value


def _validate_look(look, location):
    require_fields(look, "art tint accent ambience focus depth light", location)
    for key in ("tint", "accent"):
        if type(look[key]) is not str or not re.fullmatch(r"#[0-9a-fA-F]{6}", look[key]):
            raise ValueError(f"{location}의 {key}에는 여섯 자리 HEX 색이 필요합니다.")
    return {
        **look,
        "art": _enum(look["art"], ART_SLOTS, location),
        "ambience": _enum(look["ambience"], AMBIENCE, location),
        "focus": _enum(look["focus"], FOCUS, location),
        "depth": _enum(look["depth"], DEPTH, location),
        "light": _enum(look["light"], LIGHT, location),
    }


def _validate_object(item, location):
    require_fields(item, "label x y observation", location)
    if type(item["x"]) is not int or not 12 <= item["x"] <= 88:
        raise ValueError(f"{location}의 가로 좌표는 12~88 사이의 정수여야 합니다.")
    if type(item["y"]) is not int or not 18 <= item["y"] <= 78:
        raise ValueError(f"{location}의 세로 좌표는 18~78 사이의 정수여야 합니다.")
    return {
        **item,
        "label": _label(item["label"], 32, f"{location} 이름"),
        "observation": _text(item["observation"], 480, f"{location} 관찰"),
    }


def _clue_labels(values, count, options, location):
    labels = []
    names = {_identity(option): option for option in options}
    for value in _items(values, count, location):
        key = _identity(_label(value, 32, location))
        if key not in names:
            raise ValueError(f"{location}에 장치에서 찾을 수 없는 이름이 있습니다.")
        labels.append(names[key])
    if len(set(labels)) != count:
        raise ValueError(f"{location} 이름이 중복됐습니다.")
    return labels


def _validate_puzzle(puzzle, location):
    require_fields(puzzle, "kind device instruction hint options clues success", location)
    kind = _enum(puzzle["kind"], (*PUZZLE_KINDS, "exit"), location)
    result = {
        "kind": kind,
        "device": _label(puzzle["device"], 70, f"{location} 장치"),
        "instruction": _text(puzzle["instruction"], 250, f"{location} 조작 안내"),
        "hint": _text(puzzle["hint"], 250, f"{location} 힌트", optional=kind == "exit"),
        "success": _text(puzzle["success"], 480, f"{location} 조작 결과"),
        "options": [],
        "clues": [],
    }
    if kind == "exit":
        for field in ("options", "clues"):
            _items(puzzle[field], 0, f"{location} {field}")
        return result

    options = [
        _label(value, 32, f"{location} 선택지")
        for value in _items(puzzle["options"], 4, f"{location} 선택지")
    ]
    if len({_identity(option) for option in options}) != 4:
        raise ValueError(f"{location} 선택지 이름은 서로 달라야 합니다.")
    first, second = _items(puzzle["clues"], 2, f"{location} 단서")
    if kind == "sequence":
        first = _clue_labels(first, 2, options, f"{location} 앞 순서")
        second = _clue_labels(second, 1, options, f"{location} 끝 순서")
        if second[0] in first:
            raise ValueError(f"{location}의 순서에는 기호가 세 종류 있어야 합니다.")
    elif kind == "code":
        first = _clue_labels(first, 3, options, f"{location} 관측 기록")
        second = [
            _text(value, 1, f"{location} 식별 숫자")
            for value in _items(second, 4, f"{location} 식별 숫자표")
        ]
        if any(not re.fullmatch(r"[0-9]", digit) for digit in second) or len(set(second)) != 4:
            raise ValueError(f"{location}에는 서로 다른 한 자리 숫자 네 개가 필요합니다.")
    else:
        first = _clue_labels(first, 2, options, f"{location} 첫 조건")
        second = _clue_labels(second, 2, options, f"{location} 다음 조건")
        if len(set(first) & set(second)) != 1:
            raise ValueError(f"{location}에서 두 조건에 맞는 선택지는 한 개여야 합니다.")
    result.update(options=options, clues=[first, second])
    return result


def solution(puzzle):
    """Produce the accepted answer from a validated puzzle, never from model prose."""
    kind = puzzle["kind"]
    if kind == "exit":
        return ""
    first, second = puzzle["clues"]
    if kind == "sequence":
        return "|".join(first + second)
    if kind == "code":
        numbers = dict(zip(puzzle["options"], second))
        return "".join(numbers[label] for label in first)
    return next(label for label in first if label in second)


def evidence(puzzle, index):
    """Render the observation from one inspected object without adding hidden facts."""
    if puzzle["kind"] == "exit":
        return []
    rows = puzzle["clues"][index]
    if puzzle["kind"] == "code" and index == 1:
        return [f"{label} · {digit}" for label, digit in zip(puzzle["options"], rows)]
    return list(rows)


def _validate_prose(fields, location, puzzle=None):
    answer = solution(puzzle) if puzzle and puzzle["kind"] == "code" else None
    for value in fields:
        value = unicodedata.normalize("NFKC", value)
        if EXTRA_ACTION.search(value):
            raise ValueError(f"{location}에 실행할 수 없는 조작 안내가 있습니다.")
        if answer and re.search(rf"(?<!\d){answer}(?!\d)", value):
            raise ValueError(f"{location}의 문장에 암호가 직접 표시되어 있습니다.")


def _validate_scene(scene, position):
    location = f"{position}번째 장면"
    require_fields(scene, "title goal description look objects puzzle", location)
    puzzle = _validate_puzzle(scene["puzzle"], f"{location} 퍼즐")
    object_count = 0 if puzzle["kind"] == "exit" else 2
    items = [
        _validate_object(item, f"{location} 단서 {index}")
        for index, item in enumerate(_items(scene["objects"], object_count, f"{location} 조사 대상"), 1)
    ]
    if items:
        first, second = items
        if _identity(first["label"]) == _identity(second["label"]):
            raise ValueError(f"{location}의 조사 대상 이름은 서로 달라야 합니다.")
        if abs(first["x"] - second["x"]) < 16 and abs(first["y"] - second["y"]) < 15:
            raise ValueError(f"{location}의 조사 지점을 서로 떨어뜨려야 합니다.")

    validated = {
        "title": _label(scene["title"], 70, f"{location} 이름"),
        "goal": _text(scene["goal"], 160, f"{location} 목표"),
        "description": _text(scene["description"], 700, f"{location} 상황"),
        "look": _validate_look(scene["look"], f"{location} 시각 설정"),
        "objects": items,
        "puzzle": puzzle,
    }
    _validate_prose((
        validated["title"], validated["goal"], validated["description"],
        puzzle["device"], puzzle["instruction"], puzzle["hint"],
        *(item[field] for item in items for field in ("label", "observation")),
    ), location, puzzle)
    return validated


def compile_campaign(draft):
    """Return validated scenes and observations, omitting any generated answer key."""
    require_fields(draft, "title hook goal ending scenes", "1인 게임")
    scenes = [
        _validate_scene(scene, position)
        for position, scene in enumerate(_items(draft["scenes"], 4, "1인 게임 장면"), 1)
    ]
    if {scene["puzzle"]["kind"] for scene in scenes[:3]} != set(PUZZLE_KINDS) or scenes[3]["puzzle"]["kind"] != "exit":
        raise ValueError("첫 세 장면에 서로 다른 퍼즐을 넣고 마지막 장면을 탈출로 설정해야 합니다.")
    if len({_identity(scene["title"]) for scene in scenes}) != 4:
        raise ValueError("네 장면의 이름은 서로 달라야 합니다.")
    if {scene["look"]["art"] for scene in scenes} != set(ART_SLOTS) or scenes[-1]["look"]["art"] != "dock":
        raise ValueError("네 장면에 서로 다른 배경 장면을 지정해야 합니다.")
    campaign = {
        "title": _label(draft["title"], 70, "게임 제목"),
        "hook": _text(draft["hook"], 700, "게임 도입"),
        "goal": _text(draft["goal"], 160, "게임 목표"),
        "ending": _text(draft["ending"], 1000, "게임 결말"),
        "scenes": scenes,
    }
    public_setup = (campaign["title"], campaign["hook"], campaign["goal"])
    # The overview is visible before any room. In particular it cannot give away a room's code.
    code_puzzle = next(scene["puzzle"] for scene in scenes if scene["puzzle"]["kind"] == "code")
    _validate_prose(public_setup, "게임 도입", code_puzzle)
    return campaign


def _picture_box(value, location):
    box = _items(value, 4, location)
    if any(type(point) is not int or not 0 <= point <= 1000 for point in box):
        raise ValueError(f"{location}에는 이미지에 대한 0~1000 정수 좌표가 필요합니다.")
    top, left, bottom, right = box
    if top >= bottom or left >= right:
        raise ValueError(f"{location}에 올바른 조사 영역을 지정해야 합니다.")
    return box


def compile_story_room(draft, *, picture=False):
    """Fit a custom setting and its evidence into the two-station room."""
    require_fields(draft, "title hook goal ending appearance sequence decision exit", "이야기 방")
    appearance = draft["appearance"]
    require_fields(appearance, "architecture tint accent", "방의 배경")
    architecture = _enum(appearance["architecture"], ROOM_ARCHITECTURES, "방의 형태")
    look = _validate_look({"art": "arrival", "ambience": "calm", "focus": "porthole", "depth": "deep",
                           "light": "warm", "tint": appearance["tint"], "accent": appearance["accent"]},
                          "방의 배경")
    game = {
        "title": _label(draft["title"], 70, "게임 제목"),
        "hook": _text(draft["hook"], 420, "게임 도입"),
        "goal": _text(draft["goal"], 160, "게임 목표"),
        "ending": _text(draft["ending"], 420, "게임 결말"),
        "scenes": [],
    }
    _validate_prose((game["hook"], game["goal"]), "게임 도입")

    for position, (field, kind, sizes) in enumerate((
        ("sequence", "sequence", (2, 1)), ("decision", "choice", (2, 2)),
    ), 1):
        station = draft[field]
        where = f"{position}번째 장치"
        require_fields(station, "title description goal device options records hint success", where)
        options = [_label(label, 22, f"{where} 선택지")
                   for label in _items(station["options"], 4, f"{where} 선택지")]
        records = _items(station["records"], 2, f"{where} 기록")
        objects, clues, boxes = [], [], []
        for index, (record, count) in enumerate(zip(records, sizes)):
            fields = "object observation entries box" if picture else "object observation entries"
            require_fields(record, fields, f"{where} 기록")
            entries = _items(record["entries"], count, f"{where} 기록 항목")
            if any(type(entry) is not int or not 0 <= entry < len(options) for entry in entries):
                raise ValueError(f"{where} 기록은 선택지 번호를 참조해야 합니다.")
            clues.append([options[entry] for entry in entries])
            x, y = ((24, 52), (76, 63))[index]
            if picture:
                box = _picture_box(record["box"], f"{where}의 조사 영역")
                boxes.append(box)
            objects.append({"label": record["object"], "observation": record["observation"], "x": x, "y": y})
        instruction = ("첫 기록의 두 항목을 순서대로 고르고, 두 번째 기록의 마지막 항목을 넣으세요."
                       if kind == "sequence" else "두 기록에 모두 등장하는 항목을 고르세요.")
        scene = _validate_scene({
            "title": station["title"], "description": station["description"], "goal": station["goal"],
            "look": look, "objects": objects,
            "puzzle": {"kind": kind, "device": station["device"], "instruction": instruction,
                       "hint": station["hint"], "success": station["success"], "options": options, "clues": clues},
        }, position)
        for item, box in zip(scene["objects"], boxes):
            item["box"] = box
        game["scenes"].append(scene)

    exit_details = draft["exit"]
    require_fields(exit_details, "title description device", "출구")
    game["scenes"].append(_validate_scene({
        "title": exit_details["title"], "description": exit_details["description"],
        "goal": "열린 출구로 나가세요.", "look": {**look, "ambience": "restored"}, "objects": [],
        "puzzle": {"kind": "exit", "device": exit_details["device"], "instruction": "출구가 열렸습니다.",
                   "hint": "", "success": game["ending"], "options": [], "clues": []},
    }, 3))
    return game, architecture

"""Fixed theater evidence interactions and their server-side solutions."""

from copy import deepcopy
import json

from .theater_layout import ROOMS, theater_location


_INSPECTIONS = {
    (0, 0): {
        "kind": "optics",
        "title": "객석 검광기",
        "lead": "검수 카드와 같은 빛무늬가 생기면 덮개가 풀린다. 필름은 좌우로 옮기거나 사분의 일 바퀴씩 돌릴 수 있다.",
        "mask": [1, 3, 5, 6, 7, 8, 10, 11, 13, 14, 16, 18, 19, 21, 23],
        "film": [[0, 0], [0, 2], [1, 0], [1, 1], [2, 1]],
        "pattern": [7, 13, 16, 18],
        "answer": [1, 2],
    },
    (0, 1): {
        "kind": "align",
        "title": "찢어진 대본 귀퉁이",
        "lead": "연출팀이 찢어진 자리에 같은 기호를 찍었다. 가장자리의 기호가 서로 닿도록 시작에서 끝까지 이어 붙이자.",
        "start": "시작",
        "end": "끝",
        "pieces": [
            {"left": "◇", "right": "△", "label": "먹이 번진 큐"},
            {"left": "시작", "right": "●", "label": "연출팀 검인"},
            {"left": "△", "right": "끝", "label": "무대 그림의 끝"},
            {"left": "●", "right": "◇", "label": "대본 중앙 접힘"},
        ],
        "answer": [1, 3, 0, 2],
    },
    (0, 2): {
        "kind": "weights",
        "title": "조정실 통로 인양기",
        "lead": "추를 걸면 발판이 기울어진다. 줄이 축에서 떨어진 거리가 서로 달라 같은 무게를 걸어도 수평이 되지 않는다.",
        "weights": [1, 2, 3, 4, 5],
        "arms": [2, 3],
        "requires": (0, 1),
        "answer": [2, 1, 2, 1, 0],
    },
}


def visible_inspection_index(state):
    if not state or state["stage"] != 0 or state["solved"] or state["finished"]:
        return None
    index = ROOMS[theater_location(state)].get("object")
    return index if index not in state["inspected"] else None


def inspection_for(stage, index):
    return deepcopy(_INSPECTIONS.get((stage, index)))


def inspection_position(definition, attempt):
    if type(attempt) is not list or len(attempt) != len(definition["answer"]) or any(
            type(item) is not int for item in attempt):
        return False
    if definition["kind"] == "optics":
        return 0 <= attempt[0] <= 2 and 0 <= attempt[1] <= 3
    if definition["kind"] == "weights":
        return all(0 <= position <= 2 for position in attempt)
    return set(attempt) == set(range(len(definition["pieces"])))


def read_inspection_position(definition, value):
    try:
        attempt = json.loads(value) if len(value) <= 256 else None
    except (ValueError, RecursionError):
        return None
    return attempt if inspection_position(definition, attempt) else None

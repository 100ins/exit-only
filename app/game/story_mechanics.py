"""Validate the physical controls used by the story-room campaign."""

from collections import deque
from hashlib import sha256
import json

from .solo_campaign import solution
from .theater_water import water_configuration, water_run_complete


_WIDTH = 5
_HEIGHT = 4
_DIRECTIONS = "NESW"
_OFFSETS = ((-1, 0), (0, 1), (1, 0), (0, -1))
_SPINE = (
    ("WES", 3),
    ("NES", 1),
    ("NES", 1),
    ("NE", 2),
)


def _circuit(options):
    # Vary the fixed bridge and the starting orientations for each story's equipment.
    seed = sha256("\n".join(options).encode("utf-8")).digest()
    tiles = []
    for row, (ports, turns) in enumerate(_SPINE):
        tiles.append({"ports": ["E", "W"] if row == 0 else [], "turns": 0, "fixed": True})
        tiles.append({"ports": list(ports), "turns": turns, "fixed": False})
        bridge = seed[row] % 3
        for branch in range(3):
            fixed = branch == bridge
            turns = 0 if fixed else 1 + 2 * (seed[4 + 3 * row + branch] % 2)
            tiles.append({"ports": ["E", "W"], "turns": turns, "fixed": fixed})
    return {
        "kind": "circuit",
        "options": options,
        "width": _WIDTH,
        "height": _HEIGHT,
        "tiles": tiles,
        "inlet": {"index": 0, "side": "W"},
        "targets": [{"index": (row + 1) * _WIDTH - 1, "side": "E", "option": row}
                    for row in range(_HEIGHT)],
    }


def mechanism_for(puzzle):
    kind = puzzle["kind"]
    if kind == "sequence":
        return {"kind": "patch", "options": puzzle["options"], "socket_count": len(puzzle.get("answer", (0, 1, 2)))}
    if kind == "choice":
        board = _circuit(puzzle["options"])
        board["output_count"] = len(puzzle.get("answer", (0,)))
        return board
    if kind == "water":
        return water_configuration()
    if kind == "exit":
        return {"kind": "latch", "winch": puzzle.get("winch", False)}
    return None


def trace_circuit(board, rotations):
    """Return option indices reached through reciprocal ports from the inlet."""
    tiles = board["tiles"]
    width, height = board["width"], board["height"]
    if len(rotations) != len(tiles) or any(
            type(turns) is not int or not 0 <= turns <= 3 or
            (tile["fixed"] and turns != tile["turns"])
            for tile, turns in zip(tiles, rotations)):
        return set()

    ports = [
        {(_DIRECTIONS.index(side) + turns) % 4 for side in tile["ports"]}
        for tile, turns in zip(tiles, rotations)
    ]
    inlet = board["inlet"]
    if _DIRECTIONS.index(inlet["side"]) not in ports[inlet["index"]]:
        return set()

    powered = {inlet["index"]}
    waiting = deque(powered)
    while waiting:
        index = waiting.popleft()
        row, col = divmod(index, width)
        for direction in ports[index]:
            dr, dc = _OFFSETS[direction]
            next_row, next_col = row + dr, col + dc
            if not (0 <= next_row < height and 0 <= next_col < width):
                continue
            adjacent = next_row * width + next_col
            if adjacent not in powered and (direction + 2) % 4 in ports[adjacent]:
                powered.add(adjacent)
                waiting.append(adjacent)

    return {
        target["option"] for target in board["targets"]
        if target["index"] in powered and _DIRECTIONS.index(target["side"]) in ports[target["index"]]
    }


def route_for_option(puzzle, option):
    """Route power to a specified output, regardless of the story's solution."""
    return route_for_outputs(puzzle, (option,))


def route_for_outputs(puzzle, outputs):
    """Return rotations for any requested set of outputs on the branching board."""
    outputs = tuple(outputs)
    if not outputs or any(type(option) is not int or not 0 <= option < _HEIGHT for option in outputs):
        raise ValueError("회로 출력 번호를 확인해 주세요.")
    board = mechanism_for(puzzle)
    rotations = [tile["turns"] for tile in board["tiles"]]
    final = max(outputs)
    rotations[1] = 1
    if 0 in outputs:
        rotations[1] = 0 if final else 2
    for row in range(1, final + 1):
        if row == final:
            turns = 3 if row < _HEIGHT - 1 else 0
        else:
            turns = 0 if row in outputs else 2
        rotations[row * _WIDTH + 1] = turns
    for row in outputs:
        start = row * _WIDTH + 2
        rotations[start : start + 3] = [0, 0, 0]
    return rotations


def operate_mechanism(puzzle, state, action, value):
    """Check a submitted control position and keep its validated configuration."""
    mechanism = mechanism_for(puzzle)
    actions = {"patch": "story_patch", "circuit": "story_route", "water": "story_water", "latch": "story_latch"}
    if mechanism is None or action != actions[mechanism["kind"]]:
        return "현재 장치에서 사용할 수 없는 조작이에요."
    if state["solved"] or state["finished"]:
        return ""
    if action == "story_water":
        if not water_run_complete(value):
            return "잠금핀이 아직 풀리지 않았어요. 충전 중 수위와 전력을 확인해 주세요."
        state["solved"] = True
        return ""
    required_records = puzzle.get("required_records", 2)
    if action != "story_latch" and (not state["panel"] or set(state["inspected"]) != set(range(required_records))):
        return ("조사 지점 두 곳의 기록을 모두 확인하고 장치를 열어 주세요." if required_records == 2 else
                "조사 지점의 기록을 모두 확인하고 장치를 열어 주세요.")

    try:
        attempt = json.loads(value) if len(value) <= 256 else None
    except (TypeError, ValueError, RecursionError):
        attempt = None
    if type(attempt) is not list or any(type(item) is not int for item in attempt):
        return "장치의 입력이 올바르지 않아요."

    if action == "story_patch":
        options = mechanism["options"]
        count = mechanism["socket_count"]
        if len(attempt) != count or len(set(attempt)) != count or any(not 0 <= item < len(options) for item in attempt):
            return ("서로 다른 케이블 세 개를 소켓에 연결해 주세요." if count == 3 else
                    f"서로 다른 케이블을 단자 {count}개에 연결해 주세요.")
        state["mechanism_attempt"] = attempt
        if "answer" in puzzle and attempt != puzzle["answer"]:
            return "조명 순서가 맞지 않아요. 빠져야 할 케이블과 조명 사이의 간격을 다시 확인해 주세요."
        if "answer" not in puzzle and "|".join(options[item] for item in attempt) != solution(puzzle):
            return "조명 순서가 맞지 않아요. 기록의 처음과 마지막 순서를 다시 확인해 주세요."
    elif action == "story_route":
        tiles = mechanism["tiles"]
        if len(attempt) != len(tiles) or any(
                not 0 <= turns <= 3 or (tile["fixed"] and turns != tile["turns"])
                for tile, turns in zip(tiles, attempt)):
            return "회전할 수 있는 부품의 방향을 다시 확인해 주세요."
        state["mechanism_attempt"] = attempt
        powered = trace_circuit(mechanism, attempt)
        if not powered:
            return "출력까지 전기가 흐르지 않아요. 켜진 회로가 끊기는 곳을 찾아보세요."
        if "answer" in puzzle:
            if len(powered) != mechanism["output_count"]:
                return f"장치 {mechanism['output_count']}개에만 동시에 전원을 보내 주세요."
            if powered != set(puzzle["answer"]):
                return "연결은 됐지만 안전 조건이 맞지 않아요. 전류 합계와 차단 구역을 다시 대조해 주세요."
        elif len(powered) > 1:
            return "전기가 여러 장치로 흐르고 있어요. 필요한 장치 하나에만 공급해 주세요."
        elif powered != {puzzle["options"].index(solution(puzzle))}:
            return "기록의 두 조건을 모두 충족하는 장치로 전력을 보내 주세요."
    else:
        expected = [100, 100, 100] if mechanism["winch"] else [100, 100]
        if len(attempt) != len(expected) or any(not 0 <= item <= 100 for item in attempt):
            return "출구의 걸쇠와 레버를 다시 확인해 주세요."
        state["mechanism_attempt"] = attempt
        if attempt[:2] != expected[:2]:
            return "걸쇠를 올리고 레버를 끝까지 당겨 주세요."
        if attempt != expected:
            return "권양기를 더 감아서 셔터를 끝까지 올려 주세요."
        state["finished"] = True
        return ""

    state["solved"] = True
    return ""

"""Hand-authored puzzles and spoiler-safe hint topics for the fixed theater."""

import json
from itertools import permutations

from .theater_layout import RECORDINGS
from .theater_water import water_configuration


FIXED_REFERENCE = "theater:final-cue-v2"
FIXED_TITLE = "막이 오르지 않았다"

_BLUE = "청색 후광"
_TEST = "백색 작업등"
_AMBER = "황색 상부등"
_RED = "적색 핀조명"
_GREEN = "녹색 유도등"
_PURPLE = "보라색 바닥등"
_CABLES = (_BLUE, _TEST, _AMBER, _RED, _GREEN, _PURPLE)


def _patch_answer():
    answers = []
    for order in permutations(name for name in _CABLES if name != _TEST):
        position = {name: index for index, name in enumerate(order)}
        if (
            position[_GREEN] == position[_BLUE] + 1
            and position[_PURPLE] == position[_AMBER] + 2
            and position[_GREEN] < position[_AMBER]
            and position[_GREEN] < position[_RED] < position[_PURPLE]
        ):
            answers.append([_CABLES.index(name) for name in order])
    if len(answers) != 1:
        raise ValueError("폐극장 조명 기록에서 하나의 배선 순서를 결정할 수 없습니다.")
    return answers[0]


def _record(label, observation, rows, x, y):
    return {"label": label, "observation": observation, "rows": rows, "x": x, "y": y}


def water_hint_controls(raw):
    """Read the gauge snapshot for advice only. The game still validates the full run."""
    if not raw or len(raw) > 160:
        return None
    try:
        controls = json.loads(raw)
    except (ValueError, RecursionError):
        return None
    if not isinstance(controls, dict) or set(controls) != {"water", "allocation", "charge", "running"}:
        return None
    rules = water_configuration()
    limits = {"water": 100, "allocation": rules["capacity"], "charge": rules["hold_ticks"]}
    if (type(controls["running"]) is not bool or any(
            type(controls[key]) is not int or not 0 <= controls[key] <= maximum for key, maximum in limits.items())):
        return None
    if controls["charge"] and controls["water"] > rules["safe_water"]:
        return None
    return controls


def inspection_feedback(definition, positions):
    """Describe the first visible issue without using the solution."""
    kind = definition["kind"]
    if kind == "optics":
        shift, turns = positions
        lit = set()
        for row, column in definition["film"]:
            for _ in range(turns):
                row, column = column, 2 - row
            cell = (row + 1) * 5 + column + shift
            if cell in definition["mask"]:
                lit.add(cell)
        target = set(definition["pattern"])
        if lit == target:
            return "optics_ready", "지금 투사면과 검수 카드의 불빛이 모두 겹쳐요. 이 상태에서 ‘검수 확인’을 누르세요."
        missing = target - lit
        cell = min(missing or lit - target)
        row, column = cell // 5 + 1, cell % 5 + 1
        if missing:
            return (f"optics_missing_{cell}", f"검수 카드의 {row}행 {column}열에는 불빛이 있는데 지금 투사면에는 없어요. "
                    "회전하거나 위치를 한 칸씩 옮겨 그 칸에 불빛이 들어오는지 보세요.")
        return (f"optics_extra_{cell}", f"투사면의 {row}행 {column}열에 검수 카드에 없는 빛이 들어와요. "
                "해당 칸이 가려지는 필름 방향을 찾아보세요.")
    if kind == "align":
        pieces = [definition["pieces"][position] for position in positions]
        if pieces[0]["left"] != definition["start"]:
            return "script_first", "지금 첫 칸에는 ‘시작’ 표시가 없어요. 왼쪽 가장자리에 ‘시작’이라고 적힌 조각을 첫 칸에 놓으세요."
        for slot, (left, right) in enumerate(zip(pieces, pieces[1:]), start=1):
            if left["right"] != right["left"]:
                return (f"script_seam_{slot}", f"{slot}번 조각의 오른쪽은 {left['right']}인데 그다음 조각의 왼쪽은 "
                        f"{right['left']}예요. 왼쪽 표식이 {left['right']}인 조각을 바로 다음 칸으로 옮겨 보세요.")
        return "script_ready", "첫 조각부터 마지막 조각까지 가장자리 표식이 이어졌어요. ‘이대로 복원’을 눌러 대본을 복원하세요."
    if 5 in definition["weights"] and positions[definition["weights"].index(5)]:
        return "weight_return", "젖은 대본에 고리가 휜 5kg 추가 나와요. 그 추부터 보관대로 돌려놓고 나머지 네 개를 써 보세요."
    counts = [positions.count(side) for side in (1, 2)]
    if counts != [2, 2]:
        return (f"weight_counts_{counts[0]}_{counts[1]}", f"지금 객석 줄에는 {counts[0]}개, 무대 줄에는 {counts[1]}개가 걸렸어요. "
                "수정표에 적힌 대로 양쪽에 두 개씩 건 뒤 기울기를 보세요.")
    moments = [
        arm * sum(weight for weight, position in zip(definition["weights"], positions) if position == side)
        for side, arm in enumerate(definition["arms"], start=1)
    ]
    if moments[0] != moments[1]:
        heavier = "객석" if moments[0] > moments[1] else "무대"
        return (f"weight_{moments[0]}_{moments[1]}", f"축에서의 거리까지 곱하면 객석 쪽은 {moments[0]}, 무대 쪽은 {moments[1]}이에요. "
                f"추 개수는 유지하면서, {heavier} 쪽의 무거운 추를 반대쪽의 가벼운 추와 바꿔 보세요.")
    return "weight_ready", "양쪽 추 개수와 무게 조건을 맞췄고 발판도 수평이에요. ‘발판 올리기’를 누르세요."


def patch_feedback(cables):
    positions = {name: slot for slot, name in enumerate(cables, start=1) if name is not None}
    if _TEST in positions:
        return "patch_test_cable", f"{positions[_TEST]}번 단자의 {_TEST}을 빼 보세요. 수정표에는 시험 전용이라 폭우 큐에서 제외한다고 쓰여 있어요."
    for before, after, distance in ((_BLUE, _GREEN, 1), (_AMBER, _PURPLE, 2)):
        if before in positions and after in positions and positions[after] - positions[before] != distance:
            cue = "바로 다음 단자" if distance == 1 else "한 칸을 건너뛴 다음 단자"
            return (f"patch_distance_{distance}", f"현재 {before}은 {positions[before]}번, {after}은 {positions[after]}번에 있어요. "
                    f"{before} 뒤의 {cue}에 {after}이 있어야 해요. 이 두 케이블부터 확인하세요.")
    for before, after in ((_GREEN, _AMBER), (_GREEN, _RED), (_RED, _PURPLE)):
        if before in positions and after in positions and positions[before] > positions[after]:
            return "patch_sequence", f"현재 {after}이 {before}보다 앞에 있어요. 복전 기록에 적힌 대로 {before}이 먼저 오도록 배치를 살펴보세요."
    if None in cables:
        return "patch_unfilled", "아직 비어 있는 단자가 있어요. 서로 붙어야 하는 두 케이블의 자리를 함께 확보한 뒤, 나머지 세 칸을 수정표 조건에 맞춰 보세요."
    return "patch_ready", "현재 배선에서 세 기록의 조건이 맞아 보여요. 이 상태에서 ‘신호 전송’을 누르세요."


def sound_feedback(offset):
    live_cue, reference_cue = (
        next(tick for tick, cue in track["cues"] if cue == "double") for track in RECORDINGS
    )
    current = reference_cue + offset
    if current == live_cue:
        return "sound_ready", "지금 두 번 울린 종의 봉우리가 같은 세로줄에 있어요. 이 위치에서 ‘동기화 확인’을 누르세요."
    move_left = current > live_cue
    direction = "왼쪽" if move_left else "오른쪽"
    return (f"sound_shift_{'left' if move_left else 'right'}", f"질문할 때 기준 녹음의 두 번 울린 종이 현장 녹음보다 {'오른쪽' if move_left else '왼쪽'}에 있었어요. "
            f"아래쪽 기준 녹음의 {direction} 화살표를 한 칸씩 눌러 두 봉우리를 겹쳐 보세요.")


def water_feedback(controls):
    rules = water_configuration()
    water, allocation, charge, running = (controls[name] for name in ("water", "allocation", "charge", "running"))
    safe, rise, hold = (rules[name] for name in ("safe_water", "rise_rate", "hold_ticks"))
    remaining = hold - charge
    pin = rules["capacity"] - allocation
    if remaining == 0:
        return "water_ready", "잠금핀 진행 막대가 끝까지 찼다면 ‘잠금핀 해제 확정’을 눌러 배전실을 통과하세요."
    if charge and pin >= rules["pin_min"] and water + rise * remaining <= safe and running:
        return "water_keep_pin", "질문할 때 수위에 여유가 있었고 잠금핀이 움직이고 있었어요. 그 상태라면 레버를 그대로 두고 해제 막대가 다 찰 때까지 기다리세요."
    target = safe - rise * hold
    if water > target:
        control = ("펌프 쪽 레버를 그대로 두고" if allocation >= rules["pump_min"] and running
                   else f"펌프에 전력을 {rules['pump_min']}칸 이상 보내고")
        return ("water_drain_further", f"질문할 때 수위는 {water}%였어요. {control} 수위를 {target}% 이하까지 내리세요. "
                "초록불이 켜진 직후엔 잠금핀이 빠지기 전에 수위가 다시 안전선을 넘을 수 있어요.")
    if pin >= rules["pin_min"]:
        next_action = "레버를 그대로 두고" if running else "같은 전력 배분으로 조작을 재개하고"
        return ("water_hold_pin", f"질문할 때 수위는 {water}%였고 잠금핀에 전력이 충분했어요. {next_action} 해제 막대가 끝까지 차는지 보세요.")
    return ("water_switch_pin", f"질문할 때 수위가 {water}%라 안전선까지 여유가 있었어요. 잠금핀에 최소 {rules['pin_min']}칸이 가도록 "
            "레버를 옮기고 해제 막대가 끝까지 찰 때까지 전력을 유지해 보세요.")


def fixed_theater():
    look = {"art": "arrival", "tint": "#573143", "accent": "#f0b785", "ambience": "fault",
            "focus": "machinery", "depth": "deep", "light": "warm"}
    ending = ("셔터 아래로 몸을 낮춰 골목에 들어선다. 빗속에서 감독이 세워둔 비상 유도등만 켜져 있다. "
              "기록의 마지막 장에는 짧은 문장이 남아 있다. ‘마지막 큐는 모두 나간 뒤에.’")
    patch = {
        "title": "막 뒤의 비상 동선",
        "description": "공연은 멈췄지만 오래된 조명 제어반은 보조 전원으로 살아 있다. 객석에서 배전실까지 이어지는 우회로를 찾아야 한다.",
        "goal": "조명 조정실에서 전원을 복구하고 음향실의 방음문을 열어 배전실로 가세요.",
        "look": look,
        "objects": [
            _record("검광기 아래 수정표", "검수 무늬가 맞자 유리 아래에서 감독의 수정표가 드러났다.", [
                f"폭우용 큐 · 왼쪽에서 오른쪽으로. {_AMBER} → ◇ → {_PURPLE}",
                f"◇에는 다른 조명 하나를 넣는다. {_TEST}에는 ‘시험 전용 · 폭우 큐 제외’ 도장이 찍혀 있다.",
                "인양 발판 검수 · 객석 줄과 무대 줄에 각각 추를 두 개 건다.",
            ], 22, 52),
            _record("조감독의 젖은 대본", "맞춰 놓은 대본 조각에 연출팀이 쓰던 큐 약속과 두 조명 이름이 남아 있다.", [
                f"{_BLUE} ↳ {_GREEN}",
                "↳ 표시는 앞 조명이 켜진 직후 바로 잇는 큐다. 사이에 다른 큐를 넣지 않는다.",
                "인양기 정비 · 5kg 추의 고리는 휘었다. 보관대에 남겨 둘 것.",
            ], 48, 25),
            _record("인양 발판의 복전 기록", "발판이 수평으로 올라오자 난간에 끼워 둔 감독의 지시가 보인다.", [
                f"“{_GREEN}이 올라오면 {_AMBER} 차례를 준비해.”",
                f"“{_RED}은 {_GREEN}이 켜지고 나서, {_PURPLE}이 켜지기 전에.”",
            ], 79, 76),
        ],
        "puzzle": {
            "kind": "sequence", "device": "무대 조명 배선반", "options": list(_CABLES),
            "instruction": "기록 세 장을 대조해 사용할 케이블 다섯 개를 골라 왼쪽 단자부터 순서대로 꽂으세요.",
            "hint": "", "success": "무대가 객석 방향부터 차례로 밝아진다. 음향실 테이프 장치에 비상 전원이 들어왔다.",
            "answer": _patch_answer(), "required_records": 3,
        },
        "hint_topics": [
            {"id": "patch_search", "text": "객석 통로에서 소품실과 무대 측면으로 갈 수 있어요. 검광기와 대본으로 기록을 복원한 뒤 인양기에서 함께 써 보세요.", "requires": []},
            {"id": "optics_pattern", "text": "검수 카드의 불빛과 투사면을 같은 행과 같은 열끼리 비교하세요. 먼저 빛이 없는데 켜져야 할 칸 하나를 고르고, 필름을 90° 돌려 그 칸이 켜지는지 확인해 보세요.", "requires": [], "inspection": 0},
            {"id": "optics_search", "text": "필름을 왼쪽에 둔 채 회전 버튼으로 네 방향을 먼저 비교하세요. 맞는 무늬가 없으면 필름을 가운데로 한 칸 옮기고, 같은 방식으로 비교해 보세요.", "requires": [], "inspection": 0},
            {"id": "script_edges", "text": "왼쪽에 ‘시작’이라고 적힌 조각을 첫 칸에, 오른쪽에 ‘끝’이 적힌 조각을 마지막 칸에 놓으세요. 이제 첫 조각의 오른쪽 기호와 같은 왼쪽 기호를 가진 조각을 찾으세요.", "requires": [], "inspection": 1},
            {"id": "script_pair", "text": "두 조각이 맞닿는 경계 한 곳만 보세요. 앞 조각 오른쪽이 ●라면 뒤 조각 왼쪽도 ●여야 해요. 이어지지 않는 첫 자리부터 바꿔 보세요.", "requires": [], "inspection": 1},
            {"id": "weight_access", "text": "인양기를 움직이려면 객석 통로의 검광기와 소품실의 젖은 대본에서 기록을 복원하세요. 두 기록에 추를 거는 조건이 하나씩 있어요.", "requires": [], "inspection": 2, "missing_any": [0, 1]},
            {"id": "weight_arms", "text": "발판이 수평이 되려면 양쪽에서 무게에 축까지의 거리를 곱한 값이 같아야 해요.", "requires": [], "inspection": 2},
            {"id": "weight_records", "text": "수정표에서 양쪽에 걸 추의 개수를, 대본에서 보관대에 남길 추를 확인해 보세요.", "requires": [0, 1], "inspection": 2},
            {"id": "sound_power", "text": "음향실의 테이프 장치에는 비상 전원이 필요해요. 조명 조정실에서 세 기록을 대조해 복전하세요.", "requires": [], "room": "sound", "power": False},
            {"id": "sound_next", "text": "음향실에 비상 전원이 들어왔어요. 조정실 평면도에서 음향실로 가면 테이프 장치를 조작할 수 있어요.", "requires": [], "room": "booth", "power": True},
            {"id": "sound_double", "text": "두 녹음에 모두 있는 짧은 종 두 번이 기준이에요. 위아래 파형에서 두 봉우리가 붙어 있는 구간을 찾아보세요.", "requires": [], "room": "sound", "power": True},
            {"id": "sound_offset", "text": "현장 녹음은 고정돼 있어요. 잡음 기준 녹음의 두 번 울린 종을 현장 녹음과 같은 세로줄에 오도록 옮겨 보세요.", "requires": [], "room": "sound", "power": True},
            {"id": "patch_exclusion", "text": "수정 메모에서 공연 중 쓰지 않는 조명이 있는지 먼저 확인해 보세요. 다섯 단자에 맞춰 후보를 줄일 수 있어요.", "requires": [0]},
            {"id": "patch_gap", "text": "두 조명 사이에 하나가 들어간다면, 두 케이블의 단자 번호 차이는 2예요. 쓸 수 있는 자리 조합을 대본과 대조해 보세요.", "requires": [0]},
            {"id": "patch_adjacent", "text": "대본의 ‘직후’에 해당하는 두 케이블을 붙어 다니는 한 묶음으로 놓고 자리를 생각해 보세요.", "requires": [1]},
            {"id": "patch_order", "text": "복전 기록의 ‘먼저’와 ‘늦게’로 순서를 찾고, 자리 간격을 정한 기록과 대조해 보세요.", "requires": [2]},
            {"id": "patch_attempt", "text": "지금 배선에서 붙어 있어야 할 두 케이블, 사이가 한 칸 비어야 할 두 케이블을 각각 먼저 찾아보세요. 어느 조건이 어긋났는지 하나씩 확인해 보세요.", "requires": [0, 1, 2], "attempt_only": True},
            {"id": "patch_blocks", "text": f"먼저 {_BLUE}·{_GREEN}을 연속한 두 칸으로 묶으세요. {_AMBER}부터 한 칸을 건너 {_PURPLE}까지는 세 칸이에요. 두 묶음에 다섯 칸을 어떻게 나눌지 복전 기록의 선후 조건과 대조해 보세요.", "requires": [0, 1, 2], "room": "booth", "power": False},
        ],
    }
    rules = water_configuration()
    hold_seconds = rules["hold_ticks"] * rules["tick_ms"] / 1_000
    rise_during_hold = rules["rise_rate"] * rules["hold_ticks"]
    water = {
        "title": "물에 잠긴 배전실",
        "description": "닫힌 셔터 아래로 빗물이 밀려든다. 비상 배터리 하나로 배수 펌프와 셔터 잠금핀을 움직여야 한다.",
        "goal": "물이 다시 차오르기 전에 비상 셔터의 잠금핀을 해제하세요.",
        "look": {**look, "art": "engineering", "light": "signal"},
        "objects": [],
        "puzzle": {
            "kind": "water", "device": "셔터 비상 배전반", "options": [],
            "instruction": "전력 분배 레버를 움직이며 수위와 잠금핀 표시를 확인하세요.",
            "hint": "", "success": "비상 셔터의 잠금핀이 빠졌다. 이제 출구 쪽 수동 레버를 조작할 수 있다.",
        },
        "hint_topics": [
            {"id": "water_start", "text": "우선 펌프에 전력을 보내 수위계 눈금이 안전선 아래로 내려가는지 보세요. 전력을 잠금핀에 돌리면 물이 다시 차오르니, 수위가 낮아진 뒤에 전력을 옮길 타이밍이 중요해요.", "requires": []},
            {"id": "water_headroom", "text": f"펌프를 끄면 잠금핀을 유지하는 {hold_seconds:g}초 동안 수위가 {rise_during_hold}%p 다시 올라요. 안전선 {rules['safe_water']}%에서 그만큼을 뺀 수위까지 먼저 배수해 보세요.", "requires": []},
            {"id": "water_safe", "text": "초록불은 현재 수위가 안전선 이하에 있다는 뜻이에요. 잠금핀이 풀릴 때까지 수위가 안전선 이하여야 해요.", "requires": []},
            {"id": "water_capacity", "text": f"비상 배터리의 전력은 총 {rules['capacity']}칸이에요. 펌프에 배정하고 남은 전력은 잠금핀으로 가요.", "requires": []},
            {"id": "water_pump", "text": f"펌프는 전력을 {rules['pump_min']}칸 이상 받을 때 물을 빼요. 펌프가 멈추면 빗물이 다시 차올라요.", "requires": []},
            {"id": "water_pin", "text": f"잠금핀에는 전력 {rules['pin_min']}칸과 안전 수위가 필요해요. 두 조건이 {hold_seconds:g}초 연속 이어지면 잠금핀이 풀려요.", "requires": []},
            {"id": "water_interruption", "text": "잠금핀에 공급되는 전력이 부족해지거나 수위가 안전선을 넘으면 진행 표시가 처음으로 돌아가요.", "requires": []},
            {"id": "water_insufficient", "text": "펌프와 잠금핀을 동시에 가동하려면 배터리가 공급할 수 있는 양보다 많은 전력이 필요해요.", "requires": []},
        ],
    }

    exit_scene = {
        "title": "마지막 셔터",
        "description": "셔터 틈으로 골목의 빛이 들이친다. 안전 걸쇠와 잠금 레버를 풀고 수동 권양기를 감아 셔터를 들어 올려야 한다.",
        "goal": "셔터를 열고 골목으로 나가세요.",
        "look": {**look, "art": "dock", "ambience": "restored"},
        "objects": [],
        "puzzle": {"kind": "exit", "device": "셔터 수동 권양기", "options": [], "hint": "", "winch": True,
                   "instruction": "두 레버를 순서대로 해제하고, 권양기를 눌러 셔터를 끝까지 올리세요.", "success": ending},
    }
    return {
        "title": FIXED_TITLE,
        "hook": "마지막 공연을 앞두고 비가 무대 안까지 들이쳤다. 감독은 사라졌고 비상 셔터는 멈췄다. "
                "무대의 조명을 복구하고, 빗물이 차오르는 배전실에서 셔터의 잠금을 풀어야 한다.",
        "goal": "감독의 기록을 해독하고 비상 셔터를 열어 폐극장에서 탈출하세요.",
        "ending": ending,
        "scenes": [patch, water, exit_scene],
    }, "theater"

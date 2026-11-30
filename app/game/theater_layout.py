"""The theater's walkable plan and the sound-room recording cues."""

ROOMS = {
    "props": {
        "name": "소품실", "links": ("house", "booth"), "object": 1, "label": "젖은 대본",
        "description": "의상 선반 아래 젖은 종이 조각들이 널브러져 있다. 모서리마다 검인이 찍혀 있다.",
    },
    "booth": {
        "name": "조명 조정실", "links": ("props", "wing", "sound"),
        "description": "희미하게 깜박이는 배선반 앞에 야간 복전 기록을 끼워 두는 자리가 있다.",
    },
    "sound": {
        "name": "음향실", "links": ("house", "booth"),
        "description": "방음문 앞의 테이프 장치에 현장 녹음과 잡음 기준 녹음이 꽂혀 있다.",
    },
    "house": {
        "name": "객석 통로", "links": ("props", "wing", "sound"), "object": 0, "label": "검광기",
        "description": "비가 새는 객석엔 작은 검광기만 켜져 있다. 유리 아래에 감독의 메모가 끼워져 있다.",
    },
    "wing": {
        "name": "무대 측면", "links": ("house", "booth"), "object": 2, "label": "추 인양기",
        "description": "기울어진 통로 위로 철제 추가 흔들린다. 발판이 수평이어야 조정실 문까지 닿는다.",
    },
}

# (tick, audible/visible signal). Only the double bell is the director's sync cue.
RECORDINGS = (
    {"name": "현장 녹음", "cues": [(1, "rain"), (3, "bell"), (6, "double"), (8, "voice"), (10, "bell")]},
    {"name": "잡음 기준 녹음", "cues": [(2, "rain"), (5, "bell"), (9, "double"), (12, "bell")]},
)
RECORDING_SHIFT_LIMIT = 4
DIRECTOR_RECORDING = "막 뒤 통로는 침수됐어. 음향실 방음문의 아래 걸쇠를 풀고 계단을 내려가. 배전실 비상 배터리는 살아 있어."


def theater_location(state):
    return state.get("theater_location", "house")


def theater_layout(state):
    current = theater_location(state)
    power_on = state.get("theater_power", False)
    inspected = state["inspected"]
    booth_open = 2 in inspected
    completed_rooms = {
        key: "기록 복원 완료" for key, room in ROOMS.items() if room.get("object") in inspected
    }
    if power_on:
        completed_rooms["booth"] = "음향실 전원 복구"
    if state.get("theater_sound_open"):
        completed_rooms["sound"] = "녹음 동기화 완료"
    reachable = []
    for room in ROOMS[current]["links"]:
        if room == "booth" and not booth_open:
            continue
        if {room, current} == {"booth", "sound"} and not power_on:
            continue
        reachable.append(room)
    return {
        "current": current, "room": ROOMS[current], "rooms": ROOMS, "reachable": reachable,
        "booth_open": booth_open, "power_on": power_on, "panel_here": current == "booth" and not power_on,
        "completed_rooms": completed_rooms,
    }


def walk_theater(state, target):
    layout = theater_layout(state)
    if target not in layout["reachable"]:
        if target == "booth" and not layout["booth_open"]:
            return "기울어진 인양 발판이 조명 조정실 입구를 막고 있어요."
        return "평면도에서 열려 있고 지금 위치와 연결된 통로를 이용하세요."
    state["theater_location"] = target
    for key in ("active_inspection", "inspection_draft", "assistant_exchange", "assistant_question"):
        state.pop(key, None)
    return ""


def recording_offset(value):
    try:
        offset = int(value)
    except (ValueError, TypeError):
        return None
    if -RECORDING_SHIFT_LIMIT <= offset <= RECORDING_SHIFT_LIMIT:
        return offset
    return None


def match_recordings(state, value):
    if theater_location(state) != "sound" or not state.get("theater_power"):
        return "음향실 장비를 쓰려면 조명 조정실에서 비상 전원을 복구하세요."
    offset = recording_offset(value)
    if offset is None:
        return "잡음 기준 녹음의 위치를 다시 확인하세요."
    state["theater_sound_offset"] = offset
    field_cue, reference_cue = (next(tick for tick, signal in track["cues"] if signal == "double")
                                for track in RECORDINGS)
    if field_cue != reference_cue + offset:
        return "파형이 어긋나 잡음이 남아 있어요. 두 번 짧게 울린 종의 위치를 겹쳐 보세요."
    state["theater_sound_open"] = True
    state["solved"] = True
    return ""

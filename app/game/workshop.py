"""Validate and execute declarative interactions for the fixed workshop room."""

from collections import defaultdict, deque
import re


OBJECTS = {
    "locker": "장비함",
    "cable": "정비 케이블",
    "lever": "수동 레버",
    "rail": "고정 난간",
    "battery": "예비 배터리",
    "panel": "해치 제어판",
    "hatch": "탈출 해치",
}

STATE_OPTIONS = {
    "locker": ("closed", "open"),
    "cable": ("stowed", "loose", "attached", "bridged"),
    "lever": ("idle", "held", "secured"),
    "battery": ("stowed", "charged", "connected", "wedged"),
    "panel": ("offline", "powered"),
    "exit": ("inside", "mechanical", "electrical"),
}

INITIAL_STATE = {key: values[0] for key, values in STATE_OPTIONS.items()}

_OBJECT_EFFECTS = {
    "locker": {"locker", "cable", "battery"},
    "cable": {"cable", "lever", "battery", "panel"},
    "lever": {"cable", "lever", "battery"},
    "rail": {"cable", "lever"},
    "battery": {"battery", "panel", "cable", "lever"},
    "panel": {"battery", "panel", "cable"},
    "hatch": {"exit"},
}

_ADJACENT_STATES = {
    "cable": {"stowed": {"loose"}, "loose": {"stowed", "attached", "bridged"},
              "attached": {"loose"}, "bridged": {"loose"}},
    "lever": {"idle": {"held"}, "held": {"idle", "secured"},
              "secured": {"idle", "held"}},
    "battery": {"stowed": {"charged"}, "charged": {"stowed", "connected", "wedged"},
                "connected": {"charged"}, "wedged": {"charged"}},
    "exit": {"inside": {"mechanical", "electrical"}},
}

_ACTION_KEYS = {"id", "object", "label", "description", "result", "requires", "effects"}
_ACTION_ID = re.compile(r"[a-z][a-z0-9]*(?:_[a-z0-9]+)*", re.ASCII)
_ESCAPE_METHODS = ("mechanical", "electrical")
_MIN_ROUTE_LENGTH = 3
_MAX_ROUTE_LENGTH = 8


class WorkshopError(ValueError):
    """An invalid generated room or unavailable player action."""


def initial_state():
    return INITIAL_STATE.copy()


def escape_method(state):
    method = state["exit"]
    return method if method in _ESCAPE_METHODS else None


def _requirements(action, state):
    return [
        {"key": key, "expected": value, "actual": state[key]}
        for key, value in action["requires"].items()
        if state[key] != value
    ]


def _transition_error(action, before, after):
    changes = action["effects"]
    for key, transitions in _ADJACENT_STATES.items():
        if key in changes and after[key] not in transitions.get(before[key], ()):
            return "현재 장비 상태에서 바로 할 수 없는 조작이야."

    for item in ("cable", "battery"):
        if item not in changes or "stowed" not in (before[item], after[item]):
            continue
        if action["object"] != "locker" or after["locker"] != "open":
            return "장비함이 열려 있어야 물건을 꺼내거나 넣을 수 있어."

    if action["object"] == "locker" and any(
        key in changes and "stowed" not in (before[key], after[key])
        for key in ("cable", "battery")
    ):
        return "장비함에서는 물건을 꺼내거나 넣을 수 있어."

    if before["lever"] != "held" and (
        changes.get("cable") == "attached" or changes.get("battery") == "wedged"
    ):
        return "레버를 먼저 당겨야 고정할 수 있어."

    anchor_in_use = after["cable"] == "attached" or after["battery"] == "wedged"
    if after["lever"] == "secured" and not anchor_in_use:
        return "레버를 고정할 물건이 필요해."
    if after["lever"] == "idle" and anchor_in_use:
        return "고정한 물건을 먼저 풀어야 레버를 놓을 수 있어."

    if after["battery"] != "connected" and (
        after["panel"] == "powered" or after["cable"] == "bridged"
    ):
        return "이 조작에는 제어판에 연결된 배터리가 필요해."

    method = escape_method(after)
    if method == "mechanical" and after["lever"] != "secured":
        return "해치로 가려면 당긴 레버를 고정해야 해."
    if method == "electrical" and after["panel"] != "powered":
        return "해치를 열려면 제어판에 전원이 들어와야 해."
    return None


def _try_action(action, state):
    if escape_method(state):
        return None, [], "이미 정거장을 탈출했어."

    blocked = _requirements(action, state)
    if blocked:
        return None, blocked, None

    updated = {**state, **action["effects"]}
    failure = _transition_error(action, state, updated)
    if failure:
        return None, [], failure
    return updated, [], None


def available_actions(candidate, state):
    actions = []
    for action in candidate["actions"]:
        updated, blocked, failure = _try_action(action, state)
        actions.append({**action, "available": updated is not None, "blocked": blocked,
                        "failure": failure})
    return actions


def perform_action(candidate, state, action_id):
    for action in candidate["actions"]:
        if action["id"] != action_id:
            continue
        updated, _, failure = _try_action(action, state)
        if updated is None:
            raise WorkshopError(failure or "아직 이 조작을 할 수 있는 상태가 아니야.")
        return updated
    raise WorkshopError("이 방에서 할 수 있는 조작을 골라 줘.")


def _validate_facts(facts, path):
    if not isinstance(facts, dict) or not facts:
        raise WorkshopError(f"{path}에 장비 상태를 지정해야 해.")
    for key, value in facts.items():
        if key not in STATE_OPTIONS or value not in STATE_OPTIONS[key]:
            raise WorkshopError(f"{path}에 지원하지 않는 장비 상태가 있어.")


def _validate_action(action, seen_ids):
    if not isinstance(action, dict) or set(action) != _ACTION_KEYS:
        raise WorkshopError("조작의 필수 항목이 빠졌거나 지원하지 않는 항목이 있어.")

    action_id = action["id"]
    if not isinstance(action_id, str) or len(action_id) > 48 or not _ACTION_ID.fullmatch(action_id):
        raise WorkshopError("조작 ID에는 영문 소문자, 숫자, 밑줄을 사용할 수 있어.")
    if action_id in seen_ids:
        raise WorkshopError(f"조작 ID가 중복됐어. {action_id}")

    subject = action["object"]
    if not isinstance(subject, str) or subject not in OBJECTS:
        raise WorkshopError(f"이 방에 있는 물건을 조작 대상으로 지정해 줘. {action_id}")

    for key, limit in (("label", 60), ("description", 240), ("result", 240)):
        value = action[key]
        if not isinstance(value, str) or not value.strip() or len(value) > limit:
            raise WorkshopError(f"{action_id}의 {key}에 1~{limit}자 설명이 필요해.")

    requires = action["requires"]
    effects = action["effects"]
    _validate_facts(requires, action_id + ".requires")
    _validate_facts(effects, action_id + ".effects")
    if not effects.keys() <= _OBJECT_EFFECTS[subject]:
        raise WorkshopError(f"대상 물건으로 바꿀 수 없는 상태가 있어. {action_id}")
    if any(key not in requires or requires[key] == value for key, value in effects.items()):
        raise WorkshopError(f"바꾸는 상태마다 변경 전 상태를 따로 지정해야 해. {action_id}")

    seen_ids.add(action_id)


def _world_key(state):
    return tuple(state[key] for key in STATE_OPTIONS)


def _reachable_worlds(candidate):
    start = _world_key(INITIAL_STATE)
    pending = deque([start])
    seen = {start}
    graph = defaultdict(list)
    incoming = defaultdict(list)
    terminal = set()
    used_actions = set()
    while pending:
        node = pending.popleft()
        state = dict(zip(STATE_OPTIONS, node))
        if escape_method(state):
            terminal.add(node)
            continue

        for action in candidate["actions"]:
            updated, _, _ = _try_action(action, state)
            if updated is None:
                continue
            target = _world_key(updated)
            graph[node].append((action["id"], target))
            incoming[target].append(node)
            used_actions.add(action["id"])
            if target not in seen:
                seen.add(target)
                pending.append(target)

    return graph, incoming, seen, terminal, used_actions


def _find_independent_route(graph, method):
    start = _world_key(INITIAL_STATE)
    pending = deque([(start, [])])
    visited = {start}
    while pending:
        node, path = pending.popleft()
        state = dict(zip(STATE_OPTIONS, node))
        if escape_method(state) == method:
            return path
        if len(path) >= _MAX_ROUTE_LENGTH:
            continue

        for action_id, target in graph[node]:
            if target in visited:
                continue
            next_state = dict(zip(STATE_OPTIONS, target))
            if method == "mechanical" and next_state["battery"] == "connected":
                continue
            if method == "electrical" and next_state["lever"] != "idle":
                continue
            visited.add(target)
            pending.append((target, [*path, action_id]))
    return None


def validate_workshop(candidate):
    """Verify both short routes and ensure a player can recover from every reachable state."""
    if not isinstance(candidate, dict) or set(candidate) != {"actions"}:
        raise WorkshopError("방 설계에는 actions 목록이 필요해.")
    actions = candidate["actions"]
    if not isinstance(actions, list) or not 6 <= len(actions) <= 18:
        raise WorkshopError("이 방에는 조작이 6개 이상 18개 이하로 필요해.")

    seen_ids = set()
    for action in actions:
        _validate_action(action, seen_ids)

    graph, incoming, seen, terminal, used_actions = _reachable_worlds(candidate)
    if seen_ids != used_actions:
        unavailable = ", ".join(sorted(seen_ids - used_actions))
        raise WorkshopError(f"플레이 중 실행할 수 없는 조작이 있어. {unavailable}")

    routes = {}
    for method in _ESCAPE_METHODS:
        route = _find_independent_route(graph, method)
        if route is None or len(route) < _MIN_ROUTE_LENGTH:
            raise WorkshopError(f"독립적으로 완주할 수 있는 3~8단계 탈출 경로가 필요해. {method}")
        routes[method] = route

    pending = deque(terminal)
    recoverable = set(terminal)
    while pending:
        for predecessor in incoming[pending.popleft()]:
            if predecessor not in recoverable:
                recoverable.add(predecessor)
                pending.append(predecessor)
    if seen != recoverable:
        raise WorkshopError("조작 순서에 따라 탈출할 방법이 사라지는 상태가 있어.")

    return {"routes": routes, "reachable_states": len(seen)}

"""Execute generated equipment interactions in the fixed pressure-lock bay."""

from collections import defaultdict, deque
import re

from .workshop import WorkshopError


OBJECTS = {
    "locker": "정비 보관함",
    "hatch": "탈출 해치",
    "console": "해치 제어판",
    "rail": "고정 난간",
    "lever": "수동 해제 레버",
    "valve": "평형 밸브",
    "relay": "전력 중계기",
    "pump": "압력 평형 펌프",
    "log": "정비 기록",
    "cable": "다목적 케이블",
    "battery": "예비 배터리",
    "wrench": "정비 렌치",
    "fuse": "예비 퓨즈",
}
TOOL_TARGETS = {
    "cable": ("rail", "relay", "console", "pump"),
    "battery": ("lever", "relay", "console", "pump"),
    "wrench": ("lever", "valve"),
    "fuse": ("relay", "console"),
}
TOOLS = tuple(TOOL_TARGETS)
STATE_OPTIONS = {
    "locker": ("closed", "open"),
    "lever": ("idle", "held", "secured"),
    "valve": ("closed", "open"),
    "pressure": ("unequal", "equal"),
    "relay": ("offline", "online"),
    "pump": ("off", "running"),
    "console": ("offline", "online"),
    "hatch": ("locked", "mechanical", "electrical"),
    "exit": ("inside", "mechanical", "electrical"),
    **{tool: ("stowed", "carried", *targets) for tool, targets in TOOL_TARGETS.items()},
}
INITIAL_STATE = {key: options[0] for key, options in STATE_OPTIONS.items()}
MIN_ACTIONS = 12
MAX_ACTIONS = 28
MIN_ROUTE_LENGTH = 6
MAX_ROUTE_LENGTH = 12
MAX_REACHABLE_STATES = 4500

_DEVICE_EFFECTS = {
    "locker": {"locker", *TOOLS},
    "rail": {"lever"},
    "lever": {"lever"},
    "valve": {"valve", "pressure"},
    "pump": {"pump", "pressure"},
    "relay": {"relay"},
    "console": {"console"},
    "hatch": {"hatch", "exit"},
}
_ACTION_KEYS = {"id", "label", "object", "tool", "description", "result", "requires", "effects"}
_ACTION_ID = re.compile(r"[a-z][a-z0-9]*(?:_[a-z0-9]+)*", re.ASCII)
_METHODS = ("mechanical", "electrical")


def initial_state():
    return INITIAL_STATE.copy()


def escape_method(state):
    return state["exit"] if state["exit"] in _METHODS else None


def _position_error(action, before, after):
    target = action["object"]
    changed_tools = action["effects"].keys() & TOOL_TARGETS.keys()
    if target == "locker" and changed_tools:
        item = next(iter(changed_tools))
        if (before["locker"] != "open" or before[item] != "stowed"
                or after[item] != "carried"):
            return "열린 보관함에서 보관 중인 장비를 꺼낼 수 있어."
    elif changed_tools:
        item = action["tool"]
        if {before[item], after[item]} != {"carried", target}:
            return "손에 든 장비를 연결하거나 이 장치에서 회수할 수 있어."
    return None


def _lever_error(before, after):
    anchors = sum((after["cable"] == "rail", after["battery"] == "lever", after["wrench"] == "lever"))
    applied_anchor = any(after[item] == target and before[item] != target
                         for item, target in (("cable", "rail"), ("battery", "lever"), ("wrench", "lever")))
    if applied_anchor and before["lever"] != "held":
        return "레버를 먼저 당겨야 장비로 고정할 수 있어."
    if before["lever"] == "idle" and after["lever"] == "secured":
        return "레버를 먼저 당겨야 해."
    if anchors > 1 or (anchors and after["lever"] == "idle"):
        return "레버 고정 장비를 먼저 회수해."
    if after["lever"] == "secured" and anchors != 1:
        return "당긴 레버를 붙들 고정 장비가 필요해."
    return None


def _pressure_error(action, before, after):
    target = action["object"]
    if before["valve"] != "open" and after["valve"] == "open":
        if action["tool"] != "wrench" and after["wrench"] != "valve":
            return "밸브를 여는 데 정비 렌치가 필요해."
    if before["pressure"] == after["pressure"]:
        return None
    if after["pressure"] != "equal":
        return "평형이 된 격실의 압력은 유지돼."
    if (target == "valve" and after["valve"] == "open") or (
            target == "pump" and after["pump"] == "running"):
        return None
    return "열린 평형 밸브나 작동 중인 펌프가 필요해."


def _power_error(state):
    relay_online = state["relay"] == "online"
    if relay_online and state["battery"] != "relay":
        return "중계기에 전원을 공급할 배터리가 필요해."
    if state["pump"] == "running" and not (
            state["battery"] == "pump" or (relay_online and state["cable"] == "pump")):
        return "펌프에 전원을 공급해야 해."
    if state["console"] == "online" and not (
            state["battery"] == "console"
            or (relay_online and (state["cable"] == "console" or state["fuse"] == "console"))):
        return "제어판에 전원을 공급해야 해."
    return None


def _hatch_error(before, after):
    method = after["hatch"]
    if method != "locked":
        if before["hatch"] not in ("locked", method):
            return "해제 방식을 바꾸려면 해치를 먼저 잠가야 해."
        if after["pressure"] != "equal":
            return "해치를 해제하려면 양쪽 압력을 맞춰야 해."
        if method == "mechanical" and after["lever"] != "secured":
            return "수동 해치를 열려면 레버를 고정해 둬야 해."
        if method == "electrical" and after["console"] != "online":
            return "해치를 전기로 해제하려면 제어판이 켜져 있어야 해."
    if escape_method(after) and (before["hatch"] != after["hatch"] or method != after["exit"]):
        return "해치를 해제한 뒤 통과할 수 있어."
    return None


def _try_action(action, state):
    if escape_method(state):
        return None, [], "이미 정거장을 탈출했어."
    blocked = [{"key": key, "expected": value, "actual": state[key]}
               for key, value in action["requires"].items() if state[key] != value]
    if blocked:
        return None, blocked, None

    updated = {**state, **action["effects"]}
    failure = (_position_error(action, state, updated)
               or _lever_error(state, updated)
               or _pressure_error(action, state, updated)
               or _power_error(updated)
               or _hatch_error(state, updated))
    return (None, [], failure) if failure else (updated, [], None)


def available_actions(candidate, state):
    actions = []
    for action in candidate["actions"]:
        updated, blocked, failure = _try_action(action, state)
        actions.append({**action, "available": updated is not None, "blocked": blocked, "failure": failure})
    return actions


def perform_action(candidate, state, action_id):
    action = next((action for action in candidate["actions"] if action["id"] == action_id), None)
    if action is None:
        raise WorkshopError("이 격실에서 할 수 있는 행동을 골라 줘.")
    updated, _, failure = _try_action(action, state)
    if updated is None:
        raise WorkshopError(failure or "아직 이 행동의 조건이 맞지 않아.")
    return updated


def _validate_text(value, limit, field):
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise WorkshopError(f"{field}에는 1~{limit}자의 문구가 필요해.")


def _validate_facts(facts, field):
    if not isinstance(facts, dict) or not facts:
        raise WorkshopError(f"{field}에 장비 상태를 지정해야 해.")
    if any(key not in STATE_OPTIONS or value not in STATE_OPTIONS[key] for key, value in facts.items()):
        raise WorkshopError(f"{field}에 지원하지 않는 장비 상태가 있어.")


def _validate_action(action, seen):
    if not isinstance(action, dict) or set(action) != _ACTION_KEYS:
        raise WorkshopError("행동의 필수 항목이 빠졌거나 지원하지 않는 항목이 있어.")
    action_id, target, tool = action["id"], action["object"], action["tool"]
    if (not isinstance(action_id, str) or len(action_id) > 48
            or not _ACTION_ID.fullmatch(action_id) or action_id in seen):
        raise WorkshopError("각 행동에는 서로 다른 영문 소문자 ID가 필요해.")
    if not isinstance(target, str) or target not in _DEVICE_EFFECTS:
        raise WorkshopError(f"행동할 수 있는 장치가 아니야. {action_id}")
    if tool is not None and (not isinstance(tool, str) or target not in TOOL_TARGETS.get(tool, ())):
        raise WorkshopError(f"이 장치에 도구를 사용할 수 없어. {action_id}")
    for key, limit in (("label", 65), ("description", 250), ("result", 250)):
        _validate_text(action[key], limit, f"{action_id}.{key}")

    requires, effects = action["requires"], action["effects"]
    _validate_facts(requires, f"{action_id}.requires")
    _validate_facts(effects, f"{action_id}.effects")
    if tool is not None and requires.get(tool) not in ("carried", target):
        raise WorkshopError(f"도구를 들고 있거나 이 장치에 설치된 상태가 필요해. {action_id}")
    allowed_effects = _DEVICE_EFFECTS[target] | ({tool} if tool else set())
    if not effects.keys() <= allowed_effects:
        raise WorkshopError(f"이 장치로 바꿀 수 없는 상태가 있어. {action_id}")
    if target == "locker" and len(effects) != 1:
        raise WorkshopError(f"수납함을 열기와 물건 하나를 꺼내기는 별도 행동이야. {action_id}")
    if any(key not in requires or requires[key] == value for key, value in effects.items()):
        raise WorkshopError(f"효과에 바뀔 상태와 그 전 상태를 함께 지정해 줘. {action_id}")
    if "exit" in effects and effects["exit"] not in _METHODS:
        raise WorkshopError(f"탈출 행동에는 통과 방식을 지정해 줘. {action_id}")
    seen.add(action_id)


def _state_key(state):
    return tuple(state[key] for key in STATE_OPTIONS)


def _reachable_worlds(candidate):
    start = _state_key(INITIAL_STATE)
    graph, incoming = defaultdict(list), defaultdict(list)
    terminal, seen, used_actions = set(), {start}, set()
    pending = deque([start])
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
            target = _state_key(updated)
            graph[node].append((action["id"], target))
            incoming[target].append(node)
            used_actions.add(action["id"])
            if target in seen:
                continue
            seen.add(target)
            if len(seen) > MAX_REACHABLE_STATES:
                raise WorkshopError("이 설계의 장비 상태 조합이 너무 많아 검증할 수 없어.")
            pending.append(target)
    return graph, incoming, seen, terminal, used_actions


def _independent_route(graph, method):
    start = _state_key(INITIAL_STATE)
    pending = deque([(start, [])])
    seen = {start}
    while pending:
        node, path = pending.popleft()
        if dict(zip(STATE_OPTIONS, node))["exit"] == method:
            return path
        if len(path) >= MAX_ROUTE_LENGTH:
            continue
        for action_id, target in graph.get(node, ()):
            if target in seen:
                continue
            next_state = dict(zip(STATE_OPTIONS, target))
            if method == "mechanical" and (next_state["console"] != "offline" or next_state["hatch"] == "electrical"):
                continue
            if method == "electrical" and (next_state["lever"] != "idle" or next_state["hatch"] == "mechanical"):
                continue
            seen.add(target)
            pending.append((target, [*path, action_id]))
    return None


def _recoverable_states(incoming, terminal):
    pending = deque(terminal)
    recoverable = set(terminal)
    while pending:
        for predecessor in incoming[pending.popleft()]:
            if predecessor not in recoverable:
                recoverable.add(predecessor)
                pending.append(predecessor)
    return recoverable


def validate_workshop(candidate):
    """Verify two independent escapes and rule out irreversible failures."""
    if not isinstance(candidate, dict) or set(candidate) != {"actions", "observations"}:
        raise WorkshopError("정비실 설계에는 행동 목록과 조사 단서가 필요해.")
    actions, observations = candidate["actions"], candidate["observations"]
    if not isinstance(actions, list) or not MIN_ACTIONS <= len(actions) <= MAX_ACTIONS:
        raise WorkshopError(f"행동은 {MIN_ACTIONS}개 이상 {MAX_ACTIONS}개 이하여야 해.")
    if not isinstance(observations, dict) or set(observations) != OBJECTS.keys():
        raise WorkshopError("모든 물건과 장치에 각각의 조사 단서가 필요해.")
    for key, value in observations.items():
        _validate_text(value, 300, f"observations.{key}")
    seen_ids = set()
    for action in actions:
        _validate_action(action, seen_ids)

    graph, incoming, states, terminal, used_actions = _reachable_worlds(candidate)
    if seen_ids != used_actions:
        raise WorkshopError("어떤 플레이에서도 실행할 수 없는 행동이 있어. "
                            + ", ".join(sorted(seen_ids - used_actions)))

    routes = {}
    for method in _METHODS:
        route = _independent_route(graph, method)
        if route is None or len(route) < MIN_ROUTE_LENGTH:
            raise WorkshopError(
                f"독립적으로 완주하는 {MIN_ROUTE_LENGTH}~{MAX_ROUTE_LENGTH}단계 경로가 필요해. {method}"
            )
        routes[method] = route
    if _recoverable_states(incoming, terminal) != states:
        raise WorkshopError("장비를 잘못 조작하면 탈출할 방법이 사라지는 상태가 있어.")

    direct_uses = {action["id"]: (action["tool"], action["object"]) for action in actions
                   if action["tool"] and action["requires"][action["tool"]] == "carried"}
    targets = {tool: set() for tool in TOOLS}
    for tool, target in direct_uses.values():
        targets[tool].add(target)
    if all(len(options) < 2 for options in targets.values()):
        raise WorkshopError("두 개 이상의 장치에 실제로 쓸 수 있는 도구가 필요해.")

    mechanical_uses, electrical_uses = (
        {direct_uses[action_id] for action_id in routes[method] if action_id in direct_uses}
        for method in _METHODS
    )
    if not mechanical_uses or not electrical_uses or mechanical_uses == electrical_uses:
        raise WorkshopError("두 경로 모두 도구를 사용하고 서로 다른 조합을 써야 해.")

    return {"routes": routes, "reachable_states": len(states),
            "tool_targets": {tool: sorted(options) for tool, options in targets.items()}}

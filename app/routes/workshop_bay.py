import hashlib
import json
import secrets
from functools import lru_cache
from pathlib import Path

from flask import Blueprint, current_app, jsonify, render_template, request, session, url_for

from ..game.workshop_bay import (
    OBJECTS, TOOLS, WorkshopError, available_actions, initial_state, perform_action, validate_workshop,
)


workshop_bay = Blueprint("workshop_bay", __name__, url_prefix="/workshop/bay")
SESSION_KEY = "workshop_bay_run"

STATE_LABELS = {
    "stowed": "장비함 안", "carried": "소지 중", "closed": "닫힘", "open": "열림",
    "idle": "복귀 위치", "held": "당겨진 상태", "secured": "고정됨", "unequal": "압력 불균형",
    "equal": "압력 균형", "offline": "전원 꺼짐", "online": "전원 들어옴", "off": "정지",
    "running": "가동 중", "locked": "잠김", "mechanical": "수동 해제", "electrical": "전기 해제",
    "inside": "격실 내부",
}


@lru_cache(maxsize=4)
def read_bay(raw, source):
    payload = json.loads(raw)
    game = payload
    model = None
    if source != "sample":
        if not isinstance(payload, dict) or payload.get("source") != source:
            raise WorkshopError("Gemini 게시 데이터에 출처 표시가 필요해요.")
        game = payload.get("game")
        model = payload.get("model")
        if not isinstance(model, str) or not model.strip():
            raise WorkshopError("Gemini 모델 정보가 빠져 있어요.")
    validate_workshop(game)
    return game, hashlib.sha256(raw).hexdigest(), source, model


def load_bay():
    instance = Path(current_app.instance_path)
    for filename, source in (("workshop_bay_gemini.json", "gemini"),
                             ("workshop_bay_adapted.json", "gemini_adapted")):
        try:
            return read_bay((instance / filename).read_bytes(), source)
        except FileNotFoundError:
            pass
        except (OSError, ValueError) as error:
            current_app.logger.warning("Workshop bay publication unavailable (%s)", type(error).__name__)
    fallback = Path(current_app.root_path) / "ai/examples/workshop_bay.json"
    return read_bay(fallback.read_bytes(), "sample")


def new_run(blueprint_id):
    return {"blueprint": blueprint_id, "revision": secrets.token_hex(12),
            "state": initial_state(), "record": [], "moves": 0}


def bay_run(blueprint_id):
    run = session.get(SESSION_KEY)
    if not run or run["blueprint"] != blueprint_id:
        run = session[SESSION_KEY] = new_run(blueprint_id)
    return run


def describe_blocker(item):
    key, expected = item["key"], item["expected"]
    if expected in OBJECTS:
        return f"{OBJECTS[key]}을(를) {OBJECTS[expected]}에 연결해야 합니다."
    subject = OBJECTS.get(key, {"pressure": "격실 압력", "exit": "현재 위치"}.get(key, key))
    return f"{subject} 상태가 ‘{STATE_LABELS.get(expected, expected)}’이어야 합니다."


def public_view(game, run, source, model, message=""):
    actions = []
    for action in available_actions(game, run["state"]):
        missing = [describe_blocker(item) for item in action["blocked"]]
        if action["failure"] and not missing:
            missing.append(action["failure"])
        summary = {field: action[field] for field in
                   ("id", "object", "tool", "label", "description", "available")}
        actions.append({**summary, "missing": list(dict.fromkeys(missing))})
    all_actions = {action["id"]: action for action in game["actions"]}
    return {
        "source": source, "model": model, "state": run["state"], "revision": run["revision"],
        "tools": list(TOOLS), "moves": run["moves"], "actions": actions, "message": message,
        "objects": {key: {"label": name, "description": game["observations"][key]}
                    for key, name in OBJECTS.items()},
        "record": [{"label": all_actions[action_id]["label"], "result": all_actions[action_id]["result"]}
                   for action_id in run["record"]],
    }


@workshop_bay.get("")
def index():
    game, blueprint_id, source, model = load_bay()
    return render_template("workshop_bay.html",
                           initial=public_view(game, bay_run(blueprint_id), source, model),
                           action_url=url_for(".act"), reset_url=url_for(".reset"))


@workshop_bay.post("/action")
def act():
    game, blueprint_id, source, model = load_bay()
    run = bay_run(blueprint_id)
    data = request.get_json(silent=True)
    if not isinstance(data, dict) or not isinstance(data.get("action_id"), str):
        return jsonify(public_view(game, run, source, model, "조작할 장치를 다시 선택하세요.")), 400
    if data.get("revision") != run["revision"]:
        return jsonify(public_view(game, run, source, model, "최신 격실 상태를 다시 불러왔습니다.")), 409
    action_id = data["action_id"]
    try:
        state = perform_action(game, run["state"], action_id)
    except WorkshopError as error:
        return jsonify(public_view(game, run, source, model, str(error))), 422
    action = next(step for step in game["actions"] if step["id"] == action_id)
    run = session[SESSION_KEY] = {
        **run, "revision": secrets.token_hex(12), "state": state, "moves": run["moves"] + 1,
        "record": [*run["record"], action_id][-18:],
    }
    return jsonify(public_view(game, run, source, model, action["result"]))


@workshop_bay.post("/reset")
def reset():
    game, blueprint_id, source, model = load_bay()
    run = bay_run(blueprint_id)
    data = request.get_json(silent=True)
    if not isinstance(data, dict) or data.get("revision") != run["revision"]:
        return jsonify(public_view(game, run, source, model, "최신 격실 상태를 다시 불러왔습니다.")), 409
    run = session[SESSION_KEY] = new_run(blueprint_id)
    return jsonify(public_view(game, run, source, model, "비상등이 켜지고 격실 장비가 초기 위치로 돌아왔습니다."))

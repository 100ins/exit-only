import hashlib
import json
import secrets
from functools import lru_cache
from pathlib import Path

from flask import Blueprint, current_app, jsonify, render_template, request, session, url_for

from ..game.workshop import (
    WorkshopError, available_actions, initial_state, perform_action, validate_workshop,
)


workshop = Blueprint("workshop", __name__, url_prefix="/workshop")
SESSION_KEY = "workshop_run"
OBJECTS = [
    {"id": "hatch", "label": "탈출 해치", "description": "비상 수동 레버와 전기 제어판이 달려 있다. 잠금이 풀리면 해치를 지나 정거장을 나갈 수 있다."},
    {"id": "lever", "label": "수동 해제 레버", "description": "당기는 동안 해치가 풀린다. 손을 떼면 스프링이 레버를 원래 위치로 되돌린다."},
    {"id": "rail", "label": "정비 난간", "description": "레버 가까이 붙은 금속 난간. 레버가 당겨졌을 때도 손이 닿는다."},
    {"id": "panel", "label": "해치 제어판", "description": "화면은 꺼져 있지만 아래쪽 비상 전원 단자는 멀쩡하다."},
    {"id": "locker", "label": "정비 보관함", "description": "점검 도구와 예비 전원을 보관하는 함. 손잡이를 당겨 열 수 있다."},
    {"id": "cable", "label": "고정 케이블", "description": "두 지점 사이를 연결할 수 있는 정비용 케이블. 한쪽 끝에 고리가 있다."},
    {"id": "battery", "label": "예비 배터리", "description": "해치 제어판과 같은 규격의 비상 전원이다. 충전 표시등이 켜져 있다."},
]
STATE_HINTS = {
    ("locker", "open"): "정비 보관함을 먼저 열어야 해요.",
    ("locker", "closed"): "정비 보관함이 닫혀 있어야 해요.",
    ("cable", "loose"): "케이블을 꺼내서 준비해야 해요.",
    ("cable", "attached"): "케이블이 장치에 연결돼 있어야 해요.",
    ("cable", "bridged"): "케이블로 전원 회로를 연결해야 해요.",
    ("lever", "idle"): "레버가 원래 위치에 있어야 해요.",
    ("lever", "held"): "레버를 먼저 당겨야 해요.",
    ("lever", "secured"): "레버가 당겨진 상태로 고정돼 있어야 해요.",
    ("battery", "charged"): "예비 배터리를 꺼내야 해요.",
    ("battery", "connected"): "예비 배터리를 연결해야 해요.",
    ("battery", "wedged"): "배터리를 레버에 끼워 고정해야 해요.",
    ("panel", "powered"): "제어판에 전원이 들어와야 해요.",
}


@lru_cache(maxsize=4)
def read_blueprint(raw, source):
    payload = json.loads(raw)
    game = payload
    model = None
    if source == "gemini":
        if not isinstance(payload, dict) or payload.get("source") != "gemini":
            raise WorkshopError("Gemini 게시 파일 형식이 잘못됐습니다.")
        model = payload.get("model")
        game = payload.get("game")
        if not isinstance(model, str) or not model.strip():
            raise WorkshopError("Gemini 모델 이름이 빠졌습니다.")
    validate_workshop(game)
    return game, hashlib.sha256(raw).hexdigest(), source, model


def load_blueprint():
    generated = Path(current_app.instance_path) / "workshop_gemini.json"
    try:
        return read_blueprint(generated.read_bytes(), "gemini")
    except FileNotFoundError:
        pass
    except (OSError, ValueError) as error:
        current_app.logger.warning("Workshop generated game unavailable (%s)", type(error).__name__)
    sample = Path(current_app.root_path) / "ai/examples/deep_sea_workshop.json"
    return read_blueprint(sample.read_bytes(), "sample")


def new_run(blueprint_id):
    return {"blueprint": blueprint_id, "revision": secrets.token_hex(12), "state": initial_state()}


def public_view(game, run, source, model, message=""):
    actions = []
    for action in available_actions(game, run["state"]):
        missing = [STATE_HINTS.get((item["key"], item["expected"]),
                                   "현재 장치 상태에서 시도할 수 없어요.")
                   for item in action["blocked"]]
        if action["failure"] and not missing:
            missing.append(action["failure"])
        actions.append({field: action[field] for field in ("id", "label", "object", "description", "available")})
        actions[-1]["missing"] = list(dict.fromkeys(missing))
    return {
        "state": run["state"], "revision": run["revision"], "objects": OBJECTS,
        "actions": actions, "source": source, "model": model, "message": message,
    }


@workshop.get("")
def index():
    game, blueprint_id, source, model = load_blueprint()
    run = session.get(SESSION_KEY)
    if not run or run["blueprint"] != blueprint_id:
        run = session[SESSION_KEY] = new_run(blueprint_id)
    return render_template("workshop.html", initial=public_view(game, run, source, model),
                           action_url=url_for(".act"), reset_url=url_for(".reset"))


@workshop.post("/action")
def act():
    game, blueprint_id, source, model = load_blueprint()
    run = session.get(SESSION_KEY)
    if not run or run["blueprint"] != blueprint_id:
        run = session[SESSION_KEY] = new_run(blueprint_id)
    data = request.get_json(silent=True)
    if not isinstance(data, dict) or not isinstance(data.get("action_id"), str):
        return jsonify(public_view(game, run, source, model, "행동을 다시 선택해 주세요.")), 400
    if data.get("revision") != run["revision"]:
        return jsonify(public_view(game, run, source, model, "현재 장치 상태를 다시 불러왔어요.")), 409
    try:
        state = perform_action(game, run["state"], data["action_id"])
    except WorkshopError as error:
        return jsonify(public_view(game, run, source, model, str(error))), 422
    action = next(action for action in game["actions"] if action["id"] == data["action_id"])
    run = session[SESSION_KEY] = {**run, "revision": secrets.token_hex(12), "state": state}
    return jsonify(public_view(game, run, source, model, action["result"]))


@workshop.post("/reset")
def reset():
    game, blueprint_id, source, model = load_blueprint()
    data = request.get_json(silent=True)
    run = session.get(SESSION_KEY)
    if not isinstance(data, dict):
        run = run if run and run["blueprint"] == blueprint_id else new_run(blueprint_id)
        return jsonify(public_view(game, run, source, model, "다시 시작할 수 없어요. 화면을 새로고침해 주세요.")), 400
    if run and run["blueprint"] == blueprint_id and data.get("revision") != run["revision"]:
        return jsonify(public_view(game, run, source, model, "상태가 바뀌었어요. 다시 시작을 한 번 더 눌러 주세요.")), 409
    run = session[SESSION_KEY] = new_run(blueprint_id)
    return jsonify(public_view(game, run, source, model, "정거장에 처음 도착했어요."))

import hashlib
import json
from pathlib import Path

from flask import Blueprint, current_app, flash, redirect, render_template, request, session, url_for

from ..game.solo_campaign import compile_campaign, evidence, solution


solo = Blueprint("solo", __name__, url_prefix="/solo")
SESSION_KEY = "solo_campaign"
GAME_FILE = "gemini_solo_campaign.json"


def load_campaign():
    override = current_app.config.get("SOLO_CAMPAIGN_PATH")
    generated_path = Path(override) if override else Path(current_app.instance_path) / GAME_FILE
    try:
        raw = generated_path.read_bytes()
        source = "Gemini 생성본"
    except FileNotFoundError:
        if override:
            raise
        raw = (Path(current_app.root_path) / "ai/examples/deep_sea_campaign_demo.json").read_bytes()
        source = "로컬 플레이테스트"
    game = compile_campaign(json.loads(raw))
    return game, hashlib.sha256(raw).hexdigest(), source


def new_stage(revision, stage=0):
    return {
        "revision": revision, "stage": stage, "inspected": [], "panel": False,
        "hint": False, "solved": False, "finished": False, "selection": [],
    }


@solo.get("")
def index():
    game, revision, source = load_campaign()
    state = session.get(SESSION_KEY)
    if state and state["revision"] != revision:
        session.pop(SESSION_KEY)
        state = None
    return render_campaign(game, state, source)


def render_campaign(game, state, source, *, endpoint="solo", room_look=None, form_token=None, scene_image=None,
                    mechanism=None, fixed_room=False, assistant_available=False,
                    assistant_exchange=None, assistant_error="", assistant_question="", theater_inspection=None,
                    theater_layout=None, assistant_remaining=None, assistant_limit=None):
    scene = game["scenes"][state["stage"] if state else 0]
    puzzle = scene["puzzle"]
    objects = scene["objects"]
    observations = [
        {"index": index, "label": objects[index]["label"],
         "observation": objects[index]["observation"],
         "rows": objects[index]["rows"] if fixed_room else evidence(puzzle, index),
         "groups": objects[index].get("groups", []) if fixed_room else []}
        for index in state["inspected"]
    ] if state else []
    public_puzzle = {field: puzzle[field] for field in ("kind", "device", "instruction", "options")}
    public_puzzle["hint"] = puzzle["hint"] if state and state["hint"] else ""
    public_puzzle["success"] = puzzle["success"] if state and (state["solved"] or state["finished"]) else ""
    public_scene = {
        **{field: scene[field] for field in ("title", "description", "goal", "look")},
        "puzzle": public_puzzle,
        "objects": [{field: item[field] for field in ("label", "x", "y", "box") if field in item}
                    for item in objects],
    }
    public_game = {field: game[field] for field in ("title", "hook", "goal")}
    public_game["scenes"] = [{"title": item["title"] if state and index <= state["stage"] else ""}
                             for index, item in enumerate(game["scenes"])]
    public_game["ending"] = game["ending"] if state and state["finished"] else ""
    if fixed_room:
        public_game["evidence_total"] = sum(len(item["objects"]) for item in game["scenes"])
    return render_template("solo_campaign.html", game=public_game, scene=public_scene, state=state,
                           observations=observations, source=source, campaign_endpoint=endpoint,
                           room_look=room_look, form_token=form_token, scene_image=scene_image, mechanism=mechanism,
                           fixed_room=fixed_room, assistant_available=assistant_available,
                           assistant_exchange=assistant_exchange, assistant_error=assistant_error,
                           assistant_question=assistant_question, assistant_remaining=assistant_remaining,
                           assistant_limit=assistant_limit, theater_inspection=theater_inspection,
                           theater_layout=theater_layout)


@solo.post("/start")
def start():
    _, revision, _ = load_campaign()
    state = session.get(SESSION_KEY)
    if not state or state["revision"] != revision:
        session[SESSION_KEY] = new_stage(revision)
    return redirect(url_for(".index"), code=303)


def play(state, puzzle, action, target, value):
    kind = puzzle["kind"]
    if kind == "exit":
        if action == "exit":
            state["finished"] = True
        return ""
    if state["solved"]:
        return ""
    if action == "inspect" and target in ("0", "1"):
        index = int(target)
        if index in state["inspected"]:
            state["inspected"].remove(index)
        state["inspected"].append(index)
        return ""
    if action == "open":
        state["panel"] = True
        return ""
    if action == "hint" and state["panel"]:
        state["hint"] = True
        return ""
    if not state["panel"] or len(state["inspected"]) != 2:
        return "조사 지점 두 곳의 기록을 모두 확인하고 장치를 열어 주세요."
    if kind == "sequence":
        if action == "pick" and value in puzzle["options"]:
            if len(state["selection"]) < 3 and value not in state["selection"]:
                state["selection"].append(value)
            return ""
        if action == "undo":
            state["selection"] = state["selection"][:-1]
            return ""
        if action == "reset":
            state["selection"] = []
            return ""
        value = "|".join(state["selection"])
    if action == "submit":
        if value == solution(puzzle):
            state["solved"] = True
            return ""
        return {
            "sequence": "신호가 연결되지 않았어요. 기록의 앞과 끝을 다시 확인하세요.",
            "code": "잠금이 풀리지 않았어요. 관측 순서와 번호표를 대조하세요.",
            "choice": "이 선택은 두 조건을 동시에 충족하지 못해요. 기록을 한 번 더 확인하세요.",
        }[kind]
    return ""


def advance_campaign(game, state, action, target, value):
    if state["finished"]:
        return state, ""
    if action == "next":
        if state["solved"] and state["stage"] < len(game["scenes"]) - 1:
            return new_stage(state["revision"], state["stage"] + 1), ""
        return state, "현재 장치의 작동을 마쳐야 이동할 수 있어요."
    return state, play(state, game["scenes"][state["stage"]]["puzzle"], action, target, value)


@solo.post("/action")
def act():
    game, revision, _ = load_campaign()
    state = session.get(SESSION_KEY)
    if not state or state["revision"] != revision or request.form.get("stage") != str(state["stage"]):
        return redirect(url_for(".index"), code=303)
    action = request.form.get("action", "")
    if action == "restart":
        session.pop(SESSION_KEY)
    else:
        state, message = advance_campaign(game, state, action, request.form.get("target", ""),
                                          request.form.get("value", "").strip())
        if message:
            flash(message, "solo")
        session[SESSION_KEY] = state
    return redirect(url_for(".index"), code=303)

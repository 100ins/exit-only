from hashlib import sha256
import json
import re
import secrets
import sqlite3
import unicodedata
from pathlib import Path
from time import time
from uuid import uuid4

from flask import (Blueprint, abort, current_app, flash, get_flashed_messages, jsonify, redirect, render_template,
                   request, send_file, session, url_for)
from itsdangerous import BadSignature, URLSafeSerializer

from ..ai.image_story_room import generate_background, generate_image_story
from ..ai.story_room import StoryGenerationError, generate_story_room
from ..ai.theater_hint import UnusableTheaterHint, write_theater_hint
from ..game.fixed_theater import (FIXED_REFERENCE, fixed_theater, inspection_feedback, patch_feedback,
                                  sound_feedback, water_feedback, water_hint_controls)
from ..game.solo_campaign import compile_story_room
from ..game.story_mechanics import mechanism_for, operate_mechanism
from ..game.theater_hint_quota import HINT_LIMIT, TheaterHintQuota
from ..game.theater_inspection import (inspection_for, inspection_position, read_inspection_position,
                                      visible_inspection_index)
from ..game.theater_layout import (DIRECTOR_RECORDING, RECORDINGS, RECORDING_SHIFT_LIMIT, ROOMS,
                                   match_recordings, recording_offset, theater_layout, theater_location, walk_theater)
from .solo import advance_campaign, new_stage, render_campaign


story_room = Blueprint("story_room", __name__, url_prefix="/story-room")
GAME = "story_room_game"
STATE = "story_room_state"
TOKEN = "story_room_token"
SAMPLES = {"theater": "비에 젖은 폐극장", "station": "정전된 심해 정거장"}
IMAGE_TYPES = ("image/png", "image/jpeg", "image/webp")
MECHANISM_ACTIONS = {"story_patch", "story_route", "story_water", "story_latch"}
CAMPAIGN_ACTIONS = {"inspect", "open", "hint", "next"}
ASSISTANT_ERROR = "theater-assistant-error"
ASSISTANT_EXHAUSTED = f"이번 탐사의 AI 질문 {HINT_LIMIT}회를 모두 사용했어요."
HINT_COOKIE_PATH = "/story-room"
QUESTION_LIMIT = 180
WIRING_ORDER_REQUEST = re.compile(
    r"정답|해답|답[을만]?\s*(?:알려|말해)|(?:어떤|무슨)\s*순서"
    r"|순서\s*(?:좀|(?:를|대로)?\s*(?:알려|말해|보여)|(?:가|는)?\s*(?:뭐|어떻)|[?!.]*$)"
)
INSPECTION_ACTIONS = {"inspect", "recover_evidence", "close_inspection"}
INSPECTION_ERROR = "theater-inspection-error"


def settings_page(setting="", error="", status=200):
    if TOKEN not in session:
        session[TOKEN] = secrets.token_urlsafe(24)
    return render_template("story_room_setup.html", setting=setting, error=error,
                           token=session[TOKEN], samples=SAMPLES, has_room=GAME in session), status


def check_form():
    token = session.get(TOKEN)
    if not token or not secrets.compare_digest(token.encode(), request.form.get("token", "").encode()):
        abort(400, "페이지를 새로고침하고 다시 시도해 주세요.")


def story_path(reference):
    return Path(current_app.instance_path) / "story_rooms" / f"{reference}.json"


def hint_quota():
    path = current_app.config.get("THEATER_HINT_DB_PATH")
    return TheaterHintQuota(Path(path) if path else Path(current_app.instance_path) / "theater_hint_usage.sqlite3")


def hint_run_id():
    # The form token is stable through stage transitions and exists in older signed sessions.
    return sha256(session[TOKEN].encode()).hexdigest()


def hint_cookie_name(run_id, used):
    return f"exit_only_hint_{run_id[:20]}_{used}"


def hint_cookie_signer():
    return URLSafeSerializer(current_app.secret_key, salt="exit-only-hint-watermark")


def hint_watermark(run_id):
    signer = hint_cookie_signer()
    for used in range(HINT_LIMIT, 0, -1):
        cookie = request.cookies.get(hint_cookie_name(run_id, used))
        if cookie:
            try:
                if signer.loads(cookie) == [run_id, used]:
                    return used
            except BadSignature:
                pass
    return 0


def clear_hint_watermarks(response, run_id, below):
    for used in range(1, below):
        name = hint_cookie_name(run_id, used)
        if name in request.cookies:
            response.delete_cookie(name, path=HINT_COOKIE_PATH)


def stamp_hint_watermark(response, run_id, remaining):
    used = HINT_LIMIT - remaining
    # Distinct names preserve newer usage even if an earlier response is delivered last.
    response.set_cookie(hint_cookie_name(run_id, used), hint_cookie_signer().dumps([run_id, used]),
                        httponly=True, secure=request.is_secure or current_app.config["SESSION_COOKIE_SECURE"],
                        samesite="Lax", path=HINT_COOKIE_PATH)
    clear_hint_watermarks(response, run_id, used)
    return response


def hint_remaining():
    run_id = hint_run_id()
    minimum_used = hint_watermark(run_id)
    try:
        return hint_quota().remaining(run_id, minimum_used)
    except (OSError, sqlite3.Error):
        current_app.logger.warning("Could not read theater hint allowance")
        return HINT_LIMIT - minimum_used if minimum_used else None


def sample_draft(name):
    path = Path(current_app.root_path) / "ai/examples/story_rooms.json"
    return json.loads(path.read_bytes())[name]


def launch(reference):
    session[GAME] = reference
    session.pop(STATE, None)
    session[TOKEN] = secrets.token_urlsafe(24)
    return redirect(url_for(".play_room"), code=303)


def load_room():
    reference = session.get(GAME, "")
    image_type = None
    if reference == FIXED_REFERENCE:
        game, architecture = fixed_theater()
        return game, architecture, reference, "", None
    if reference.startswith("sample:") and reference[7:] in SAMPLES:
        draft = sample_draft(reference[7:])
        source = "예제 시나리오"
    elif re.fullmatch(r"[0-9a-f]{32}", reference):
        draft = json.loads(story_path(reference).read_bytes())
        source = "Gemini 맞춤 시나리오"
        if isinstance(draft, dict) and set(draft) == {"story", "image_type"}:
            image_type = draft["image_type"]
            if image_type not in IMAGE_TYPES or not story_path(reference).with_suffix(".image").is_file():
                raise ValueError("방의 배경 이미지가 손상됐습니다.")
            draft = draft["story"]
            source = "Gemini 이미지·시나리오"
    else:
        raise FileNotFoundError
    game, architecture = compile_story_room(draft, picture=image_type is not None)
    return game, architecture, reference, source, image_type


@story_room.get("")
def index():
    if not current_app.config["STORY_ROOM_GENERATION_ENABLED"]:
        return redirect(url_for(".theater"))
    return settings_page()


@story_room.get("/theater")
def theater():
    if session.get(GAME) != FIXED_REFERENCE or not session.get(TOKEN):
        return launch(FIXED_REFERENCE)
    return redirect(url_for(".play_room"))


@story_room.post("/generate")
def generate():
    return generate_room(picture=False)


@story_room.post("/generate-picture")
def generate_picture():
    return generate_room(picture=True)


def generate_room(*, picture):
    if not current_app.config["STORY_ROOM_GENERATION_ENABLED"]:
        abort(404)
    check_form()
    setting = unicodedata.normalize("NFC", request.form.get("setting", "")).strip()
    if not 2 <= len(setting) <= 240 or any(
            unicodedata.category(char).startswith("C") and char not in "\n\t" for char in setting):
        return settings_page(setting[:240], "원하는 배경이나 사건을 2~240자로 적어 주세요.", 422)
    try:
        if picture:
            image, mime_type = generate_background(setting)
            draft = generate_image_story(setting, image, mime_type)
        else:
            draft = generate_story_room(setting)
    except StoryGenerationError as error:
        return settings_page(setting, str(error), error.status)
    try:
        compile_story_room(draft, picture=picture)
    except (ValueError, TypeError, RecursionError) as error:
        current_app.logger.warning("Gemini story validation failed (%s)", type(error).__name__)
        return settings_page(setting, "생성된 단서로 탈출을 검증하지 못했어요. 입력을 유지했으니 다시 시도할 수 있어요.", 502)

    reference = uuid4().hex
    path = story_path(reference)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        if picture:
            path.with_suffix(".image").write_bytes(image)
            draft = {"story": draft, "image_type": mime_type}
        with path.open("x", encoding="utf-8") as output:
            json.dump(draft, output, ensure_ascii=False)
    except OSError:
        current_app.logger.warning("Could not save generated story room")
        return settings_page(setting, "생성된 방을 저장하지 못했어요. 잠시 뒤 다시 시도해 주세요.", 503)
    return launch(reference)


@story_room.post("/sample/<name>")
def sample(name):
    check_form()
    if name not in SAMPLES:
        abort(404)
    return launch(f"sample:{name}")


@story_room.get("/background/<reference>")
def background(reference):
    if session.get(GAME) != reference or not re.fullmatch(r"[0-9a-f]{32}", reference):
        abort(404)
    try:
        metadata = json.loads(story_path(reference).read_bytes())
        mime_type = metadata.get("image_type")
        path = story_path(reference).with_suffix(".image")
        if mime_type not in IMAGE_TYPES or not path.is_file():
            abort(404)
    except (OSError, ValueError, AttributeError):
        abort(404)
    response = send_file(path, mimetype=mime_type, conditional=True)
    response.headers["Cache-Control"] = "private, no-cache"
    return response


@story_room.get("/play")
def play_room():
    if session.get(GAME) == "theater:final-cue-v1":
        return launch(FIXED_REFERENCE)
    try:
        game, architecture, reference, source, image_type = load_room()
    except (OSError, ValueError):
        session.pop(GAME, None)
        session.pop(STATE, None)
        return redirect(url_for(".index"))
    state = session.get(STATE)
    if state and state["revision"] != reference:
        state = None
    scene_image = url_for(".background", reference=reference) if image_type else None
    fixed_room = reference == FIXED_REFERENCE
    mechanism = None
    if state and not state["finished"] and not state["solved"]:
        puzzle = game["scenes"][state["stage"]]["puzzle"]
        mechanism = mechanism_for(puzzle)
        attempt = state.get("assistant_draft", state.get("mechanism_attempt"))
        if attempt is not None:
            mechanism["draft"] = attempt
    assistant_available = bool(fixed_room and mechanism and mechanism["kind"] != "latch")
    assistant_remaining = hint_remaining() if assistant_available else None
    assistant_errors = get_flashed_messages(category_filter=[ASSISTANT_ERROR]) if assistant_available else []
    layout = theater_layout(state) if fixed_room and state and state["stage"] == 0 else None
    if layout and layout["current"] == "sound" and layout["power_on"]:
        layout.update(recordings=RECORDINGS, recording_shift=RECORDING_SHIFT_LIMIT,
                      director_recording=DIRECTOR_RECORDING if state.get("theater_sound_open") else "")
    investigation = None
    index = visible_inspection_index(state) if layout else None
    if index is not None:
        definition = inspection_for(state["stage"], index)
        errors = get_flashed_messages(category_filter=[INSPECTION_ERROR])
        investigation = {name: item for name, item in definition.items() if name not in ("answer", "requires")}
        draft = state.get("inspection_draft", [])
        investigation.update(index=index, draft=draft if inspection_position(definition, draft) else [],
                             error=errors[-1] if errors else "")
        if definition.get("requires"):
            objects = game["scenes"][state["stage"]]["objects"]
            inspected = set(state["inspected"])
            investigation["prerequisites"] = [
                {"label": objects[required]["label"], "recovered": required in inspected,
                 "groups": objects[required]["groups"] if required in inspected else []}
                for required in definition["requires"]
            ]
            investigation["locked"] = not inspected.issuperset(definition["requires"])
    return render_campaign(game, state, source, endpoint="story_room", room_look=architecture,
                           form_token=session[TOKEN], scene_image=scene_image, mechanism=mechanism,
                           fixed_room=fixed_room, assistant_available=assistant_available,
                           assistant_exchange=state.get("assistant_exchange") if assistant_available else None,
                           assistant_error=assistant_errors[-1] if assistant_errors else "",
                           assistant_question=state.get("assistant_question", "") if assistant_available else "",
                           assistant_remaining=assistant_remaining, assistant_limit=HINT_LIMIT,
                           theater_inspection=investigation, theater_layout=layout)


@story_room.post("/start")
def start():
    check_form()
    if GAME not in session:
        return redirect(url_for(".index"), code=303)
    if STATE not in session:
        state = new_stage(session[GAME])
        if session[GAME] == FIXED_REFERENCE:
            state["theater_started_at"] = int(time())
        session[STATE] = state
    return redirect(url_for(".play_room"), code=303)


def assistant_draft(raw, mechanism):
    if not raw or len(raw) > 256:
        return None
    try:
        values = json.loads(raw)
    except (ValueError, RecursionError):
        return None
    if not isinstance(values, list):
        return None
    if mechanism["kind"] == "patch":
        connected = [value for value in values if value is not None]
        if (len(values) == mechanism.get("socket_count", 3)
                and all(type(value) is int and 0 <= value < len(mechanism["options"]) for value in connected)
                and len(set(connected)) == len(connected)):
            return values
    if mechanism["kind"] == "circuit":
        tiles = mechanism["tiles"]
        if len(values) == len(tiles) and all(
            type(value) is int and 0 <= value <= 3 and (not tile["fixed"] or value == tile["turns"])
            for value, tile in zip(values, tiles)
        ):
            return values
    return None


def assistant_context(scene, state, mechanism):
    location = theater_location(state) if state["stage"] == 0 else None
    panel_open = mechanism["kind"] == "water" or (
        location == "booth" and not state.get("theater_power") and state["panel"]
        and len(state["inspected"]) == len(scene["objects"])
    )
    context = {
        "scene": scene["title"], "goal": scene["goal"],
        "known_objects": [item["label"] for item in scene["objects"]],
        "inspected_records": [
            {"index": index, "label": scene["objects"][index]["label"]}
            for index in state["inspected"]
        ],
        "panel_open": panel_open,
        "submitted_wrong_attempt": panel_open and "mechanism_attempt" in state,
        "current_setup": None,
    }
    if mechanism["kind"] == "water":
        context.update(location=scene["title"], active_device=scene["puzzle"]["device"],
                       current_setup=state.get("assistant_controls"))
    if location is not None:
        active = visible_inspection_index(state)
        inspection = inspection_for(0, active)
        context.update(location=ROOMS[location]["name"], power_restored=state.get("theater_power", False))
        if inspection:
            context.update(active_device=inspection["title"], current_setup=state.get("assistant_controls"))
        elif location == "sound":
            context.update(active_device="두 녹음의 동기화 장치", current_setup=state.get("assistant_controls"))
        elif location == "booth" and not state.get("theater_power"):
            context["active_device"] = scene["puzzle"]["device"]
            context["wiring_options"] = mechanism["options"]
            if panel_open:
                shown_draft = state.get("assistant_draft", state.get("mechanism_attempt"))
                draft = shown_draft if shown_draft is not None else [None] * mechanism["socket_count"]
                context["current_setup"] = {"connected_cables": [
                    mechanism["options"][index] if index is not None else None for index in draft
                ]}
    return context


def inspect_theater_object(state, action, target, value):
    if action == "close_inspection":
        state.pop("active_inspection", None)
        state.pop("inspection_draft", None)
        return ""
    if target not in ("0", "1", "2"):
        return ""
    index = int(target)
    definition = inspection_for(state["stage"], index)
    if not definition or index in state["inspected"]:
        return ""
    if visible_inspection_index(state) != index:
        return "그 소품이 있는 방으로 먼저 이동하세요."
    if action == "inspect":
        return ""
    if not set(state["inspected"]).issuperset(definition.get("requires", ())):
        return "조사 수첩에 표시된 기록을 모두 복원한 뒤 다시 확인하세요."

    attempt = read_inspection_position(definition, value)
    if attempt is None:
        return "조작을 다시 확인해 주세요."
    kind = definition["kind"]
    if attempt != definition["answer"]:
        state["inspection_draft"] = attempt
        return {
            "optics": "검수 카드와 같은 칸에 빛이 비치도록 필름 위치와 방향을 확인하세요.",
            "align": "찢긴 가장자리가 매끄럽게 이어지지 않아요. 먼저 시작과 끝을 찾아보세요.",
            "weights": "발판의 균형과 조사 수첩에 적힌 추 장착 조건을 모두 확인하세요.",
        }[kind]
    state["inspected"].append(index)
    state.pop("active_inspection", None)
    state.pop("inspection_draft", None)
    return ""


def current_setup_feedback(state, mechanism, context):
    setup = context["current_setup"]
    if not setup:
        return None
    if mechanism["kind"] == "water":
        return water_feedback(setup)
    if "positions" in setup:
        definition = inspection_for(state["stage"], visible_inspection_index(state))
        if definition and (set(state["inspected"]).issuperset(definition.get("requires", ()))
                           and inspection_position(definition, setup["positions"])):
            return inspection_feedback(definition, setup["positions"])
    if "reference_shift" in setup:
        return sound_feedback(setup["reference_shift"])
    if "connected_cables" in setup and {0, 1, 2}.issubset(state["inspected"]):
        return patch_feedback(setup["connected_cables"])
    return None


def assistant_facts(scene, state, context):
    inspected = set(state["inspected"])
    active_inspection = visible_inspection_index(state)
    location = theater_location(state)
    facts = {fact["id"]: fact["text"] for fact in scene["hint_facts"]
             if inspected.issuperset(fact["requires"])
             and ("missing_any" not in fact or not inspected.issuperset(fact["missing_any"]))
             and ("inspection" not in fact or fact["inspection"] == active_inspection)
             and ("room" not in fact or fact["room"] == location)
             and ("power" not in fact or fact["power"] == state.get("theater_power", False))}
    for index in state["inspected"]:
        for row, text in enumerate(scene["objects"][index]["rows"]):
            facts[f"record_{index}_{row}"] = text
    if state["stage"] == 0:
        reachable = theater_layout(state)["reachable"]
        facts["room_route"] = "지금 평면도에서 갈 수 있는 방은 " + ", ".join(ROOMS[room]["name"] for room in reachable) + "이에요."
    if "wiring_options" in context:
        facts["booth_controls"] = scene["puzzle"]["instruction"]
        if context["panel_open"]:
            for number, cable in enumerate(context["current_setup"]["connected_cables"], start=1):
                facts[f"socket_{number}"] = f"{number}번 단자에는 {cable}이 꽂혀 있어요." if cable else f"{number}번 단자는 비어 있어요."
    return facts


def theater_answer(question, scene, state, mechanism, *, previous_topics=()):
    context = assistant_context(scene, state, mechanism)
    facts = assistant_facts(scene, state, context)
    feedback = current_setup_feedback(state, mechanism, context)
    wiring_hint = None
    if feedback:
        context["observation"], observation = feedback
        facts[context["observation"]] = observation
        if "wiring_options" in context:
            wiring_hint = observation
    if wiring_hint and WIRING_ORDER_REQUEST.search(question):
        return {"question": question, "answer": "전체 배선 순서는 알려드릴 수 없어요. " + wiring_hint}, ()
    context["previous_sources"] = list(dict.fromkeys(source for source in previous_topics if source in facts))
    try:
        answer, sources = write_theater_hint(question, context, facts)
    except UnusableTheaterHint:
        if not wiring_hint:
            raise
        return {"question": question, "answer": wiring_hint}, ()
    compact = re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", answer)).casefold()
    reply_id = "reply:" + sha256(compact.encode()).hexdigest()
    if reply_id in previous_topics:
        raise StoryGenerationError("앞서 드린 답과 같아요. 궁금한 단서나 조작을 더 구체적으로 물어봐 주세요.", 422)
    return {"question": question, "answer": answer}, (*sources, reply_id)


@story_room.post("/theater/ask")
def ask():
    check_form()
    wants_json = request.accept_mimetypes.best_match(("text/html", "application/json")) == "application/json"
    state = session.get(STATE)
    fixed_run = session.get(GAME) == FIXED_REFERENCE and state and state["revision"] == FIXED_REFERENCE
    active = (fixed_run and not (state["solved"] or state["finished"])
              and request.form.get("stage") == str(state["stage"]))
    scene = fixed_theater()[0]["scenes"][state["stage"]] if active else None
    if not scene or not scene.get("hint_facts"):
        if wants_json:
            return jsonify(error="현재 장면에서는 이 질문을 보낼 수 없어요.",
                           remaining=hint_remaining() if fixed_run else None, limit=HINT_LIMIT), 409
        return redirect(url_for(".play_room"), code=303)

    # An answer may finish after a game action. Keep background requests from writing an older cookie.
    state = state.copy()
    mechanism = mechanism_for(scene["puzzle"])
    board_open = (state["stage"] == 0 and theater_layout(state)["panel_here"] and state["panel"]
                  and len(state["inspected"]) == len(scene["objects"]))
    raw_draft = request.form.get("draft", "")
    draft = assistant_draft(raw_draft, mechanism) if board_open else None
    if draft is not None:
        state["assistant_draft"] = draft
    scope = f"stage:{state['stage']}"
    if mechanism["kind"] == "water":
        state["assistant_controls"] = water_hint_controls(raw_draft)
    if state["stage"] == 0:
        location = theater_location(state)
        active_inspection = visible_inspection_index(state)
        inspection = inspection_for(0, active_inspection)
        scope = f"inspection:{active_inspection}" if inspection else f"room:{location}"
        if inspection:
            position = read_inspection_position(inspection, raw_draft) if raw_draft else state.get("inspection_draft")
            if position is not None:
                state["assistant_controls"] = {"positions": position}
        elif location == "sound" and state.get("theater_power"):
            offset = recording_offset(raw_draft)
            state["assistant_controls"] = {"reference_shift": offset if offset is not None else
                                           state.get("theater_sound_offset", 0)}
    question = unicodedata.normalize("NFC", request.form.get("question", "")).strip()
    run_id = hint_run_id()
    minimum_used = hint_watermark(run_id)
    quota = hint_quota()
    remaining = None
    try:
        if (not 2 <= len(question) <= QUESTION_LIMIT or any(
            unicodedata.category(char).startswith("C") and char not in "\n\t" for char in question
        )):
            remaining = hint_remaining()
            raise StoryGenerationError(f"질문을 2~{QUESTION_LIMIT}자로 적어 주세요.", 422)
        reservation = quota.reserve(run_id, scope, minimum_used)
        remaining = reservation.remaining
        if not reservation.token:
            if not remaining:
                raise StoryGenerationError(ASSISTANT_EXHAUSTED, 429)
            raise StoryGenerationError("이미 보낸 질문의 답변을 기다리고 있어요.", 409)
        delivered_sources = ()
        try:
            if board_open and raw_draft and draft is None:
                raise StoryGenerationError("현재 배선을 읽을 수 없어요. 배선반을 확인하고 다시 질문해 주세요.", 422)
            exchange, delivered_sources = theater_answer(
                question, scene, state, mechanism, previous_topics=reservation.previous_topics
            )
        finally:
            finished_remaining = quota.finish(run_id, scope, reservation.token, delivered_sources)
            if finished_remaining is not None:
                remaining = finished_remaining
        if finished_remaining is None:
            remaining = quota.remaining(run_id, HINT_LIMIT - remaining)
            raise StoryGenerationError(ASSISTANT_EXHAUSTED if not remaining else "질문을 다시 보내 주세요.",
                                       429 if not remaining else 409)
    except (StoryGenerationError, OSError, sqlite3.Error) as error:
        if isinstance(error, StoryGenerationError):
            message, status = str(error), error.status
        else:
            current_app.logger.warning("Could not update theater hint allowance")
            message, status = "힌트 사용 횟수를 확인할 수 없어요. 잠시 뒤 다시 보내 주세요.", 503
            if remaining is None and minimum_used:
                remaining = HINT_LIMIT - minimum_used
        exchange = {"error": message}
    else:
        status = 200
    if wants_json:
        response = jsonify(**exchange, remaining=remaining, limit=HINT_LIMIT)
        response.status_code = status
    else:
        if status == 200:
            state.pop("assistant_question", None)
            state["assistant_exchange"] = exchange
        else:
            state.pop("assistant_exchange", None)
            state["assistant_question"] = question[:QUESTION_LIMIT]
            flash(exchange["error"], ASSISTANT_ERROR)
        state.pop("assistant_controls", None)
        session[STATE] = state
        response = redirect(url_for(".play_room", _anchor="theater-assistant"), code=303)
    if remaining is not None and HINT_LIMIT - remaining > minimum_used:
        stamp_hint_watermark(response, run_id, remaining)
    return response


@story_room.post("/action")
def act():
    check_form()
    try:
        game, _, reference, _, _ = load_room()
    except (OSError, ValueError):
        return redirect(url_for(".index"), code=303)
    state = session.get(STATE)
    if not state or reference != state["revision"] or request.form.get("stage") != str(state["stage"]):
        return redirect(url_for(".play_room"), code=303)
    action = request.form.get("action", "")
    value = request.form.get("value", "").strip()
    exploring = reference == FIXED_REFERENCE and state["stage"] == 0 and not state["solved"] and not state["finished"]
    if action == "restart":
        session.pop(STATE)
        if reference == FIXED_REFERENCE:
            previous_run_id = hint_run_id()
            session[TOKEN] = secrets.token_urlsafe(24)
            response = redirect(url_for(".play_room"), code=303)
            clear_hint_watermarks(response, previous_run_id, HINT_LIMIT + 1)
            return response
    elif exploring and action in ("walk", "match_recordings"):
        message = (walk_theater(state, request.form.get("target", "")) if action == "walk"
                   else match_recordings(state, value))
        if message:
            flash(message, "solo")
        session[STATE] = state
    elif exploring and action in ("open", "story_patch") and not theater_layout(state)["panel_here"]:
        flash("조명 조정실에서 배선반을 사용할 수 있어요.", "solo")
    elif action in MECHANISM_ACTIONS and not state["finished"] and not state["solved"]:
        puzzle = game["scenes"][state["stage"]]["puzzle"]
        state.pop("assistant_draft", None)
        message = operate_mechanism(puzzle, state, action, value)
        if exploring and action == "story_patch" and state["solved"]:
            state.update(theater_power=True, solved=False, panel=False)
            state.pop("mechanism_attempt", None)
            flash(puzzle["success"], "solo")
        if reference == FIXED_REFERENCE and state["finished"]:
            state["theater_finished_at"] = int(time())
        if message:
            flash(message, "solo")
        session[STATE] = state
    elif reference == FIXED_REFERENCE and action in INSPECTION_ACTIONS:
        if not (state["solved"] or state["finished"]):
            message = inspect_theater_object(state, action, request.form.get("target", ""), value)
            if message:
                flash(message, INSPECTION_ERROR)
            session[STATE] = state
    elif action in CAMPAIGN_ACTIONS and (reference != FIXED_REFERENCE or action != "hint"):
        theater_started_at = state.get("theater_started_at")
        state, message = advance_campaign(game, state, action, request.form.get("target", ""),
                                          value)
        if reference == FIXED_REFERENCE and theater_started_at is not None:
            state["theater_started_at"] = theater_started_at
        if message:
            flash(message, "solo")
        session[STATE] = state
    return redirect(url_for(".play_room"), code=303)

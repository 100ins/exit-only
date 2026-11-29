import hashlib
import json
from pathlib import Path

from flask import Blueprint, current_app, flash, redirect, render_template, request, session, url_for

from ..game.expedition import apply_action, new_progress, validate_game


expedition = Blueprint("expedition", __name__, url_prefix="/expedition")


def game_path():
    if request.blueprint == "solo_sample":
        return Path(current_app.root_path) / "ai" / "examples" / "deep_sea_solo_sample.json"
    return Path(current_app.config.get("EXPEDITION_GAME_PATH") or Path(current_app.instance_path) / "gemini_game.json")


def publication_report(path):
    try:
        report = json.loads((path.parent / "gemini" / "report.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    return report if isinstance(report, dict) else {}


def can_recover_archive(path, report):
    if path.name != "gemini_game.json" or report.get("source") != "gemini" or report.get("attempts") != 1:
        return False
    prior_failure = (report.get("format_version") == 2 and report.get("status") == "invalid_response"
                     and report.get("failure_stage") in ("draft", "playtest"))
    resuming = report.get("format_version") == 3 and report.get("status") == "recovering"
    return (prior_failure or resuming) and all(
        (path.parent / "gemini" / name).is_file() for name in ("request.json", "response.json", "candidate.json"))


def load_expedition():
    path = game_path()
    try:
        raw = path.read_bytes()
        game = validate_game(json.loads(raw.decode("utf-8")))
    except FileNotFoundError:
        try:
            report = publication_report(path)
        except (ValueError, OSError):
            return None, None, "invalid"
        status = report.get("status")
        if not report or status in ("reserved", "dispatching"):
            return None, None, "missing"
        if can_recover_archive(path, report):
            return None, None, "saved_draft"
        if status == "invalid_response":
            if report.get("failure_stage") == "playtest":
                return None, None, "failed_playtest"
            if report.get("failure_stage") == "draft":
                return None, None, "invalid_draft"
            return None, None, "invalid"
        return None, None, "generation_failed"
    except (ValueError, OSError):
        return None, None, "invalid"
    return game, hashlib.sha256(raw).hexdigest(), None


def back_to_game():
    return redirect(url_for(".index"), code=303)


@expedition.post("/recover")
def recover():
    path = game_path()
    try:
        eligible = can_recover_archive(path, publication_report(path))
    except (ValueError, OSError):
        eligible = False
    if eligible:
        from scripts.recover_expedition import recover_saved

        result = recover_saved(path.parent)
        if result == 1:
            flash("저장된 자료로 플레이 가능한 원정을 복구하지 못했어요.", "recovery")
        elif result == 0:
            flash("저장된 초안으로 탈출까지 확인했어요. 원정을 시작할 수 있어요.", "expedition")
        elif not path.is_file():
            flash("다른 요청에서 복구 중이에요. 잠시 뒤 이 화면을 다시 열어 주세요.", "recovery")
    return back_to_game()


@expedition.get("")
def index():
    game, revision, problem = load_expedition()
    if problem:
        status = {"missing": 200, "generation_failed": 503}.get(problem, 422)
        return render_template("expedition.html", problem=problem), status
    try:
        report = publication_report(game_path())
    except (ValueError, OSError):
        report = {}
    if report.get("status") == "recovering" and can_recover_archive(game_path(), report):
        return render_template("expedition.html", problem="saved_draft"), 422
    progress = session.get(request.blueprint)
    if progress and progress["revision"] != revision:
        session.pop(request.blueprint)
        progress = None
        flash("새 원정 기록이 도착했습니다. 브리핑을 확인하고 시작하세요.", "expedition")
    rooms = {room["role"]: room for room in game["rooms"]}
    scene = {
        "title": game["title"], "briefing": game["briefing"], "objective": game["objective"],
        "player_count": game.get("player_count", 2),
        "visual": game["visual"], "room_names": {role: room["name"] for role, room in rooms.items()},
        "source": (
            "로컬 샘플" if request.blueprint == "solo_sample"
            else current_app.config.get("EXPEDITION_SOURCE_LABEL", "Gemini 생성")
        ),
    }
    if report.get("status") == "published" and report.get("game_sha256") == revision and report.get("repairs"):
        scene["source"] += " · 로컬 보정"
    if progress:
        role = progress["role"]
        room = rooms[role]
        scene.update(room={field: room[field] for field in ("name", "description", "station", "action")})
        if role == "A" and progress["holding"]:
            scene.update(clue=room["clue"], key=game["puzzle"]["key"])
        if role == "B" and progress["holding"] and progress["scanned"]:
            puzzle = game["puzzle"]
            scene.update(clue=room["clue"], sequence=puzzle["sequence"], puzzle=puzzle["name"],
                         instruction=puzzle["instruction"], hint=puzzle["hint"])
            if scene["player_count"] == 1:
                scene["key"] = puzzle["key"]
        if len(progress["escaped"]) == scene["player_count"]:
            scene["ending"] = game["ending"]
    return render_template("expedition.html", scene=scene, progress=progress, problem=None)


@expedition.post("/start")
def start():
    game, revision, problem = load_expedition()
    if not problem:
        progress = session.get(request.blueprint, {})
        if progress.get("revision") != revision or len(progress.get("escaped", [])) == game.get("player_count", 2):
            session[request.blueprint] = new_progress(revision)
    return back_to_game()


@expedition.post("/action")
def act():
    game, revision, problem = load_expedition()
    progress = session.get(request.blueprint)
    if problem or not progress or progress["revision"] != revision:
        return back_to_game()
    message = apply_action(progress, game, request.form.get("action"), request.form.get("role"),
                           request.form.get("code", "").strip())
    session[request.blueprint] = progress
    if message:
        flash(message, "expedition")
    return back_to_game()

"""Serve a generated game in a browser sandbox."""

import json
from pathlib import Path

from flask import Blueprint, Response, abort, current_app, render_template


generated_solo = Blueprint("generated_solo", __name__, url_prefix="/generated-solo")
RUN_DIRECTORY = "solo-full-game"
GAME_SLOTS = {
    "nadir": (RUN_DIRECTORY, "심해 관측 정거장"),
    "castle": ("solo-full-game-castle", "폐허가 된 성"),
}


def run_path(slot):
    if slot == "nadir" and current_app.config.get("SOLO_FULL_GAME_RUN_DIR"):
        return Path(current_app.config["SOLO_FULL_GAME_RUN_DIR"])
    return Path(current_app.instance_path) / GAME_SLOTS[slot][0]


def load_game(slot):
    try:
        return json.loads((run_path(slot) / "game.json").read_bytes())
    except FileNotFoundError:
        return None


@generated_solo.get("/castle", defaults={"slot": "castle"})
@generated_solo.get("", defaults={"slot": "nadir"})
def index(slot):
    game = load_game(slot)
    theme_title = GAME_SLOTS[slot][1]
    if game is not None:
        return render_template(
            "generated_solo.html", game={k: game[k] for k in ("title", "description")},
            preview_state="ready", slot=slot, theme_title=theme_title,
        )
    try:
        report = json.loads((run_path(slot) / "report.json").read_bytes())
    except (ValueError, OSError):
        report = {}
    status = report.get("status")
    state = "generating" if status in ("reserved", "dispatching", "validating") else "failed" if status else "waiting"
    return render_template("generated_solo.html", game=None, preview_state=state,
                           slot=slot, theme_title=theme_title)


@generated_solo.get("/castle/document", defaults={"slot": "castle"})
@generated_solo.get("/document", defaults={"slot": "nadir"})
def document(slot):
    game = load_game(slot)
    if game is None:
        abort(404)
    response = Response(game["html"], content_type="text/html; charset=utf-8")
    response.headers["Content-Security-Policy"] = "; ".join((
        "sandbox allow-scripts", "default-src 'none'", "script-src 'unsafe-inline'",
        "style-src 'unsafe-inline'", "img-src data:", "connect-src 'none'",
        "object-src 'none'", "frame-src 'none'", "worker-src 'none'",
        "base-uri 'none'", "form-action 'none'", "frame-ancestors 'self'",
    ))
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=(), clipboard-read=(), clipboard-write=(), payment=()"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Cache-Control"] = "no-store"
    return response

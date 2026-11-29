from flask import Blueprint, redirect, render_template, request, session, url_for


pages = Blueprint("pages", __name__)

DEFAULT_SETTINGS = {
    "player_count": "1",
    "difficulty": "normal",
    "theme": "폐허가 된 성",
    "requests": "",
}
DIFFICULTIES = {"beginner": "입문", "normal": "보통", "expert": "숙련"}


def validate_settings(settings):
    errors = {}
    if settings["player_count"] not in ("1", "2"):
        errors["player_count"] = "솔로 또는 2인 협동을 선택해 주세요."
    if settings["difficulty"] not in DIFFICULTIES:
        errors["difficulty"] = "난이도를 선택해 주세요."
    if not settings["theme"]:
        errors["theme"] = "탐험하고 싶은 테마를 입력해 주세요."
    elif len(settings["theme"]) > 60:
        errors["theme"] = "테마는 60자 이내로 입력해 주세요."
    if len(settings["requests"]) > 300:
        errors["requests"] = "추가 요구사항은 300자 이내로 입력해 주세요."
    return errors


@pages.get("/")
def index():
    return render_template("index.html")


@pages.route("/setup", methods=["GET", "POST"])
def setup():
    settings = dict(session.get("settings", DEFAULT_SETTINGS))
    errors = {}
    if request.method == "GET":
        players = request.args.get("players")
        if players in ("1", "2"):
            settings["player_count"] = players
    else:
        settings = {
            field: request.form.get(field, "").strip() for field in DEFAULT_SETTINGS
        }
        errors = validate_settings(settings)
        if not errors:
            session["settings"] = settings
            return redirect(url_for("pages.setup_summary"), code=303)

    return render_template(
        "setup.html", settings=settings, difficulties=DIFFICULTIES, errors=errors
    ), 422 if errors else 200


@pages.get("/setup/summary")
def setup_summary():
    settings = session.get("settings")
    if settings is None:
        return redirect(url_for("pages.setup"))
    return render_template("setup_summary.html", settings=settings, difficulties=DIFFICULTIES)


@pages.get("/demo")
def demo():
    return render_template("demo.html")

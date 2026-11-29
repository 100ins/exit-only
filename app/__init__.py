import os
import secrets

from flask import Flask

from .game.fixed_theater import FIXED_TITLE
from .routes.expedition import expedition
from .routes.generated_solo import generated_solo
from .routes.pages import pages
from .routes.solo import solo
from .routes.story_room import story_room
from .routes.workshop import workshop
from .routes.workshop_bay import workshop_bay


def create_app(test_config=None):
    app = Flask(__name__)
    app.config.from_mapping(
        SECRET_KEY=os.getenv("FLASK_SECRET_KEY") or secrets.token_hex(32),
        SESSION_COOKIE_NAME="escape_room_session",
        SESSION_COOKIE_SAMESITE="Lax",
        MAX_CONTENT_LENGTH=16 * 1024,
        STORY_ROOM_GENERATION_ENABLED=os.getenv("STORY_ROOM_GENERATION_ENABLED", "1") == "1",
    )
    if test_config is not None:
        app.config.update(test_config)
    app.jinja_env.globals["fixed_theater_title"] = FIXED_TITLE
    app.register_blueprint(pages)
    app.register_blueprint(expedition)
    app.register_blueprint(expedition, name="solo_sample", url_prefix="/solo-sample")
    app.register_blueprint(solo)
    app.register_blueprint(story_room)
    app.register_blueprint(generated_solo)
    app.register_blueprint(workshop)
    app.register_blueprint(workshop_bay)
    return app

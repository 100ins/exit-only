import json
import struct
import unittest
import zlib
from html.parser import HTMLParser
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from app import create_app
from app.ai.story_room import StoryGenerationError
from app.game.solo_campaign import compile_story_room
from app.game.story_mechanics import route_for_option


class PictureMarkup(HTMLParser):
    def __init__(self, page):
        super().__init__()
        self.images = []
        self.hotspots = []
        self.form = None
        self.feed(page.get_data(as_text=True))

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        classes = attrs.get("class", "").split()
        if tag == "img" and "story-scene-image" in classes:
            self.images.append(attrs)
        if tag == "form" and "data-hotspot-box" in attrs:
            self.form = {"attrs": attrs, "data": {}, "label": ""}
            self.hotspots.append(self.form)
        if self.form and tag == "input" and attrs.get("type") == "hidden":
            self.form["data"][attrs["name"]] = attrs.get("value", "")
        if self.form and tag == "button":
            self.form["label"] = attrs.get("aria-label", "")

    def handle_endtag(self, tag):
        if tag == "form":
            self.form = None


def background_png():
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    width, height = 1600, 900
    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    pixels = (b"\x00" + b"\x58\x31\x43" * width) * height
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(pixels)) + chunk(b"IEND", b"")


class ImageStoryRoomTest(unittest.TestCase):
    setting = "비 오는 폐극장, 객석 통로에 물웅덩이와 붉은 우산이 있다."

    def setUp(self):
        self.app = create_app({"TESTING": True})
        instance = TemporaryDirectory()
        self.addCleanup(instance.cleanup)
        self.app.instance_path = instance.name
        self.client = self.app.test_client()
        self.root = "/story-room"
        examples = Path(self.app.root_path) / "ai/examples/story_rooms.json"
        self.draft = json.loads(examples.read_bytes())["theater"]
        self.draft["title"] = "붉은 우산이 남은 극장"
        first, second = self.draft["sequence"]["records"]
        first["box"] = [180, 140, 310, 275]
        second.update(object="붉은 우산", observation="우산 손잡이에 마지막 소품을 적은 표가 매여 있다.",
                      box=[300, 500, 680, 760])
        first, second = self.draft["decision"]["records"]
        first["box"] = [210, 140, 400, 365]
        second["box"] = [490, 740, 680, 890]
        self.client.get(self.root)

    def post(self, path, **fields):
        with self.client.session_transaction() as session:
            token = session["story_room_token"]
        return self.client.post(self.root + path, data={"token": token, **fields}, follow_redirects=True)

    def action(self, stage, name, **fields):
        return self.post("/action", stage=str(stage), action=name, **fields)

    def test_picture_coordinates_open_the_real_clue_and_room_can_be_escaped(self):
        image = background_png()
        with patch("app.routes.story_room.generate_background", return_value=(image, "image/png")) as picture, \
                patch("app.routes.story_room.generate_image_story") as story:
            def make_story(setting, viewed_image, mime_type):
                picture.assert_called_once_with(setting)
                self.assertEqual(viewed_image, image)
                self.assertEqual(mime_type, "image/png")
                return self.draft

            story.side_effect = make_story
            intro = self.post("/generate-picture", setting=self.setting)
            self.assertEqual(intro.status_code, 200)
            self.assertIn(self.draft["title"], intro.get_data(as_text=True))
            stage = self.post("/start")
            markup = PictureMarkup(stage)
            self.assertEqual(len(markup.images), 1)
            with self.client.get(markup.images[0]["src"]) as media:
                self.assertEqual(media.status_code, 200)
                self.assertEqual(media.mimetype, "image/png")
                self.assertEqual(media.data, image)

            umbrella, = [spot for spot in markup.hotspots if "붉은 우산" in spot["label"]]
            self.assertEqual(umbrella["attrs"]["data-hotspot-box"], "300,500,680,760")
            clicked = self.client.post(umbrella["attrs"]["action"], data=umbrella["data"], follow_redirects=True)
            self.assertIn('id="solo-evidence-1"', clicked.get_data(as_text=True))
            self.assertIn(self.draft["sequence"]["records"][1]["observation"], clicked.get_data(as_text=True))
            self.action(0, "inspect", target="0")
            self.action(0, "open")
            patched = self.action(0, "story_patch", value="[2, 0, 3]")
            self.assertIn('data-solo-solved="true"', patched.get_data(as_text=True))
            self.action(0, "next")
            for target in ("0", "1"):
                self.action(1, "inspect", target=target)
            self.action(1, "open")
            game, _ = compile_story_room(self.draft, picture=True)
            rotations = route_for_option(game["scenes"][1]["puzzle"], 1)
            solved = self.action(1, "story_route", value=json.dumps(rotations)).get_data(as_text=True)
            self.assertIn('data-solo-solved="true"', solved)
            self.action(1, "next")
            ended = self.action(2, "story_latch", value="[100, 100]").get_data(as_text=True)
            self.assertIn('data-solo-finished="true"', ended)
            self.assertIn(self.draft["ending"], ended)
            picture.assert_called_once_with(self.setting)
            story.assert_called_once_with(self.setting, image, "image/png")

    def test_image_error_prevents_the_second_request(self):
        error = StoryGenerationError("이미지 모델을 사용할 수 없어요.", 503)
        with patch("app.routes.story_room.generate_background", side_effect=error) as picture, \
                patch("app.routes.story_room.generate_image_story") as story:
            response = self.post("/generate-picture", setting=self.setting)
        picture.assert_called_once_with(self.setting)
        story.assert_not_called()
        self.assertEqual(response.status_code, 503)
        self.assertIn(str(error), response.get_data(as_text=True))
        self.assertIn(self.setting, response.get_data(as_text=True))

    def test_reversed_image_bounds_are_rejected(self):
        self.draft["sequence"]["records"][1]["box"] = [300, 760, 680, 500]
        with self.assertRaises(ValueError):
            compile_story_room(self.draft, picture=True)

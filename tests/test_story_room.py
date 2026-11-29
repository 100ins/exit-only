import io
import json
import re
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app import create_app
from app.game.solo_campaign import compile_story_room
from app.game.story_mechanics import route_for_option


class StoryRoomTest(unittest.TestCase):
    def setUp(self):
        self.app = create_app({"TESTING": True})
        instance = tempfile.TemporaryDirectory()
        self.addCleanup(instance.cleanup)
        self.app.instance_path = instance.name
        self.client = self.app.test_client()
        self.root = "/story-room"
        examples = Path(self.app.root_path) / "ai/examples/story_rooms.json"
        self.drafts = json.loads(examples.read_bytes())

    def token(self):
        with self.client.session_transaction() as session:
            return session["story_room_token"]

    def post(self, path, **fields):
        return self.client.post(self.root + path, data={"token": self.token(), **fields}, follow_redirects=True)

    def action(self, stage, action, **fields):
        return self.post("/action", stage=str(stage), action=action, **fields)

    def test_model_fields_make_a_playable_room_using_one_request(self):
        self.client.get(self.root)
        draft = self.drafts["theater"]
        draft["title"] = "비밀 공연의 마지막 표"
        draft["sequence"]["options"][2] = "나무 나침반"
        envelope = {"candidates": [{"finishReason": "STOP", "content": {"parts": [
            {"text": json.dumps(draft, ensure_ascii=False)},
        ]}}]}
        setting = "공연이 끝난 비 오는 극장"
        with patch.dict("os.environ", {"GEMINI_API_KEY": "fake-key-for-tests"}), \
                patch("app.ai.story_room.build_opener") as build_opener:
            transport = build_opener.return_value
            transport.open.return_value = io.BytesIO(json.dumps(envelope).encode("utf-8"))
            intro = self.post("/generate", setting=setting)
            transport.open.assert_called_once()
            sent = transport.open.call_args.args[0]
        payload = json.loads(sent.data)
        self.assertEqual(json.loads(payload["contents"][0]["parts"][0]["text"])["setting"], setting)
        self.assertIn(draft["title"], intro.get_data(as_text=True))
        self.assertIn('data-architecture="theater"', intro.get_data(as_text=True))

        self.post("/start")
        early = self.action(0, "next")
        self.assertIn('data-solo-stage="0"', early.get_data(as_text=True))
        early_patch = self.action(0, "story_patch", value="[2, 0, 3]")
        self.assertIn('data-solo-solved="false"', early_patch.get_data(as_text=True))
        for target in ("0", "1"):
            self.action(0, "inspect", target=target)
        patch_panel = self.action(0, "open").get_data(as_text=True)
        self.assertIn('value="story_patch"', patch_panel)
        self.assertIn("나무 나침반", patch_panel)
        rows = re.findall(r"<li data-evidence-row>(.*?)</li>", patch_panel)
        self.assertEqual(rows, ["나무 나침반", "유리 장미", "붉은 우산"])
        sequence_options = draft["sequence"]["options"]
        wrong_patch = self.action(0, "story_patch", value="[3, 0, 2]")
        self.assertIn('data-solo-solved="false"', wrong_patch.get_data(as_text=True))
        patched = self.action(0, "story_patch", value=json.dumps([sequence_options.index(row) for row in rows]))
        self.assertIn('data-solo-solved="true"', patched.get_data(as_text=True))
        self.action(0, "next")

        for target in ("0", "1"):
            self.action(1, "inspect", target=target)
        circuit_panel = self.action(1, "open").get_data(as_text=True)
        self.assertIn('value="story_route"', circuit_panel)
        game, _ = compile_story_room(draft)
        circuit = game["scenes"][1]["puzzle"]
        wrong_route = self.action(1, "story_route", value=json.dumps(route_for_option(circuit, 0)))
        self.assertIn('data-solo-solved="false"', wrong_route.get_data(as_text=True))
        old_submit = self.action(1, "submit", value="통로 차단기")
        self.assertIn('data-solo-solved="false"', old_submit.get_data(as_text=True))
        solved = self.action(1, "story_route", value=json.dumps(route_for_option(circuit, 1)))
        self.assertIn('data-solo-solved="true"', solved.get_data(as_text=True))

        exit_panel = self.action(1, "next").get_data(as_text=True)
        self.assertIn('value="story_latch"', exit_panel)
        incomplete_latch = self.action(2, "story_latch", value="[100, 0]")
        self.assertNotIn('data-solo-finished="true"', incomplete_latch.get_data(as_text=True))
        old_exit = self.action(2, "exit")
        self.assertNotIn('data-solo-finished="true"', old_exit.get_data(as_text=True))
        ended = self.action(2, "story_latch", value="[100, 100]").get_data(as_text=True)
        self.assertIn('data-solo-finished="true"', ended)
        self.assertEqual(ended.count(draft["ending"]), 1)

    def test_invalid_generation_preserves_input_and_does_not_publish(self):
        self.client.get(self.root)
        draft = self.drafts["station"]
        draft["decision"]["records"][0]["entries"] = [2, 0]
        with self.assertRaises(ValueError):
            compile_story_room(draft)
        self.post("/sample/theater")
        setting = "우주 정거장에 혼자 갇혔어"
        with patch("app.routes.story_room.generate_story_room", return_value=draft):
            response = self.post("/generate", setting=setting)
        self.assertEqual(response.status_code, 502)
        self.assertIn(setting, response.get_data(as_text=True))
        self.assertFalse((Path(self.app.instance_path) / "story_rooms").exists())
        intro = self.client.get(self.root + "/play").get_data(as_text=True)
        self.assertIn('data-architecture="theater"', intro)

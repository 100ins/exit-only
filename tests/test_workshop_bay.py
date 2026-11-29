import json
import re
import tempfile
import unittest
from pathlib import Path

from app import create_app
from app.game.workshop_bay import WorkshopError, validate_workshop


class WorkshopBayTest(unittest.TestCase):
    def setUp(self):
        self.app = create_app({"TESTING": True})
        instance = tempfile.TemporaryDirectory()
        self.addCleanup(instance.cleanup)
        self.app.instance_path = instance.name
        self.client = self.app.test_client()
        self.path = "/workshop/bay"
        sample = Path(self.app.root_path) / "ai/examples/workshop_bay.json"
        self.game = json.loads(sample.read_text(encoding="utf-8"))

    def initial(self):
        response = self.client.get(self.path)
        self.assertEqual(response.status_code, 200)
        match = re.search(rb'<script id="bay-initial" type="application/json">(.*?)</script>',
                          response.data, re.DOTALL)
        self.assertIsNotNone(match)
        return json.loads(match.group(1))

    def act(self, action, view, expected=200):
        response = self.client.post(self.path + "/action", json={
            "action_id": action, "revision": view["revision"],
        })
        self.assertEqual(response.status_code, expected, response.get_json())
        return response.get_json()

    def test_both_routes_and_shared_equipment_use_through_flask(self):
        verified = validate_workshop(self.game)
        self.assertEqual(verified["tool_targets"]["cable"], ["pump", "rail"])
        view = self.initial()
        self.assertEqual(view["source"], "sample")
        self.assertEqual(self.act("unlock_mechanical", view, 422)["state"]["hatch"], "locked")

        for method, route in verified["routes"].items():
            with self.subTest(method=method):
                reset = self.client.post(self.path + "/reset", json={"revision": view["revision"]})
                self.assertEqual(reset.status_code, 200)
                view = reset.get_json()
                for action in route:
                    next_view = self.act(action, view)
                    self.assertEqual(self.act(action, view, 409)["state"], next_view["state"])
                    view = next_view
                self.assertEqual(view["state"]["exit"], method)
                self.assertEqual(view["state"]["pressure"], "equal")
                self.assertEqual(view["state"]["cable"], "rail" if method == "mechanical" else "pump")
                self.assertEqual(view["moves"], len(route))
                self.assertEqual(len(view["record"]), len(route))

    def test_game_data_controls_which_tool_actions_are_rendered(self):
        rail_action = next(action for action in self.game["actions"] if action["id"] == "tie_rail")
        rail_action["label"] = "케이블 고리를 난간에 걸기"
        stored = {"source": "gemini", "model": "test-model", "game": self.game}
        path = Path(self.app.instance_path) / "workshop_bay_gemini.json"
        path.write_text(json.dumps(stored), encoding="utf-8")
        view = self.initial()
        self.assertEqual(view["source"], "gemini")
        action = next(action for action in view["actions"] if action["id"] == "tie_rail")
        self.assertEqual(action["label"], "케이블 고리를 난간에 걸기")
        self.assertEqual((action["tool"], action["object"], action["available"]), ("cable", "rail", False))

        rail_action["effects"]["cable"] = "console"
        with self.assertRaises(WorkshopError):
            validate_workshop(self.game)

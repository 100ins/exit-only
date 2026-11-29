import json
import re
import tempfile
import unittest
from pathlib import Path

from app import create_app
from app.game.workshop import validate_workshop


class WorkshopTest(unittest.TestCase):
    def setUp(self):
        self.app = create_app({"TESTING": True})
        instance = tempfile.TemporaryDirectory()
        self.addCleanup(instance.cleanup)
        self.app.instance_path = instance.name
        self.client = self.app.test_client()
        self.publication = Path(instance.name) / "workshop_gemini.json"
        source = Path(self.app.root_path) / "ai/examples/deep_sea_workshop.json"
        self.game = json.loads(source.read_text(encoding="utf-8"))

    def initial(self):
        response = self.client.get("/workshop")
        self.assertEqual(response.status_code, 200)
        match = re.search(rb'<script id="workshop-initial" type="application/json">(.*?)</script>',
                          response.data, re.DOTALL)
        self.assertIsNotNone(match)
        return json.loads(match.group(1))

    def publish(self, game):
        payload = {"source": "gemini", "model": "test-model", "game": game}
        self.publication.write_text(json.dumps(payload), encoding="utf-8")

    def test_published_actions_are_played_and_stale_updates_are_rejected(self):
        self.game["actions"][0].update(id="inspect_storage_latch", label="보관함 잠금쇠 젖히기")
        self.publish(self.game)
        view = self.initial()
        self.assertEqual(view["source"], "gemini")
        self.assertTrue(any(action["id"] == "inspect_storage_latch" for action in view["actions"]))

        for method, route in validate_workshop(self.game)["routes"].items():
            with self.subTest(method=method):
                reset = self.client.post("/workshop/reset", json={"revision": view["revision"]})
                self.assertEqual(reset.status_code, 200)
                view = reset.get_json()
                premature = self.client.post("/workshop/action", json={
                    "revision": view["revision"], "action_id": route[-1],
                })
                self.assertEqual(premature.status_code, 422)
                self.assertEqual(premature.get_json()["state"]["exit"], "inside")

                for action_id in route:
                    action = {"revision": view["revision"], "action_id": action_id}
                    response = self.client.post("/workshop/action", json=action)
                    self.assertEqual(response.status_code, 200, response.get_json())
                    view = response.get_json()
                    stale = self.client.post("/workshop/action", json=action)
                    self.assertEqual(stale.status_code, 409)
                    self.assertEqual(stale.get_json()["state"], view["state"])
                self.assertEqual(view["state"]["exit"], method)

    def test_invalid_publication_uses_playable_sample(self):
        self.game["actions"].pop()  # Removes the electrical escape.
        self.publish(self.game)
        with self.assertLogs(self.app.logger, level="WARNING"):
            view = self.initial()
        self.assertEqual(view["source"], "sample")
        self.assertTrue(any(action["id"] == "exit_electrical" for action in view["actions"]))

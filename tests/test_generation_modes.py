import json
import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app.game.expedition import validate_game
from app.game.generation import compile_game
from app import create_app
from scripts.generate_game import build_payload, generate_once
from scripts.verify_expedition import verify_candidate


ROOT = Path(__file__).resolve().parents[1]
PROMPTS = ROOT / "app" / "ai" / "prompts"


def read_published_fixture():
    path = ROOT / "tests" / "fixtures" / "expedition_sample.json"
    return json.loads(path.read_text(encoding="utf-8"))


def draft_from_fixture():
    draft = read_published_fixture()
    for room in draft["rooms"]:
        del room["action"]
    for field in ("answer", "hint", "instruction"):
        del draft["puzzle"][field]
    return draft


def settings(player_count):
    return {"player_count": player_count, "theme": "수신소", "difficulty": "보통"}


class GenerationModesTest(unittest.TestCase):
    def test_request_includes_only_the_selected_mode_and_common_rules(self):
        common = (PROMPTS / "game_generation.ko.txt").read_text(encoding="utf-8").strip()
        modes = {
            count: (PROMPTS / name).read_text(encoding="utf-8").strip()
            for count, name in [(1, "solo.ko.txt"), (2, "duo.ko.txt")]
        }
        for count in (1, 2):
            with self.subTest(count=count):
                payload = build_payload(settings(count))
                instructions = "\n".join(part["text"] for part in payload["systemInstruction"]["parts"])
                self.assertIn(common, instructions)
                self.assertIn(modes[count], instructions)
                other_count = 2 if count == 1 else 1
                self.assertNotIn(modes[other_count], instructions)
                schema = payload["generationConfig"]["responseJsonSchema"]
                self.assertNotIn("player_count", schema["properties"])
                room = schema["properties"]["rooms"]["items"]
                self.assertNotIn("action", room["properties"])
                self.assertNotIn("action", room["required"])
                puzzle = schema["properties"]["puzzle"]
                self.assertEqual(set(puzzle["properties"]), {"name", "key", "sequence"})
                self.assertEqual(set(puzzle["required"]), {"name", "key", "sequence"})

    def test_local_solution_with_leading_zero_can_be_played_in_both_modes(self):
        for count in (1, 2):
            with self.subTest(count=count):
                draft = draft_from_fixture()
                draft["puzzle"]["sequence"] = ["조개", "물결", "고래"]
                game = compile_game(draft, settings(count))
                self.assertEqual(game["player_count"], count)
                self.assertEqual(game["puzzle"]["answer"], "082")
                result = verify_candidate(game)
                self.assertEqual(result["escaped_players"], count)
                self.assertTrue(result["decoded_from_displayed_clues"])
                self.assertTrue(result["premature_actions_and_wrong_code_blocked"])

    def test_original_saved_game_still_plays_as_cooperative(self):
        game = read_published_fixture()
        self.assertNotIn("player_count", game)
        validate_game(game)
        result = verify_candidate(game)
        self.assertTrue(result["both_roles_escaped"])
        self.assertEqual(result["escaped_players"], 2)

    def test_inconsistent_or_model_supplied_rules_are_rejected(self):
        cases = [
            (("puzzle", "key", 1, "digit"), 2),
            (("puzzle", "key", 1, "digit"), "0"),
            (("puzzle", "key", 1, "symbol"), "조개"),
            (("puzzle", "key"), [  # The observed order now decodes to ascending 028.
                {"symbol": "조개", "digit": "8"},
                {"symbol": "고래", "digit": "0"},
                {"symbol": "물결", "digit": "2"},
            ]),
            (("puzzle", "sequence"), ["고래", "물결", "유령"]),
            (("puzzle", "sequence"), ["고래", "고래", "조개"]),
            (("puzzle", "sequence"), ["조개", "고래", "물결"]),  # Table order.
            (("puzzle", "sequence"), ["물결", "고래", "조개"]),  # Digits in descending order.
            (("rooms", 1, "role"), "A"),
            (("inventory",), ["열쇠"]),
            (("rooms", 0, "action"), "창문 깨기"),
            (("puzzle", "answer"), "280"),  # Even a correct answer is a server-owned field.
            (("rooms", 0, "description"), "명판에 280이라고 적혀 있다."),
            (("rooms", 0, "description"), "암호는 이팔공입니다."),
            (("briefing",), "명판에는 ２·８·０이 새겨져 있다."),
            (("rooms", 1, "clue"), "고래 = 2"),
            (("rooms", 0, "clue"), "고래 → 물결 → 조개"),
            (("objective",), "인벤토리를 열어 열쇠를 확인하세요."),
        ]
        for path, value in cases:
            with self.subTest(path=path, value=value):
                draft = draft_from_fixture()
                parent = draft
                for field in path[:-1]:
                    parent = parent[field]
                parent[path[-1]] = value
                with self.assertRaises(ValueError):
                    compile_game(draft, settings(2))

    def test_generation_publishes_only_after_a_successful_playthrough(self):
        for failure in (None, "draft", "playtest"):
            with self.subTest(failure=failure), tempfile.TemporaryDirectory() as directory:
                draft = draft_from_fixture()
                if failure == "draft":
                    del draft["rooms"]
                envelope = {"candidates": [{"finishReason": "STOP", "content": {
                    "parts": [{"text": json.dumps(draft, ensure_ascii=False)}],
                }}]}
                instance = Path(directory)
                response = io.BytesIO(json.dumps(envelope).encode())
                response.status = 200
                with patch("scripts.generate_game.urllib.request.build_opener") as transport, \
                        patch("scripts.generate_game.verify_candidate", wraps=verify_candidate) as playtest:
                    transport.return_value.open.return_value = response
                    if failure == "playtest":
                        playtest.side_effect = ValueError("모의 플레이 실패")
                    args = ("offline-test-key", build_payload(settings(1)), instance, "offline-model")
                    self.assertEqual(generate_once(*args), 1 if failure else 0)
                    self.assertEqual(generate_once(*args), 2)
                    self.assertEqual(playtest.call_count, 0 if failure == "draft" else 1)
                    transport.return_value.open.assert_called_once()
                archive = instance / "gemini"
                report = json.loads((archive / "report.json").read_text(encoding="utf-8"))
                self.assertEqual(report["attempts"], 1)
                self.assertEqual(report["status"], "invalid_response" if failure else "published")
                self.assertEqual(report.get("failure_stage"), failure)
                self.assertEqual(json.loads((archive / "candidate.json").read_bytes()), draft)
                game_path = instance / "gemini_game.json"
                self.assertEqual(game_path.exists(), not failure)
                client = create_app({"TESTING": True, "EXPEDITION_GAME_PATH": game_path}).test_client()
                page = client.get("/expedition")
                self.assertEqual(page.status_code, 422 if failure else 200)
                if failure:
                    self.assertIn("원정 검증 실패", page.get_data(as_text=True))


if __name__ == "__main__":
    unittest.main()

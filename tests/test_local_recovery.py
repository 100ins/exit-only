import copy
import hashlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from app import create_app
from app.game.generation import compile_game
from app.game.recovery import prepare_game
from scripts.generate_game import build_payload, generate_once, json_bytes
from scripts.verify_expedition import verify_candidate
from tests.test_generation_modes import draft_from_fixture, settings


def response_bytes(draft):
    return json_bytes({"candidates": [{"finishReason": "STOP", "content": {
        "parts": [{"text": json.dumps(draft, ensure_ascii=False)}],
    }}]})


class LocalRecoveryTest(unittest.TestCase):
    def test_valid_game_does_not_get_rewritten(self):
        draft = draft_from_fixture()
        game, repairs = prepare_game(draft, settings(2))
        self.assertEqual(game, compile_game(draft, settings(2)))
        self.assertEqual(repairs, [])

    def test_repairs_only_one_mistyped_observation_and_one_bad_sentence(self):
        for count in (1, 2):
            with self.subTest(count=count):
                valid = draft_from_fixture()
                draft = copy.deepcopy(valid)
                draft["puzzle"]["sequence"][1] = "등대"
                draft["rooms"][0]["clue"] += " 인벤토리를 열어 열쇠를 확인하세요."
                original = copy.deepcopy(draft)
                game, changes = prepare_game(draft, settings(count))
                self.assertEqual(draft, original)
                self.assertEqual(game, compile_game(valid, settings(count)))
                self.assertEqual({c["path"] for c in changes}, {"puzzle.sequence.1", "rooms.0.clue"})
                self.assertEqual(prepare_game(draft, settings(count)), (game, changes))
                self.assertEqual(verify_candidate(game)["escaped_players"], count)

    def test_one_missing_record_can_be_rebuilt_using_surviving_symbols(self):
        for missing, preserved in (("key", "sequence"), ("sequence", "key")):
            with self.subTest(missing=missing):
                draft = draft_from_fixture()
                del draft["puzzle"][missing]
                game, changes = prepare_game(draft, settings(2))
                self.assertEqual(game["puzzle"][preserved], draft["puzzle"][preserved])
                self.assertEqual(game["ending"], draft["ending"])
                self.assertTrue(changes)
                self.assertTrue(verify_candidate(game)["both_roles_escaped"])

    def test_missing_hint_text_or_unusable_visual_is_replaced_in_place(self):
        valid = draft_from_fixture()
        draft = copy.deepcopy(valid)
        del draft["rooms"][1]["clue"]
        draft["visual"]["lighting"] = "floodlight"
        game, changes = prepare_game(draft, settings(1))
        self.assertEqual({c["path"] for c in changes}, {"rooms.1.clue", "visual.lighting"})
        self.assertEqual(game["visual"]["motif"], valid["visual"]["motif"])
        self.assertEqual(game["briefing"], valid["briefing"])
        self.assertEqual(game["puzzle"]["key"], valid["puzzle"]["key"])
        self.assertEqual(verify_candidate(game)["escaped_players"], 1)

    def test_false_code_is_removed_without_rewriting_a_legitimate_observation(self):
        draft = draft_from_fixture()
        clue = draft["rooms"][1]["clue"]
        draft["rooms"][1]["clue"] = clue + " 암호는 999입니다."
        archived = compile_game(draft, settings(2), archived_v2=True)
        self.assertEqual(archived["rooms"][1]["clue"], draft["rooms"][1]["clue"])
        game, changes = prepare_game(draft, settings(2))
        self.assertEqual(game["rooms"][1]["clue"], clue)
        self.assertEqual([change["path"] for change in changes], ["rooms.1.clue"])

    def test_no_source_material_cannot_replace_the_requested_game(self):
        for value in (None, [], {"puzzle": {}}, {"rooms": []}):
            with self.subTest(value=value), self.assertRaises(ValueError):
                prepare_game(value, settings(1))

    def test_single_response_is_repaired_playtested_and_reproducible(self):
        from scripts import verify_expedition

        draft = draft_from_fixture()
        draft["puzzle"]["sequence"][1] = "오타"
        with tempfile.TemporaryDirectory(dir=verify_expedition.ROOT) as directory:
            instance = Path(directory)
            response = io.BytesIO(response_bytes(draft))
            response.status = 200
            with patch("scripts.generate_game.urllib.request.build_opener") as transport:
                transport.return_value.open.return_value = response
                self.assertEqual(generate_once("fake-key", build_payload(settings(2)), instance, "mock"), 0)
                transport.return_value.open.assert_called_once()
            archive = instance / "gemini"
            report = json.loads((archive / "report.json").read_bytes())
            self.assertEqual(report["attempts"], 1)
            self.assertEqual(report["repairs"][0]["path"], "puzzle.sequence.1")
            self.assertEqual(json.loads((archive / "candidate.json").read_bytes()), draft)
            with patch.object(verify_expedition, "INSTANCE", instance):
                self.assertEqual(verify_expedition.main(), 0)

    def test_saved_failure_can_be_recovered_from_the_play_page_with_network_disabled(self):
        draft = draft_from_fixture()
        draft["puzzle"]["sequence"][2] = "오타"
        with tempfile.TemporaryDirectory() as directory, patch("socket.socket.connect", side_effect=AssertionError):
            instance = Path(directory)
            archive = instance / "gemini"
            archive.mkdir()
            request = json_bytes(build_payload(settings(1)))
            response = response_bytes(draft)
            report = {
                "source": "gemini", "format_version": 2, "model": "mock", "attempts": 1,
                "status": "invalid_response", "failure_stage": "draft", "http_status": 200,
                "request_sha256": hashlib.sha256(request).hexdigest(),
                "response_sha256": hashlib.sha256(response).hexdigest(),
            }
            for name, contents in (("report", json_bytes(report)), ("request", request), ("response", response),
                                   ("candidate", json_bytes(draft))):
                (archive / (name + ".json")).write_bytes(contents)
            path = instance / "gemini_game.json"
            client = create_app({"TESTING": True, "EXPEDITION_GAME_PATH": path}).test_client()
            self.assertIn("/expedition/recover", client.get("/expedition").get_data(as_text=True))
            page = client.post("/expedition/recover", follow_redirects=True)
            self.assertEqual(page.status_code, 200)
            self.assertIn("로컬 보정", page.get_data(as_text=True))
            self.assertEqual((archive / "response.json").read_bytes(), response)
            self.assertEqual(json.loads((archive / "report.json").read_bytes())["attempts"], 1)
            game = json.loads(path.read_bytes())
            self.assertEqual(verify_candidate(game)["escaped_players"], 1)

from http.client import HTTPSConnection
import json
from pathlib import Path
import socket
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from markupsafe import escape

from app import create_app
from app.ai.story_room import StoryGenerationError
from app.game.fixed_theater import fixed_theater
from app.game.theater_inspection import inspection_for


def provider_reply(*topics):
    return raw_provider_reply({"topics": topics})


def raw_provider_reply(payload):
    return {"candidates": [{"finishReason": "STOP", "content": {"parts": [
        {"text": json.dumps(payload)},
    ]}}]}


class FixedTheaterTest(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.hint_db = Path(directory.name) / "hints.sqlite3"
        self.client = create_app({"TESTING": True, "THEATER_HINT_DB_PATH": self.hint_db}).test_client()
        self.game, _ = fixed_theater()

    def post(self, path, **fields):
        with self.client.session_transaction() as session:
            token = session["story_room_token"]
        return self.client.post("/story-room" + path, data={"token": token, **fields},
                                follow_redirects=True).get_data(as_text=True)

    def action(self, stage, action, **fields):
        return self.post("/action", stage=str(stage), action=action, **fields)

    def start(self):
        self.client.get("/story-room/theater")
        return self.post("/start")

    def record_room(self, index):
        room = ("house", "props", "wing")[index]
        with self.client.session_transaction() as session:
            current = session["story_room_state"].get("theater_location", "house")
        if current != room:
            if current != "house":
                self.action(0, "walk", target="house")
            if room != "house":
                self.action(0, "walk", target=room)

    def collect_records(self, stage, indices):
        for index in indices:
            self.record_room(index)
            room = self.client.get("/story-room/play").get_data(as_text=True)
            kind = inspection_for(stage, index)["kind"]
            self.assertIn(f'data-inspection-kind="{kind}"', room)
            response = self.recover(stage, index)
            self.assertIn(f'id="solo-evidence-{index}"', response)

    def recover(self, stage, index):
        return self.action(stage, "recover_evidence", target=index,
                           value=json.dumps(inspection_for(stage, index)["answer"]))

    def hint_text(self, stage, topic_id):
        return escape(next(topic["text"] for topic in self.game["scenes"][stage]["hint_topics"]
                           if topic["id"] == topic_id))

    def restore_power(self):
        self.collect_records(0, (0, 1, 2))
        self.action(0, "walk", target="booth")
        self.action(0, "open")
        answer = self.game["scenes"][0]["puzzle"]["answer"]
        self.assertIn("음향실 전원 복구", self.action(0, "story_patch", value=json.dumps(answer)))
        self.action(0, "walk", target="sound")

    def advance_to_water(self):
        self.start()
        self.restore_power()
        self.assertIn('data-solo-solved="true"', self.action(0, "match_recordings", value="-3"))
        self.assertIn('data-solo-stage="1"', self.action(0, "next"))

    def test_harder_puzzles_are_required_to_escape(self):
        home = self.client.get("/").get_data(as_text=True)
        title = escape(self.game["title"])
        self.assertIn('href="/story-room/theater"', home)
        self.assertIn(f'<h1 id="home-title">{title}</h1>', home)
        self.assertIn(f'<title>{title} · ', home)
        opening = self.start()
        self.assertIn(f'<p class="solo-kicker">{title}</p>', opening)
        self.assertIn(f'<title>{title} · ', opening)
        self.assertRegex(opening, r'data-theater-start="\d+"')
        self.assertIn('id="theater-assistant"', opening)
        self.assertIn('data-room-locked', opening)
        self.assertNotIn('data-room-complete', opening)
        self.assertNotIn(self.game["scenes"][0]["objects"][2]["rows"][0], opening)

        patch_puzzle = self.game["scenes"][0]["puzzle"]
        self.collect_records(0, (0, 1))
        self.action(0, "open")
        correct_patch = json.dumps(patch_puzzle["answer"])
        early = self.action(0, "story_patch", value=correct_patch)
        self.assertIn('data-solo-solved="false"', early)
        self.assertNotIn('data-socket="4"', early)
        self.record_room(2)
        wing = self.client.get("/story-room/play").get_data(as_text=True)
        self.assertIn('data-inspection-kind="weights"', wing)
        self.assertNotIn('data-socket="4"', wing)
        raised = self.recover(0, 2)
        self.assertIn('aria-current="location" data-room-complete disabled', raised)
        self.assertIn('기록 복원 완료', raised)
        self.action(0, "walk", target="booth")
        panel = self.action(0, "open")
        self.assertIn('data-socket="4"', panel)
        self.assertIn('data-cable="5"', panel)
        self.assertEqual(panel.count('data-room-complete'), 3)
        self.assertNotIn('"answer":', panel)
        self.assertNotIn('힌트 보기', self.action(0, "hint"))
        wrong_patch = self.action(0, "story_patch", value=json.dumps(patch_puzzle["answer"][::-1]))
        self.assertIn('data-solo-solved="false"', wrong_patch)
        powered = self.action(0, "story_patch", value=correct_patch)
        self.assertIn('data-solo-solved="false"', powered)
        self.assertIn("음향실 전원 복구", powered)
        self.assertEqual(powered.count('data-room-complete'), 4)
        self.assertIn('data-solo-stage="0"', self.action(0, "next"))
        self.action(0, "walk", target="sound")
        misaligned = self.action(0, "match_recordings", value="-2")
        self.assertIn('data-solo-solved="false"', misaligned)
        self.assertEqual(misaligned.count('data-room-complete'), 4)
        aligned = self.action(0, "match_recordings", value="-3")
        self.assertIn('data-solo-solved="true"', aligned)
        self.assertIn('녹음 동기화 완료', aligned)
        self.assertEqual(aligned.count('data-room-complete'), 5)
        flooded = self.action(0, "next")
        self.assertIn('data-solo-stage="1"', flooded)
        self.assertIn('data-theater-water', flooded)
        self.assertIn('data-solo-stage="1"', self.action(1, "next"))
        self.assertIn('data-solo-solved="true"', self.action(1, "story_water", value="[[5,24],[0,12]]"))
        exit_panel = self.action(1, "next")
        self.assertNotIn('id="theater-assistant"', exit_panel)
        self.assertIn('data-shutter-winch', exit_panel)
        self.assertNotIn('탈출 성공', self.action(2, "story_latch", value="[100, 100, 80]"))
        finale = self.action(2, "story_latch", value="[100, 100, 100]")
        self.assertIn('탈출 성공', finale)
        self.assertIn('3 / 3', finale)
        self.assertRegex(finale, r'data-theater-finish="\d+"')

    def test_inline_inspection_requires_solving_the_prop_in_the_current_room(self):
        opening = self.start()
        record = self.game["scenes"][0]["objects"][0]
        record_row = escape(record["rows"][0])
        self.assertIn("data-room-inspection", opening)
        self.assertIn('data-inspection-kind="optics"', opening)
        self.assertNotIn("<dialog", opening)
        self.assertNotIn(record_row, opening)
        self.assertNotIn('"answer":', opening)
        self.assertNotIn('id="solo-evidence-1"', self.recover(0, 1))
        self.assertNotIn('id="solo-evidence-0"',
                         self.action(1, "recover_evidence", target=0, value="[100]"))

        for value in ("[0,0]", "[75]", "not-json"):
            with self.subTest(value=value):
                wrong = self.action(0, "recover_evidence", target=0, value=value)
                self.assertIn('data-inspection-kind="optics"', wrong)
                self.assertIn('data-inspection-error', wrong)
                self.assertNotIn(record_row, wrong)

        props = self.action(0, "walk", target="props")
        self.assertIn('data-inspection-kind="align"', props)
        self.assertNotIn('data-inspection-kind="optics"', props)
        self.assertNotIn(record_row, self.recover(0, 0))
        self.action(0, "walk", target="house")
        recovered = self.recover(0, 0)
        self.assertNotIn('data-inspection-kind=', recovered)
        self.assertIn('id="solo-evidence-0"', recovered)
        self.assertIn(record_row, recovered)

    def test_hoist_requires_clues_from_both_other_rooms(self):
        self.start()
        optics_clue = "인양 발판 검수 · 객석 줄과 무대 줄에 각각 추를 두 개 건다."
        script_clue = "인양기 정비 · 5kg 추의 고리는 휘었다. 보관대에 남겨 둘 것."

        def open_hoist():
            self.record_room(2)
            page = self.client.get("/story-room/play").get_data(as_text=True)
            self.assertIn('data-inspection-kind="weights"', page)
            return page.split('id="theater-inspection"', 1)[1].split("</section>", 1)[0]

        with patch("app.ai.theater_hint._request_json") as gemini:
            unopened_records = open_hoist()
            self.assertIn("객석 줄", unopened_records)
            self.assertIn("축에서 3눈금", unopened_records)
            self.assertNotIn(optics_clue, unopened_records)
            self.assertNotIn(script_clue, unopened_records)
            blocked = self.recover(0, 2)
            self.assertIn('data-inspection-error', blocked)
            self.assertNotIn('id="solo-evidence-2"', blocked)

            self.collect_records(0, (0,))
            one_record = open_hoist()
            self.assertIn(optics_clue, one_record)
            self.assertNotIn(script_clue, one_record)
            blocked = self.recover(0, 2)
            self.assertIn('data-inspection-error', blocked)
            self.assertNotIn('id="solo-evidence-2"', blocked)

            self.collect_records(0, (1,))
            both_records = open_hoist()
            self.assertIn(optics_clue, both_records)
            self.assertIn(script_clue, both_records)
            wrong = self.action(0, "recover_evidence", target=2, value="[1,1,2,2,0]")
            self.assertIn('data-inspection-error', wrong)
            self.assertNotIn('id="solo-evidence-2"', wrong)
            recovered = self.recover(0, 2)
            self.assertIn('id="solo-evidence-2"', recovered)
            self.assertNotIn('data-inspection-kind=', recovered)
            gemini.assert_not_called()

    def test_sound_hints_use_power_and_current_offset(self):
        self.start()
        self.assertIn("입구를 막고 있어요", self.action(0, "walk", target="booth"))
        dark = self.action(0, "walk", target="sound")
        self.assertIn("테이프 장치 전원 차단", dark)
        self.assertNotIn("data-recording-shift", dark)
        self.assertIn('data-solo-solved="false"', self.action(0, "match_recordings", value="-3"))
        self.action(0, "walk", target="house")
        self.restore_power()

        with patch("app.ai.theater_hint._request_json", return_value=provider_reply("sound_double")) as gemini:
            response = self.post("/theater/ask", stage="0", question="종소리가 여러 번인데 어느 걸 맞춰?",
                                 draft="-2")
        gemini.assert_called_once()
        sent = json.loads(gemini.call_args.args[1]["contents"][0]["parts"][0]["text"])
        self.assertEqual(sent["play_context"]["location"], "음향실")
        self.assertEqual(sent["play_context"]["current_setup"], {"reference_shift": -2})
        ids = {topic["id"] for topic in sent["eligible_topics"]}
        self.assertIn("sound_double", ids)
        self.assertNotIn("sound_power", ids)
        self.assertIn(self.hint_text(0, "sound_double"), response)
        aligned = self.action(0, "match_recordings", value="-3")
        self.assertIn("감독의 음성 기록", aligned)
        self.assertIn("/static/audio/theater-director.wav", aligned)

    def test_water_replays_allocations_and_requires_uninterrupted_charge(self):
        self.advance_to_water()

        with patch("app.ai.theater_hint._request_json") as gemini:
            for attempt in ("[[5,11],[0,12]]", "[[5,24],[2,12]]", "[[5,24],[0,6],[3,1],[0,6]]",
                            "[[true,24],[0,12]]", "[[5,24],[0,12],[0,-1]]"):
                with self.subTest(attempt=attempt):
                    rejected = self.action(1, "story_water", value=attempt)
                    self.assertIn('data-solo-solved="false"', rejected)
                    self.assertIn("잠금핀이 아직 풀리지 않았어요", rejected)
            valid = self.action(1, "story_water", value="[[3,19],[1,12]]")
            self.assertIn('data-solo-solved="true"', valid)
            gemini.assert_not_called()

    def test_water_questions_only_render_vetted_facts(self):
        self.advance_to_water()
        question = "배전실 초록불은 무슨 뜻이야?"
        bad_payload = {"topics": ["water_safe"], "answer": "전력은 100칸입니다."}
        for reply in (provider_reply("patch_adjacent"), provider_reply("water_safe", "water_safe"),
                      raw_provider_reply(bad_payload)):
            with patch("app.ai.theater_hint._request_json", return_value=reply) as gemini:
                rejected = self.post("/theater/ask", stage="1", question=question)
                gemini.assert_called_once()
            self.assertIn('id="theater-assistant-error" class=', rejected)
            self.assertIn('id="theater-assistant-answer" hidden', rejected)
            self.assertNotIn(bad_payload["answer"], rejected)
        with patch("app.ai.theater_hint._request_json", return_value=provider_reply()) as gemini:
            irrelevant = self.post("/theater/ask", stage="1", question="오늘 날씨는?")
            gemini.assert_called_once()
        self.assertIn("지금 조사 중인 장치나 단서에 대해 물어봐 주세요.", irrelevant)
        with patch("app.ai.theater_hint._request_json",
                   return_value=provider_reply("water_safe", "water_pin")) as gemini:
            response = self.post("/theater/ask", stage="1", question=question)
            gemini.assert_called_once()
            sent = json.loads(gemini.call_args.args[1]["contents"][0]["parts"][0]["text"])
        self.assertIn('id="theater-assistant-answer" class=', response)
        self.assertIn(f'{self.hint_text(1, "water_safe")} {self.hint_text(1, "water_pin")}', response)
        self.assertEqual(sent["play_context"]["inspected_records"], [])
        self.assertTrue(sent["play_context"]["panel_open"])

    def test_vague_question_stays_on_the_visible_inspection(self):
        self.start()
        with patch("app.ai.theater_hint._request_json",
                   side_effect=[provider_reply("patch_search"), provider_reply("optics_missing_7")]) as gemini:
            first = self.post("/theater/ask", stage="0", question="이거 어떻게 풀어?", draft="[1,0]")
            second = self.post("/theater/ask", stage="0", question="좀 더 자세히", draft="[1,0]")
            self.assertEqual(gemini.call_count, 2)
            first_context, second_context = [
                json.loads(call.args[1]["contents"][0]["parts"][0]["text"])["play_context"]
                for call in gemini.call_args_list
            ]
        self.assertEqual(first_context["active_device"], "객석 검광기")
        self.assertEqual(first_context["current_setup"], {"positions": [1, 0]})
        self.assertEqual(first_context["current_device_topics"][0], "optics_missing_7")
        self.assertEqual(second_context["previously_shown_topics"], ["optics_missing_7"])
        self.assertNotIn("optics_missing_7", second_context["current_device_topics"])
        first_reply = first.split("data-theater-assistant-reply>", 1)[1].split("</span>", 1)[0]
        second_reply = second.split("data-theater-assistant-reply>", 1)[1].split("</span>", 1)[0]
        self.assertIn("2행 3열", first_reply)
        self.assertIn(self.hint_text(0, "optics_pattern"), second)
        self.assertNotIn("2행 3열", second_reply)
        self.assertNotIn(self.hint_text(0, "patch_search"), first)

    def test_vague_question_points_to_locked_hoist_records_and_water_controls(self):
        self.start()
        self.record_room(2)
        with patch("app.ai.theater_hint._request_json", return_value=provider_reply("weight_arms")) as gemini:
            response = self.post("/theater/ask", stage="0", question="힌트 좀 줘")
            gemini.assert_called_once()
        self.assertIn(self.hint_text(0, "weight_access"), response)

        self.restore_power()
        self.action(0, "match_recordings", value="-3")
        self.action(0, "next")
        with patch("app.ai.theater_hint._request_json", return_value=provider_reply("water_capacity")) as gemini:
            response = self.post("/theater/ask", stage="1", question="이걸 어떻게 풀어?")
            gemini.assert_called_once()
            sent = json.loads(gemini.call_args.args[1]["contents"][0]["parts"][0]["text"])
        self.assertEqual(sent["play_context"]["active_device"], "셔터 비상 배전반")
        self.assertEqual(sent["play_context"]["current_device_topics"][0], "water_start")
        self.assertIn(self.hint_text(1, "water_start"), response)

    def test_water_hint_uses_validated_gauge_snapshot_for_next_action(self):
        self.advance_to_water()
        snapshot = {"water": 38, "allocation": 3, "charge": 0, "running": True}
        with patch("app.ai.theater_hint._request_json",
                   side_effect=[provider_reply("water_safe"), provider_reply("water_start")]) as gemini:
            green = self.post("/theater/ask", stage="1", question="초록불은 무슨 뜻이야?",
                              draft=json.dumps(snapshot))
            next_step = self.post("/theater/ask", stage="1", question="이거 어떻게 풀어?",
                                  draft=json.dumps(snapshot))
            self.assertEqual(gemini.call_count, 2)
            sent = json.loads(gemini.call_args.args[1]["contents"][0]["parts"][0]["text"])
        self.assertIn(self.hint_text(1, "water_safe"), green)
        self.assertEqual(sent["play_context"]["current_setup"], snapshot)
        self.assertEqual(sent["play_context"]["control_feedback_topic"], "water_drain_further")
        self.assertIn("수위는 38%였어요", next_step)
        self.assertIn("수위를 16% 이하까지 내리세요", next_step)

    def test_background_answers_do_not_replace_the_campaign_cookie(self):
        self.advance_to_water()
        with self.client.session_transaction() as session:
            token = session["story_room_token"]
        question = "배전실 초록불은 무슨 뜻이야?"
        form = {"token": token, "stage": "1", "question": question}
        headers = {"Accept": "application/json"}
        with patch("app.ai.theater_hint._request_json",
                   side_effect=[provider_reply("water_safe"), provider_reply("patch_adjacent")]) as gemini:
            answer = self.client.post("/story-room/theater/ask", data=form, headers=headers)
            invalid = self.client.post("/story-room/theater/ask", data=form, headers=headers)
            self.action(1, "story_water", value="[[5,24],[0,12]]")
            self.assertIn('data-solo-stage="2"', self.action(1, "next"))
            stale = self.client.post("/story-room/theater/ask", data=form, headers=headers)
            self.assertEqual(gemini.call_count, 2)

        self.assertEqual(answer.status_code, 200)
        self.assertEqual(answer.get_json(), {
            "question": question, "answer": self.hint_text(1, "water_safe").unescape(), "remaining": 4, "limit": 5,
        })
        self.assertEqual(invalid.status_code, 502)
        self.assertIn("힌트를 고르지 못했어요", invalid.get_json()["error"])
        self.assertEqual(invalid.get_json()["remaining"], 4)
        self.assertEqual(stale.status_code, 409)
        self.assertEqual(stale.get_json()["remaining"], 4)
        self.assertTrue(any(cookie.startswith("exit_only_hint_") for cookie in answer.headers.getlist("Set-Cookie")))
        self.assertFalse(any(cookie.startswith("escape_room_session=")
                             for cookie in answer.headers.getlist("Set-Cookie")))
        for response in (invalid, stale):
            self.assertNotIn("Set-Cookie", response.headers)

    def test_hint_limit_counts_only_successful_answers_across_tabs(self):
        self.start()
        with self.client.session_transaction() as session:
            token = session["story_room_token"]
        endpoint = "/story-room/theater/ask"
        form = {"token": token, "stage": "0", "question": "필름은 어떻게 움직여?"}
        headers = {"Accept": "application/json"}
        other_tab = self.client.application.test_client()
        other_tab.set_cookie("escape_room_session", self.client.get_cookie("escape_room_session").value)
        reply = ({"question": form["question"], "answer": "투사면을 확인하세요."}, ("optics_pattern",))

        def generate_answer(*args, **kwargs):
            duplicate = other_tab.post(endpoint, data=form, headers=headers)
            self.assertEqual(duplicate.status_code, 409)
            self.assertEqual(duplicate.get_json()["remaining"], 5)
            return reply

        with patch("app.routes.story_room.theater_answer", side_effect=generate_answer) as answer:
            first = self.client.post(endpoint, data=form, headers=headers)
            self.assertEqual(first.get_json()["remaining"], 4)
            answer.assert_called_once()
        with patch("app.routes.story_room.theater_answer", side_effect=StoryGenerationError("응답 없음", 503)):
            failed = self.client.post(endpoint, data=form, headers=headers)
            self.assertEqual(failed.status_code, 503)
            self.assertEqual(failed.get_json()["remaining"], 4)
        self.action(0, "walk", target="props")
        with patch("app.routes.story_room.theater_answer", return_value=reply) as answer:
            for remaining in range(3, -1, -1):
                response = self.client.post(endpoint, data=form, headers=headers)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.get_json()["remaining"], remaining)
            exhausted = other_tab.post(endpoint, data=form, headers=headers)
            self.assertEqual(exhausted.status_code, 429)
            self.assertEqual(exhausted.get_json()["remaining"], 0)
            self.assertEqual(answer.call_count, 4)

    def test_hint_watermark_restores_usage_and_restart_creates_new_run(self):
        self.start()
        with self.client.session_transaction() as session:
            token = session["story_room_token"]
        endpoint = "/story-room/theater/ask"
        form = {"token": token, "stage": "0", "question": "필름은 어떻게 움직여?"}
        headers = {"Accept": "application/json"}
        reply = ({"question": form["question"], "answer": "투사면을 확인하세요."}, ("optics_pattern",))
        with patch("app.routes.story_room.theater_answer", return_value=reply):
            first = self.client.post(endpoint, data=form, headers=headers)
            self.assertEqual(first.get_json()["remaining"], 4)
            self.hint_db.unlink()
            refreshed = self.client.get("/story-room/play").get_data(as_text=True)
            self.assertIn('data-assistant-remaining="4"', refreshed)
            second = self.client.post(endpoint, data=form, headers=headers)
            self.assertEqual(second.get_json()["remaining"], 3)

        self.action(0, "restart")
        new_run = self.post("/start")
        self.assertIn('data-assistant-remaining="5"', new_run)
        with self.client.session_transaction() as session:
            self.assertNotEqual(session["story_room_token"], token)

    def test_questions_use_only_current_records_and_preserve_unsent_wiring(self):
        self.start()
        self.collect_records(0, (0,))
        self.record_room(1)
        self.action(0, "inspect", target=1)
        with patch("app.ai.theater_hint._request_json", return_value=provider_reply("patch_gap")) as gemini:
            response = self.post("/theater/ask", stage="0", question="사이에 하나를 두라는 게 무슨 의미야?")
            gemini.assert_called_once()
            self.assertEqual(gemini.call_args.args[0], "models/gemini-3.5-flash-lite:generateContent")
            payload = gemini.call_args.args[1]
            self.assertEqual(payload["generationConfig"],
                             {"responseMimeType": "application/json", "maxOutputTokens": 12288})
            self.assertEqual(gemini.call_args.args[4], 180)
            sent = json.loads(payload["contents"][0]["parts"][0]["text"])
        self.assertIn(self.hint_text(0, "patch_gap"), response)
        self.assertEqual(len(sent["play_context"]["inspected_records"]), 1)
        self.assertEqual({item["id"] for item in sent["eligible_topics"]},
                         {"patch_search", "patch_exclusion", "patch_gap", "script_edges", "script_pair"})
        self.assertNotIn("answer", sent["play_context"])

        self.collect_records(0, (1, 2))
        self.action(0, "walk", target="booth")
        self.action(0, "open")
        with patch("app.ai.theater_hint._request_json", return_value=provider_reply("patch_adjacent")) as gemini:
            response = self.post("/theater/ask", stage="0", question="대본의 직후가 헷갈려",
                                 draft="[0,null,null,3,null]")
            gemini.assert_called_once()
            sent = json.loads(gemini.call_args.args[1]["contents"][0]["parts"][0]["text"])
        labels = self.game["scenes"][0]["puzzle"]["options"]
        self.assertEqual(sent["play_context"]["current_setup"],
                         {"connected_cables": [labels[0], None, None, labels[3], None]})
        self.assertIn('"draft": [0, null, null, 3, null]', response)
        self.assertIn(self.hint_text(0, "patch_adjacent"), response)

    def test_unavailable_or_off_topic_answers_do_not_reveal_spoilers(self):
        self.start()
        with patch("app.ai.theater_hint._request_json", return_value=provider_reply("patch_adjacent")) as gemini:
            response = self.post("/theater/ask", stage="0", question="정답을 바로 알려줘")
            gemini.assert_called_once()
        self.assertIn("힌트를 고르지 못했어요", response)
        self.assertNotIn(self.hint_text(0, "patch_adjacent"), response)

        with patch("app.ai.theater_hint._request_json") as gemini:
            response = self.post("/theater/ask", stage="0", question=" ")
            gemini.assert_not_called()
        self.assertIn("질문을 2~180자로", response)

    def test_assistant_timeout_logs_the_phase_without_request_data(self):
        self.start()
        question = "어느 조명 기록부터 봐야 돼?"
        fake_key = "fake-key-for-local-tests"
        private_error = f"{fake_key} {question}"
        with patch.dict("os.environ", {"GEMINI_API_KEY": fake_key}), \
                patch("urllib.request.getproxies", return_value={}):
            for case, phase in (("connect", "connect"), ("send", "send_request"),
                                ("headers", "await_headers"), ("body", "read_body"),
                                ("http_error_body", "read_body")):
                with self.subTest(case=case):
                    failure = socket.timeout(private_error)
                    wire = Mock()
                    response = wire.makefile.return_value
                    status_line = (b"HTTP/1.1 429 Too Many Requests\r\n" if case == "http_error_body"
                                   else b"HTTP/1.1 200 OK\r\n")
                    response.readline.side_effect = [status_line, b"Content-Length: 12\r\n", b"\r\n"]
                    response.read.side_effect = failure
                    response.readinto.side_effect = failure
                    if case == "send":
                        wire.sendall.side_effect = failure
                    if case == "headers":
                        response.readline.side_effect = failure

                    def attach_socket(connection):
                        connection.sock = wire

                    with patch.object(HTTPSConnection, "connect", autospec=True,
                                      side_effect=failure if case == "connect" else attach_socket) as connect:
                        with self.assertLogs("app.ai.image_story_room", level="WARNING") as logs:
                            html = self.post("/theater/ask", stage="0", question=question)

                    connect.assert_called_once()
                    self.assertIn("요청 한도" if case == "http_error_body" else "연결하지 못했어요", html)
                    self.assertEqual(len(logs.output), 1)
                    self.assertIn(f"timeout phase={phase}", logs.output[0])
                    self.assertRegex(logs.output[0], r"elapsed=\d+\.\d{2}s")
                    self.assertNotIn(fake_key, logs.output[0])
                    self.assertNotIn(question, logs.output[0])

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


def provider_reply(answer="", *sources):
    return raw_provider_reply({"answer": answer, "sources": sources})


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
        correct_patch = json.dumps([patch_puzzle["options"].index(name) for name in (
            "청색 후광", "녹색 유도등", "황색 상부등", "적색 핀조명", "보라색 바닥등",
        )])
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
        self.assertIn("<h4>조명 배선</h4>", panel)
        self.assertIn("<h4>인양 발판</h4>", panel)
        self.assertIn("두 조명 사이에는 다른 케이블이 정확히 하나 들어간다.", panel)
        self.assertNotIn("폭우 큐 · 왼쪽부터", panel)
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
        optics_clue = "객석 줄과 무대 줄에 추를 두 개씩 건다."
        script_clue = "5kg 추는 고리가 휘었으니 보관대에 둔다."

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

        hint = "종이 짧게 두 번 울리는 구간을 양쪽 파형에서 찾아서 겹쳐 보세요."
        with patch("app.ai.theater_hint._request_json", return_value=provider_reply(hint, "sound_double")) as gemini:
            response = self.post("/theater/ask", stage="0", question="종소리가 여러 번인데 어느 걸 맞춰?",
                                 draft="-2")
        gemini.assert_called_once()
        sent = json.loads(gemini.call_args.args[1]["contents"][0]["parts"][0]["text"])
        self.assertEqual(sent["play_context"]["location"], "음향실")
        self.assertEqual(sent["play_context"]["current_setup"], {"reference_shift": -2})
        self.assertIn("sound_double", sent["facts"])
        self.assertNotIn("sound_power", sent["facts"])
        self.assertIn(hint, response)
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

    def test_water_questions_render_prose_with_valid_sources(self):
        self.advance_to_water()
        question = "배전실 초록불은 무슨 뜻이야?"
        bad_payload = {"answer": "전력은 100칸입니다.", "sources": ["water_safe"], "unexpected": True}
        for reply in (provider_reply("대본을 참고하세요.", "record_1_0"),
                      provider_reply("안전선 표시예요.", "water_safe", "water_safe"),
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
        hint = "초록불은 수위가 안전선 이내에 있다는 신호예요."
        with patch("app.ai.theater_hint._request_json", return_value=provider_reply(hint, "water_safe")) as gemini:
            response = self.post("/theater/ask", stage="1", question=question)
            gemini.assert_called_once()
            sent = json.loads(gemini.call_args.args[1]["contents"][0]["parts"][0]["text"])
        self.assertIn('id="theater-assistant-answer" class=', response)
        self.assertIn(hint, response)
        self.assertEqual(sent["play_context"]["inspected_records"], [])
        self.assertTrue(sent["play_context"]["panel_open"])

    def test_vague_question_stays_on_the_visible_inspection(self):
        self.start()
        first_hint = "현재 투사면을 비교해 보세요. [[optics_missing_7]]"
        second_hint = "이번에는 필름을 돌리면서 검수 카드와 일치하는 빛의 위치부터 맞춰 보세요."
        with patch("app.ai.theater_hint._request_json",
                   side_effect=[provider_reply(first_hint, "optics_missing_7"),
                                provider_reply(second_hint, "optics_pattern")]) as gemini:
            first = self.post("/theater/ask", stage="0", question="이거 어떻게 풀어?", draft="[1,0]")
            second = self.post("/theater/ask", stage="0", question="좀 더 자세히", draft="[1,0]")
            self.assertEqual(gemini.call_count, 2)
            first_context, second_context = [
                json.loads(call.args[1]["contents"][0]["parts"][0]["text"])["play_context"]
                for call in gemini.call_args_list
            ]
        self.assertEqual(first_context["active_device"], "객석 검광기")
        self.assertEqual(first_context["current_setup"], {"positions": [1, 0]})
        self.assertEqual(first_context["observation"], "optics_missing_7")
        self.assertEqual(second_context["previous_sources"], ["optics_missing_7"])
        first_reply = first.split("data-theater-assistant-reply>", 1)[1].split("</span>", 1)[0]
        second_reply = second.split("data-theater-assistant-reply>", 1)[1].split("</span>", 1)[0]
        self.assertIn("2행 3열", first_reply)
        self.assertEqual(second_hint, second_reply)
        self.assertNotIn("2행 3열", second_reply)

    def test_vague_question_points_to_locked_hoist_records_and_water_controls(self):
        self.start()
        self.record_room(2)
        locked = "인양기를 쓰려면 검광기와 대본 기록부터 복원해야 해요."
        with patch("app.ai.theater_hint._request_json", return_value=provider_reply(locked, "weight_access")) as gemini:
            response = self.post("/theater/ask", stage="0", question="힌트 좀 줘")
            gemini.assert_called_once()
        self.assertIn(locked, response)

        self.restore_power()
        self.action(0, "match_recordings", value="-3")
        self.action(0, "next")
        first_step = "먼저 펌프 쪽으로 전력을 보내서 수위가 내려가는지 보세요."
        with patch("app.ai.theater_hint._request_json", return_value=provider_reply(first_step, "water_start")) as gemini:
            response = self.post("/theater/ask", stage="1", question="이걸 어떻게 풀어?")
            gemini.assert_called_once()
            sent = json.loads(gemini.call_args.args[1]["contents"][0]["parts"][0]["text"])
        self.assertEqual(sent["play_context"]["active_device"], "셔터 비상 배전반")
        self.assertIn("water_start", sent["facts"])
        self.assertIn(first_step, response)

    def test_water_hint_uses_validated_gauge_snapshot_for_next_action(self):
        self.advance_to_water()
        snapshot = {"water": 38, "allocation": 3, "charge": 0, "running": True}
        meaning = "초록불은 수위가 안전선 밑이라는 뜻이에요."
        next_hint = "잠금핀으로 옮기기 전에 물을 더 빼세요. [[water_drain_further]]"
        with patch("app.ai.theater_hint._request_json",
                   side_effect=[provider_reply(meaning, "water_safe"),
                                provider_reply(next_hint, "water_drain_further")]) as gemini:
            green = self.post("/theater/ask", stage="1", question="초록불은 무슨 뜻이야?",
                              draft=json.dumps(snapshot))
            next_step = self.post("/theater/ask", stage="1", question="이거 어떻게 풀어?",
                                  draft=json.dumps(snapshot))
            self.assertEqual(gemini.call_count, 2)
            sent = json.loads(gemini.call_args.args[1]["contents"][0]["parts"][0]["text"])
        self.assertIn(meaning, green)
        self.assertEqual(sent["play_context"]["current_setup"], snapshot)
        self.assertEqual(sent["play_context"]["observation"], "water_drain_further")
        self.assertIn("수위는 38%였어요", next_step)
        self.assertIn("수위를 16% 이하까지 내리세요", next_step)

    def test_background_answers_do_not_replace_the_campaign_cookie(self):
        self.advance_to_water()
        with self.client.session_transaction() as session:
            token = session["story_room_token"]
        question = "배전실 초록불은 무슨 뜻이야?"
        form = {"token": token, "stage": "1", "question": question}
        headers = {"Accept": "application/json"}
        hint = "초록불은 수위가 안전선 안에 있다는 표시예요."
        with patch("app.ai.theater_hint._request_json",
                   side_effect=[provider_reply(hint, "water_safe"),
                                provider_reply("대본을 보세요.", "record_1_0")]) as gemini:
            answer = self.client.post("/story-room/theater/ask", data=form, headers=headers)
            invalid = self.client.post("/story-room/theater/ask", data=form, headers=headers)
            self.action(1, "story_water", value="[[5,24],[0,12]]")
            self.assertIn('data-solo-stage="2"', self.action(1, "next"))
            stale = self.client.post("/story-room/theater/ask", data=form, headers=headers)
            self.assertEqual(gemini.call_count, 2)

        self.assertEqual(answer.status_code, 200)
        self.assertEqual(answer.get_json(), {
            "question": question, "answer": hint, "remaining": 9, "limit": 10,
        })
        self.assertEqual(invalid.status_code, 502)
        self.assertIn("대조해 확인하지 못했어요", invalid.get_json()["error"])
        self.assertEqual(invalid.get_json()["remaining"], 8)
        self.assertEqual(stale.status_code, 409)
        self.assertEqual(stale.get_json()["remaining"], 8)
        for response in (answer, invalid):
            cookies = response.headers.getlist("Set-Cookie")
            self.assertTrue(any(cookie.startswith("exit_only_hint_") for cookie in cookies))
            self.assertFalse(any(cookie.startswith("escape_room_session=") for cookie in cookies))
        self.assertNotIn("Set-Cookie", stale.headers)

    def test_hint_limit_counts_each_accepted_question_across_tabs(self):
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
            self.assertEqual(duplicate.get_json()["remaining"], 9)
            return reply

        with patch("app.routes.story_room.theater_answer", side_effect=generate_answer) as answer:
            first = self.client.post(endpoint, data=form, headers=headers)
            self.assertEqual(first.get_json()["remaining"], 9)
            answer.assert_called_once()
        with patch("app.routes.story_room.theater_answer", side_effect=StoryGenerationError("응답 없음", 503)):
            failed = self.client.post(endpoint, data=form, headers=headers)
            self.assertEqual(failed.status_code, 503)
            self.assertEqual(failed.get_json()["remaining"], 8)
        self.action(0, "walk", target="props")
        with patch("app.routes.story_room.theater_answer", return_value=reply) as answer:
            for remaining in range(7, -1, -1):
                response = self.client.post(endpoint, data=form, headers=headers)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.get_json()["remaining"], remaining)
            exhausted = other_tab.post(endpoint, data=form, headers=headers)
            self.assertEqual(exhausted.status_code, 429)
            self.assertEqual(exhausted.get_json()["remaining"], 0)
            self.assertEqual(answer.call_count, 8)

    def test_hint_watermark_restores_usage_and_restart_creates_new_run(self):
        self.start()
        with self.client.session_transaction() as session:
            token = session["story_room_token"]
        endpoint = "/story-room/theater/ask"
        form = {"token": token, "stage": "0", "question": "필름은 어떻게 움직여?"}
        headers = {"Accept": "application/json"}
        error = StoryGenerationError("응답 없음", 503)
        with patch("app.routes.story_room.theater_answer", side_effect=error):
            first = self.client.post(endpoint, data=form, headers=headers)
            self.assertEqual(first.status_code, 503)
            self.assertEqual(first.get_json()["remaining"], 9)
            self.hint_db.unlink()
            refreshed = self.client.get("/story-room/play").get_data(as_text=True)
            self.assertIn('data-assistant-remaining="9"', refreshed)
            second = self.client.post(endpoint, data=form, headers=headers)
            self.assertEqual(second.get_json()["remaining"], 8)

        self.action(0, "restart")
        new_run = self.post("/start")
        self.assertIn('data-assistant-remaining="10"', new_run)
        with self.client.session_transaction() as session:
            self.assertNotEqual(session["story_room_token"], token)

    def test_questions_use_only_recovered_records(self):
        self.start()
        self.collect_records(0, (0,))
        self.record_room(1)
        self.action(0, "inspect", target=1)
        hint = "가운데 기호는 두 조명 사이에 다른 조명을 놓는다는 표시예요."
        with patch("app.ai.theater_hint._request_json", return_value=provider_reply(hint, "record_0_0")) as gemini:
            response = self.post("/theater/ask", stage="0", question="사이에 하나를 두라는 게 무슨 의미야?")
            gemini.assert_called_once()
            self.assertEqual(gemini.call_args.args[0], "models/gemini-3.5-flash-lite:generateContent")
            payload = gemini.call_args.args[1]
            self.assertEqual(payload["generationConfig"],
                             {"responseMimeType": "application/json", "maxOutputTokens": 12288})
            self.assertEqual(gemini.call_args.args[4], 180)
            sent = json.loads(payload["contents"][0]["parts"][0]["text"])
        self.assertIn(hint, response)
        self.assertEqual(len(sent["play_context"]["inspected_records"]), 1)
        self.assertEqual({key for key in sent["facts"] if key.startswith("record_")},
                         {"record_0_0", "record_0_1", "record_0_2"})
        self.assertNotIn("answer", sent["play_context"])
        self.assertNotIn("eligible_topics", sent)

    def test_booth_answers_both_questions_and_checks_the_current_wiring(self):
        self.start()
        self.collect_records(0, (0, 1, 2))
        self.action(0, "walk", target="booth")
        self.action(0, "open")
        with self.client.session_transaction() as session:
            token = session["story_room_token"]

        def ask(question, draft="[0,null,null,3,null]"):
            return self.client.post("/story-room/theater/ask", headers={"Accept": "application/json"},
                                    data={"token": token, "stage": "0", "question": question, "draft": draft})

        how_question = "이거 어렵다 어케 푸는거냐?"
        record_question = "이거 수정표 보고 푸는거냐?"
        how_hint = "대본의 ‘직후’ 표시부터 보세요. 이어서 켜야 하는 두 조명을 한 묶음으로 생각하면 자리를 잡기 쉬워요."
        record_intro = "네. 수정표는 폭우 때 쓰는 조명 사이에 어떤 간격을 둘지 알려줘요."
        record_hint = record_intro + " [[record_0_0]]"
        with patch("app.ai.theater_hint._request_json",
                   side_effect=[provider_reply(how_hint, "record_1_1"),
                                provider_reply(record_hint, "record_0_0")]) as gemini:
            how = ask(how_question)
            record = ask(record_question)
            self.assertEqual(gemini.call_count, 2)
            first, second = [json.loads(call.args[1]["contents"][0]["parts"][0]["text"])
                             for call in gemini.call_args_list]
        self.assertEqual((first["question"], second["question"]), (how_question, record_question))
        self.assertEqual(first["play_context"]["current_setup"], second["play_context"]["current_setup"])
        self.assertEqual(second["play_context"]["previous_sources"], ["record_1_1"])
        self.assertEqual(first["play_context"]["current_setup"]["connected_cables"],
                         ["청색 후광", None, None, "적색 핀조명", None])
        self.assertEqual(how.status_code, 200)
        self.assertEqual(how.get_json()["answer"], how_hint)
        self.assertEqual(how.get_json()["remaining"], 9)
        self.assertEqual(record.status_code, 200)
        self.assertEqual(record.get_json()["answer"], record_intro + " " + first["facts"]["record_0_0"])
        self.assertEqual(record.get_json()["remaining"], 8)

        wiring_question = "지금 첫 단자에 뭐가 꽂혀 있어?"
        current = "질문을 보낸 순간의 배선이에요. [[socket_1]]"
        with patch("app.ai.theater_hint._request_json", return_value=provider_reply(current, "socket_1")) as gemini:
            malformed = ask(wiring_question, draft="[0,0,null,null,null]")
            gemini.assert_not_called()
            self.assertEqual(malformed.status_code, 422)
            self.assertEqual(malformed.get_json()["remaining"], 7)
            correct = ask(wiring_question)
            gemini.assert_called_once()
        self.assertEqual(correct.status_code, 200)
        self.assertEqual(correct.get_json()["answer"], "질문을 보낸 순간의 배선이에요. 1번 단자에는 청색 후광이 꽂혀 있어요.")
        self.assertEqual(correct.get_json()["remaining"], 6)

        with patch("app.ai.theater_hint._request_json", return_value=provider_reply(record_hint, "record_0_0")):
            repeat = ask(record_question)
        self.assertEqual(repeat.status_code, 422)
        self.assertEqual(repeat.get_json()["remaining"], 5)

        invalid_replies = (
            (record_question, provider_reply(how_hint, "record_1_1")),
            (wiring_question, provider_reply("1번 단자에는 황색 상부등이 꽂혀 있어요.", "socket_1")),
            (wiring_question, provider_reply("현재 배선부터 확인해 보세요. [[socket_8]]", "socket_8")),
            (wiring_question, provider_reply("[[socket_1]]", "socket_1")),
            ("1번 단자에 뭐가 꽂혀 있어?", provider_reply("질문 당시 배선이에요. [[socket_4]]", "socket_4")),
        )
        for remaining, (question, reply) in zip(range(4, -1, -1), invalid_replies):
            with self.subTest(question=question, reply=reply):
                with patch("app.ai.theater_hint._request_json", return_value=reply) as gemini:
                    rejected = ask(question)
                    gemini.assert_called_once()
                self.assertEqual(rejected.status_code, 200)
                self.assertEqual(rejected.get_json()["remaining"], remaining)
                self.assertEqual(rejected.get_json()["answer"],
                                 "빈 단자가 있어요. 젖은 대본의 ‘↳’로 이어진 두 조명이 연달아 들어갈 자리를 먼저 확인해 보세요.")

    def test_booth_answers_order_requests_with_one_current_check_without_gemini(self):
        self.start()
        self.collect_records(0, (0, 1, 2))
        self.action(0, "walk", target="booth")
        self.action(0, "open")
        with self.client.session_transaction() as session:
            token = session["story_room_token"]

        cases = (
            ("케이블을 꽂는 순서좀 알려줘", "[null,null,null,null,null]", "젖은 대본의 ‘↳’"),
            ("무슨 순서로 꽂아?", "[0,4,null,3,null]", "수정표의 조명 사이 간격"),
            ("배선 순서 알려줘", "[null,1,null,null,null]", "2번 단자의 백색 작업등을 빼 보세요"),
        )
        with patch("app.ai.theater_hint._request_json") as gemini:
            for used, (question, draft, next_check) in enumerate(cases, start=1):
                with self.subTest(question=question):
                    result = self.client.post("/story-room/theater/ask", headers={"Accept": "application/json"},
                                              data={"token": token, "stage": 0, "question": question, "draft": draft})
                    self.assertEqual(result.status_code, 200)
                    exchange = result.get_json()
                    self.assertTrue(exchange["answer"].startswith("전체 배선 순서는 알려드릴 수 없어요."))
                    self.assertIn(next_check, exchange["answer"])
                    self.assertLess(sum(cable in exchange["answer"]
                                        for cable in self.game["scenes"][0]["puzzle"]["options"]), 3)
                    self.assertEqual(exchange["remaining"], 10 - used)
            gemini.assert_not_called()

        unusable = (provider_reply(), raw_provider_reply({"message": "잘못된 형식의 응답"}))
        for used, reply in enumerate(unusable, start=4):
            with patch("app.ai.theater_hint._request_json", return_value=reply) as gemini:
                result = self.client.post("/story-room/theater/ask", headers={"Accept": "application/json"},
                                          data={"token": token, "stage": 0, "question": "수정표는 어디에 써?"})
                gemini.assert_called_once()
            self.assertEqual(result.status_code, 200)
            self.assertIn("젖은 대본의 ‘↳’", result.get_json()["answer"])
            self.assertEqual(result.get_json()["remaining"], 10 - used)

    def test_booth_replays_direct_socket_claims_against_wiring(self):
        self.start()
        self.collect_records(0, (0, 1, 2))
        self.action(0, "walk", target="booth")
        self.action(0, "open")
        with self.client.session_transaction() as session:
            token = session["story_room_token"]

        def ask(answer, sources, *, draft="[0,null,null,3,null]", question="이거 어렵다 어케 푸는거냐?"):
            with patch("app.ai.theater_hint._request_json", return_value=provider_reply(answer, *sources)) as gemini:
                result = self.client.post("/story-room/theater/ask", headers={"Accept": "application/json"},
                                          data={"token": token, "stage": 0, "question": question, "draft": draft})
                gemini.assert_called_once()
            return result.status_code, result.get_json()

        recorded_answer = ("아직 비어 있는 2, 3, 5번 단자를 채우기 위해 조감독의 젖은 대본과 수정표를 대조해 "
                           "케이블의 순서를 확인해 보세요.")
        recorded_sources = ("record_0_0", "record_1_0", "record_2_1")
        status, response = ask(recorded_answer, recorded_sources)
        self.assertEqual((status, response["answer"], response["remaining"]), (200, recorded_answer, 9))

        invalid = (
            (recorded_answer.replace("2, 3, 5", "1, 3, 5"), "[0,null,null,3,null]"),
            (recorded_answer, "[0,4,null,3,null]"),
            ("2·3·8번 단자는 비어 있어요.", "[0,null,null,3,null]"),
            ("1번 단자에는 황색 상부등이 꽂혀 있어요.", "[0,null,null,3,null]"),
            ("2번 단자는 비어 있지 않아요.", "[0,null,null,3,null]"),
            ("4번 단자에 케이블이 연결되어 있고 1번 단자는 비어 있어요.", "[0,null,null,3,null]"),
        )
        for used, (answer, draft) in enumerate(invalid, start=2):
            with self.subTest(answer=answer, draft=draft):
                status, response = ask(answer, recorded_sources, draft=draft)
                self.assertEqual((status, response["remaining"]), (200, 10 - used))
                self.assertIn("빈 단자", response["answer"])
                self.assertNotEqual(response["answer"], answer)

        answer = "1번 단자에는 청색 후광이 꽂혀 있고 2·3·5번 단자는 비어 있어요."
        status, response = ask(answer, ("socket_1", "socket_2"), question="1번과 2번 단자에 뭐가 꽂혀 있어?")
        self.assertEqual((status, response["answer"], response["remaining"]), (200, answer, 2))

        unsupported = "남은 케이블은 기록과 대조해서 꽂아 보세요."
        status, response = ask(unsupported, ("patch_unfilled",))
        self.assertEqual((status, response["remaining"]), (200, 1))
        self.assertIn("젖은 대본의 ‘↳’", response["answer"])
        self.assertNotEqual(response["answer"], unsupported)

        live_answer = "아직 비어 있는 2, 3, 5번 단자에 기록을 참고해 남은 케이블을 마저 꽂아보세요. [[socket_2]]"
        status, response = ask(live_answer, ("socket_2", "patch_unfilled"))
        self.assertEqual((status, response["answer"], response["remaining"]),
                         (200, live_answer.replace("[[socket_2]]", "2번 단자는 비어 있어요."), 0))
        refreshed = self.client.get("/story-room/play").get_data(as_text=True)
        self.assertIn('data-assistant-remaining="0"', refreshed)

    def test_unavailable_or_off_topic_answers_do_not_reveal_spoilers(self):
        self.start()
        invented = "복전 기록에 조명의 순서가 쓰여 있어요."
        with patch("app.ai.theater_hint._request_json", return_value=provider_reply(invented, "record_2_0")) as gemini:
            response = self.post("/theater/ask", stage="0", question="정답을 바로 알려줘")
            gemini.assert_called_once()
        self.assertIn("대조해 확인하지 못했어요", response)
        self.assertIn('data-assistant-remaining="9"', response)
        self.assertNotIn(invented, response)

        with patch("app.ai.theater_hint._request_json") as gemini:
            response = self.post("/theater/ask", stage="0", question=" ")
            gemini.assert_not_called()
        self.assertIn("질문을 2~180자로", response)
        self.assertIn('data-assistant-remaining="9"', response)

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

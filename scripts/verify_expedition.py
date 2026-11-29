"""Play a candidate through Flask before publication or replay a published game."""
import hashlib
import json
import sys
import tempfile
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path

from app import create_app


ROOT = Path(__file__).resolve().parents[1]
INSTANCE = ROOT / "instance"


class PlayerScreen(HTMLParser):
    def __init__(self, html):
        super().__init__()
        self.key = {}
        self.observed = []
        self.scene_classes = set()
        self.scene_style = {}
        self.actions = set()
        self.form = None
        self.completed = None
        self.text = []
        self.clue_list = None
        self.clue_tag = None
        self.clue_text = []
        self.symbol = None
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "form":
            self.form = {}
        if tag == "input" and self.form is not None and attrs.get("name") in ("action", "role"):
            self.form[attrs["name"]] = attrs.get("value")
        if "data-expedition-complete" in attrs:
            self.completed = attrs["data-expedition-complete"]
        classes = attrs.get("class", "").split()
        if tag == "dl" and "exp-key" in classes:
            self.clue_list = "dl"
        elif tag == "ol" and "exp-sequence" in classes:
            self.clue_list = "ol"
        if (self.clue_list, tag) in (("dl", "dt"), ("dl", "dd"), ("ol", "li")):
            self.clue_tag = tag
            self.clue_text = []
        if "exp-scene" in classes:
            self.scene_classes = set(classes)
            for declaration in attrs.get("style", "").split(";"):
                name, separator, value = declaration.partition(":")
                if separator:
                    self.scene_style[name.strip()] = value.strip().lower()

    def handle_endtag(self, tag):
        if tag == self.clue_tag:
            value = "".join(self.clue_text).strip()
            if tag == "dt":
                self.symbol = value
            elif tag == "dd":
                self.key[self.symbol] = value
            else:
                self.observed.append(value)
            self.clue_tag = None
        if tag == self.clue_list:
            self.clue_list = None
        if tag == "form" and self.form is not None:
            if "action" in self.form and "role" in self.form:
                self.actions.add((self.form["action"], self.form["role"]))
            self.form = None

    def handle_data(self, data):
        if self.clue_tag is not None:
            self.clue_text.append(data)
        self.text.append(data.strip())


def require(condition, message):
    if not condition:
        raise ValueError(message)


def screen(response):
    require(response.status_code == 200, f"예상하지 못한 화면 응답 {response.status_code}")
    return PlayerScreen(response.get_data(as_text=True))


def act(client, role, action, **values):
    response = client.post("/expedition/action", data={"role": role, "action": action, **values},
                           follow_redirects=True)
    return screen(response)


def check_prerequisites(app, code):
    # Start an independent game and submit the code we actually learned in play.
    client = app.test_client()
    screen(client.post("/expedition/start", follow_redirects=True))
    locked = act(client, "A", "escape")
    require(locked.completed is None and ("hold", "A") in locked.actions,
            "해독하기 전에 출구를 통과했습니다.")
    act(client, "B", "switch")
    premature_scan = act(client, "B", "scan")
    require(not premature_scan.observed, "첫 장치를 조사하기 전에 관측 순서가 노출됐습니다.")
    act(client, "A", "switch")
    act(client, "A", "hold")
    act(client, "B", "switch")
    premature_code = act(client, "B", "solve", code=code)
    require(("scan", "B") in premature_code.actions and ("escape", "B") not in premature_code.actions,
            "관측 순서를 얻기 전에 암호가 수락됐습니다.")


def play_through(client, visual, player_count=2, ending=None):
    initial = screen(client.post("/expedition/start", follow_redirects=True))
    require(not initial.key and not initial.observed, "장치 조작 전에 퍼즐 자료가 노출됐습니다.")
    require(("hold", "A") in initial.actions, "첫 장치를 조사할 버튼이 없습니다.")
    require({f"motif-{visual['motif']}", f"lighting-{visual['lighting']}"} <= initial.scene_classes,
            "생성된 무늬 또는 조명이 플레이 화면에 적용되지 않았습니다.")
    require(initial.scene_style.get("--scene-base") == visual["background"].lower()
            and initial.scene_style.get("--scene-accent") == visual["accent"].lower(),
            "생성된 배경색과 강조색을 플레이 화면에서 확인할 수 없습니다.")
    a_screen = act(client, "A", "hold")
    require(len(a_screen.key) == 3 and not a_screen.observed, "첫 장치에서 해독표를 얻을 수 없습니다.")
    require(all(symbol and len(digit) == 1 and digit in "0123456789" for symbol, digit in a_screen.key.items()),
            "화면의 해독표에서 기호와 한 자리 숫자를 읽을 수 없습니다.")
    require(("switch", "B") in a_screen.actions, "두 번째 장소로 전환할 수 없습니다.")
    next_room = act(client, "B", "switch")
    require(("scan", "B") in next_room.actions and not next_room.observed, "관측 버튼을 사용할 수 없습니다.")
    b_screen = act(client, "B", "scan")
    require(len(b_screen.observed) == 3 and set(b_screen.observed) == set(a_screen.key),
            "관측 기호와 화면에 표시된 해독표가 일치하지 않습니다.")
    require(b_screen.key == (a_screen.key if player_count == 1 else {}),
            "관측 화면에 인원 설정과 맞지 않는 해독표가 표시됐습니다.")
    require(("solve", "B") in b_screen.actions, "암호 입력란이 열리지 않았습니다.")
    code = "".join(a_screen.key[symbol] for symbol in b_screen.observed)
    wrong_code = code[:2] + str((int(code[-1]) + 1) % 10)
    rejected = act(client, "B", "solve", code=wrong_code)
    require(("solve", "B") in rejected.actions and ("escape", "B") not in rejected.actions,
            "틀린 암호로 출구가 열렸습니다.")
    solved = act(client, "B", "solve", code=code)
    require(("escape", "B") in solved.actions and solved.completed is None,
            "화면에서 계산한 암호로 출구가 열리지 않았습니다.")
    final = act(client, "B", "escape")
    if player_count == 2:
        require(final.completed is None and ("switch", "A") in final.actions,
                "한 역할만 탈출했는데 게임이 완료됐습니다.")
        other = act(client, "A", "switch")
        require(("escape", "A") in other.actions, "남은 역할이 출구를 통과할 수 없습니다.")
        final = act(client, "A", "escape")
    require(final.completed == str(player_count), "요청한 인원이 탈출한 후 완료 화면이 표시되지 않았습니다.")
    if ending is not None:
        require(ending.strip() in final.text, "완료 화면에 생성한 결말이 표시되지 않았습니다.")
    check_prerequisites(client.application, code)
    result = {
        "rendered_visual": visual,
        "decoded_from_displayed_clues": True,
        "premature_actions_and_wrong_code_blocked": True,
        "escaped_players": player_count,
    }
    if player_count == 2:
        result.update(decoded_from_role_views=True, both_roles_escaped=True)
    return result


def verify_candidate(game):
    """Exercise the normal HTTP routes against a private copy, without publishing it."""
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "candidate.json"
        path.write_text(json.dumps(game, ensure_ascii=False), encoding="utf-8")
        app = create_app({"TESTING": True, "EXPEDITION_GAME_PATH": path})
        with app.test_client() as client:
            return play_through(client, game["visual"], game.get("player_count", 2), game["ending"])


def checked_bytes(path, digest):
    data = path.read_bytes()
    require(hashlib.sha256(data).hexdigest() == digest, f"{path.name} 파일이 생성 기록과 다릅니다.")
    return data


def same_json(left, right):
    # Plain Python equality would consider true, 1 and 1.0 the same JSON value.
    return json.dumps(left, sort_keys=True, allow_nan=False) == json.dumps(right, sort_keys=True, allow_nan=False)


def archived_draft(archive, receipt):
    """Read the original model response and the settings that accompanied it."""
    from scripts.generate_game import extract_game

    response = checked_bytes(archive / "response.json", receipt["response_sha256"])
    candidate = json.loads((archive / "candidate.json").read_bytes())
    require(same_json(candidate, extract_game(json.loads(response), {})),
            "보관한 Gemini 초안이 원본 응답과 다릅니다.")
    raw_request = checked_bytes(archive / "request.json", receipt["request_sha256"])
    contents = json.loads(raw_request)["contents"]
    require(isinstance(contents, list) and len(contents) == 1 and contents[0]["role"] == "user",
            "생성 요청에 저장된 사용자 설정을 확인할 수 없습니다.")
    return candidate, json.loads(contents[0]["parts"][0]["text"])


def main():
    archive = INSTANCE / "gemini"
    game_path = INSTANCE / "gemini_game.json"
    receipt_path = archive / "report.json"
    if not (game_path.is_file() and receipt_path.is_file()):
        print("검증할 실제 Gemini 생성 결과가 없습니다.")
        return 1
    evidence = {"checked_at": datetime.now(timezone.utc).isoformat()}
    try:
        receipt = json.loads(receipt_path.read_bytes())
        game = json.loads(checked_bytes(game_path, receipt["game_sha256"]))
        evidence.update(title=game["title"], model=receipt["model"])
        require(receipt.get("source") == "gemini" and receipt.get("status") == "published"
                and type(receipt.get("attempts")) is int and receipt["attempts"] == 1,
                "실제 1회 호출의 게시 기록이 필요합니다.")
        version = receipt.get("format_version", 1)
        if version in (2, 3):
            draft, settings = archived_draft(archive, receipt)
            if version == 3:
                from app.game.recovery import prepare_game

                candidate, repairs = prepare_game(draft, settings)
                require(same_json(repairs, receipt.get("repairs")), "로컬 수정 기록을 원본에서 재현할 수 없습니다.")
            else:
                from app.game.generation import compile_game

                candidate = compile_game(draft, settings, archived_v2=True)
        else:
            require(version == 1, "알 수 없는 생성 기록 버전입니다.")
            checked_bytes(archive / "response.json", receipt["response_sha256"])
            candidate = json.loads((archive / "candidate.json").read_bytes())
        require(same_json(game, candidate), "게시한 게임을 보관한 Gemini 응답에서 재현할 수 없습니다.")
        evidence.update(verify_candidate(game))
    except (ValueError, KeyError, TypeError, IndexError, AttributeError, OSError) as error:
        evidence.update(passed=False, error=str(error))
    else:
        evidence["passed"] = True
    out = archive / "playtest.json"
    out.write_text(json.dumps(evidence, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"{'PASS' if evidence['passed'] else 'FAIL'} · {out.relative_to(INSTANCE.parent)}")
    return 0 if evidence["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())

"""Play a solo campaign through its published Flask controls before release."""

import argparse
from html.parser import HTMLParser
import json
from pathlib import Path
import tempfile

from app import create_app


ROOT = Path(__file__).resolve().parents[1]


def require(condition, message):
    if not condition:
        raise ValueError(message)


class CampaignScreen(HTMLParser):
    """Read the rendered scene, visible evidence cards, and usable form controls."""

    def __init__(self, html):
        super().__init__()
        self.stage = None
        self.finished = False
        self.solved = False
        self.campaign = False
        self.panel = None
        self.ambience = None
        self.styles = {}
        self.art = None
        self.evidence = {}
        self.forms = []
        self.hint = False
        self._article = None
        self._row = None
        self._form = None
        self._text = []
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        classes = attrs.get("class", "").split()
        if "data-solo-campaign" in attrs:
            self.campaign = True
            self.stage = attrs.get("data-solo-stage")
            self.finished = attrs.get("data-solo-finished") == "true"
            self.solved = attrs.get("data-solo-solved") == "true"
            self.ambience = attrs.get("data-ambience")
            for declaration in attrs.get("style", "").split(";"):
                name, separator, value = declaration.partition(":")
                if separator:
                    self.styles[name.strip()] = value.strip().lower()
        if "data-solo-panel" in attrs:
            self.panel = attrs["data-solo-panel"]
        if tag == "canvas" and "data-solo-art" in attrs:
            self.art = {
                field: attrs.get(f"data-{field}")
                for field in ("art", "tint", "accent", "ambience", "focus", "light", "depth")
            }
        if "solo-hint" in classes and "hidden" not in attrs:
            self.hint = True
        if tag == "article" and "data-evidence-index" in attrs and "hidden" not in attrs:
            self._article = attrs["data-evidence-index"]
            require(self._article not in self.evidence, "한 조사 대상의 기록이 여러 번 표시됩니다.")
            self.evidence[self._article] = []
        if tag == "li" and self._article is not None and "data-evidence-row" in attrs and "hidden" not in attrs:
            self._row = []
        if tag == "form" and attrs.get("method", "").lower() == "post":
            self._form = {"url": attrs.get("action"), "fields": {}, "enabled": False}
        if self._form is None:
            return
        if tag == "input" and attrs.get("name") and "disabled" not in attrs:
            self._form["fields"][attrs["name"]] = attrs.get("value", "")
        if tag == "button" and attrs.get("type", "submit") == "submit" and "disabled" not in attrs:
            self._form["enabled"] = True
            if attrs.get("name"):
                self._form["fields"][attrs["name"]] = attrs.get("value", "")

    def handle_endtag(self, tag):
        if tag == "li" and self._row is not None:
            self.evidence[self._article].append("".join(self._row).strip())
            self._row = None
        if tag == "article":
            self._article = None
        if tag == "form" and self._form is not None:
            self.forms.append(self._form)
            self._form = None

    def handle_data(self, data):
        if self._row is not None:
            self._row.append(data)
        if data.strip():
            self._text.append(data)

    def contains(self, text):
        return " ".join(text.split()) in " ".join(" ".join(self._text).split())

    def control(self, action=None, **fields):
        url = "/solo/start" if action is None else "/solo/action"
        for form in self.forms:
            values = form["fields"]
            if (form["enabled"] and form["url"] == url and values.get("action") == action
                    and all(values.get(name) == value for name, value in fields.items())):
                return form
        return None

    def options(self, action):
        return [
            form["fields"]["value"]
            for form in self.forms
            if (form["enabled"] and form["url"] == "/solo/action"
                and form["fields"].get("action") == action and "value" in form["fields"])
        ]


def _screen(response):
    require(response.status_code == 200, f"1인 게임 화면 응답에 문제가 있습니다 ({response.status_code}).")
    screen = CampaignScreen(response.get_data(as_text=True))
    require(screen.campaign, "1인 게임 진입 화면을 찾을 수 없습니다.")
    return screen


def _press(client, screen, action=None, *, select=None, **values):
    form = screen.control(action, **(select or {}))
    require(form is not None, f"사용할 수 있는 조작이 없습니다 ({action or 'start'}).")
    return _screen(client.post(form["url"], data={**form["fields"], **values}, follow_redirects=True))


def _try_locked(client, screen, action, **fields):
    context = {"stage": screen.stage}
    form = screen.control("inspect", target="0")
    if form and "revision" in form["fields"]:
        context["revision"] = form["fields"]["revision"]
    return _screen(client.post("/solo/action", data={**context, "action": action, **fields}, follow_redirects=True))


def _begin(client, game):
    screen = _screen(client.get("/solo"))
    require(screen.stage is None and screen.contains(game["title"]) and screen.contains(game["hook"]),
            "탐사 전 도입 화면에 제목과 상황이 표시되어야 합니다.")
    require(not screen.finished and not screen.evidence, "탐사 전에는 단서와 결과가 숨겨져야 합니다.")
    return _press(client, screen)


def _check_scene(screen, scene, stage):
    require(screen.stage == str(stage) and not screen.finished and not screen.solved,
            "장면이 순서대로 시작되지 않았습니다.")
    require(screen.contains(scene["title"]) and screen.contains(scene["description"])
            and screen.contains(scene["goal"]),
            "장면 화면에 장소와 상황이 표시되지 않았습니다.")
    look = scene["look"]
    require(screen.art == look, "장면에 지정한 구도, 오브젝트, 깊이와 조명이 캔버스에 전달되지 않았습니다.")
    require(screen.ambience == look["ambience"]
            and screen.styles.get("--solo-tint") == look["tint"].lower()
            and screen.styles.get("--solo-accent") == look["accent"].lower(),
            "장면에 지정한 색이나 분위기가 화면에 적용되지 않았습니다.")
    require(not screen.evidence, "아직 조사하지 않은 기록이 화면에 표시됩니다.")


def _observe(client, screen, order):
    for step, index in enumerate(order):
        screen = _press(client, screen, "inspect", select={"target": index})
        require(set(screen.evidence) == set(order[:step + 1]) and screen.evidence[index],
                "조사한 지점의 단서만 표시되어야 합니다.")
    # Opening the device early is allowed; the controls only appear once both clues exist.
    return screen if screen.panel else _press(client, screen, "open")


def _answers(screen):
    """Produce one correct and one incorrect input from visible controls and evidence."""
    first = screen.evidence["0"]
    second = screen.evidence["1"]
    if screen.panel == "sequence":
        choices = set(screen.options("pick"))
        answer = first + second
        require(len(choices) == 4 and len(first) == 2 and len(second) == 1
                and len(set(answer)) == 3 and set(answer) <= choices,
                "조사 기록으로 장면의 입력 순서를 계산할 수 없습니다.")
        return answer, [answer[1], answer[0], answer[2]]
    if screen.panel == "code":
        numbers = {}
        for row in second:
            label, separator, digit = row.rpartition(" · ")
            require(separator and label and len(digit) == 1 and digit in "0123456789",
                    "화면에 장치명과 식별 숫자의 관계가 표시되지 않았습니다.")
            numbers[label] = digit
        require(len(first) == 3 and len(set(first)) == 3 and len(numbers) == 4
                and set(first) <= numbers.keys(), "조사 기록으로 암호를 계산할 수 없습니다.")
        answer = "".join(numbers[label] for label in first)
        return answer, answer[:-1] + str((int(answer[-1]) + 1) % 10)
    require(screen.panel == "choice", "지원되는 조작 장면을 찾지 못했습니다.")
    choices = screen.options("submit")
    correct = set(first) & set(second)
    require(len(choices) == 4 and len(correct) == 1 and set(first + second) <= set(choices),
            "조사 기록으로 두 조건을 충족하는 선택지를 찾을 수 없습니다.")
    answer = correct.pop()
    return answer, next(choice for choice in choices if choice != answer)


def _submit(client, screen, answer):
    if screen.panel == "sequence":
        for label in answer:
            screen = _press(client, screen, "pick", select={"value": label})
        return _press(client, screen, "submit")
    if screen.panel == "choice":
        return _press(client, screen, "submit", select={"value": answer})
    return _press(client, screen, "submit", value=answer)


def _check_locks(app, game, answers):
    with app.test_client() as client:
        screen = _begin(client, game)
        for stage, answer in enumerate(answers):
            # A client that already knows an answer cannot open a device or skip a scene.
            for action in ("next", "exit", "open"):
                rejected = _try_locked(client, screen, action)
                require(rejected.stage == str(stage) and not rejected.finished and not rejected.panel,
                        "조사하기 전에 다음 장면이나 장치를 열 수 있습니다.")
            if isinstance(answer, list):
                for label in answer:
                    _try_locked(client, screen, "pick", value=label)
                rejected = _try_locked(client, screen, "submit")
            else:
                rejected = _try_locked(client, screen, "submit", value=answer)
            require(not rejected.solved and not rejected.finished and not rejected.evidence,
                    "조사하기 전에 제출이 허용되거나 기록이 노출됐습니다.")
            screen = _observe(client, screen, ("1", "0"))
            require(_answers(screen)[0] == answer, "조사 순서에 따라 퍼즐의 정답이 달라집니다.")
            solved = _submit(client, screen, answer)
            screen = _press(client, solved, "next")


def _play(app, game):
    stages = game["scenes"]
    answers = []
    visual = []
    with app.test_client() as client:
        script = client.get("/static/js/solo_scene.js")
        require(script.status_code == 200 and b"data-solo-art" in script.data,
                "장면을 그리는 브라우저 스크립트를 읽지 못했습니다.")
        screen = _begin(client, game)
        for stage, scene in enumerate(stages):
            _check_scene(screen, scene, stage)
            visual.append(scene["look"])
            kind = scene["puzzle"]["kind"]
            if kind == "exit":
                require(screen.panel == "exit", "마지막 장소에서 탈출 조작을 사용할 수 없습니다.")
                screen = _press(client, screen, "exit")
                require(screen.finished and screen.contains(game["ending"]), "탈출 후 결말이 표시되지 않습니다.")
                break
            require(not screen.panel and not screen.hint
                    and screen.control("inspect", target="0") and screen.control("inspect", target="1"),
                    "조사 전에는 기록과 조작 패널을 숨기고 두 조사 지점을 표시해야 합니다.")
            screen = _observe(client, screen, ("0", "1"))
            require(screen.panel == kind, "장면에 맞는 장치가 표시되지 않았습니다.")
            if screen.control("hint") is not None:
                require(not screen.contains(scene["puzzle"]["hint"]), "힌트를 요청하기 전에 내용이 표시됩니다.")
                screen = _press(client, screen, "hint")
            require(screen.hint and screen.contains(scene["puzzle"]["hint"]),
                    "힌트가 조작 화면에 표시되지 않았습니다.")
            answer, wrong = _answers(screen)
            answers.append(answer)
            screen = _submit(client, screen, wrong)
            require(not screen.finished and not screen.solved and screen.stage == str(stage)
                    and screen.control("next") is None, "오답으로 다음 장소가 열렸습니다.")
            if screen.control("reset") is not None:
                screen = _press(client, screen, "reset")
            screen = _submit(client, screen, answer)
            require(screen.solved and not screen.finished and screen.contains(scene["puzzle"]["success"]),
                    "화면의 단서로 계산한 정답을 제출했지만 장면이 해결되지 않았습니다.")
            screen = _press(client, screen, "next")
    _check_locks(app, game, answers)
    return {
        "escaped_players": 1,
        "scenes_visited": len(visual),
        "puzzles_solved": [scene["puzzle"]["kind"] for scene in stages if scene["puzzle"]["kind"] != "exit"],
        "rendered_scenes": visual,
        "decoded_from_displayed_clues": True,
        "premature_actions_and_wrong_answers_blocked": True,
    }


def verify_campaign(game):
    """Return playtest evidence for a compiled campaign, using a private copy."""
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "candidate.json"
        path.write_text(json.dumps(game, ensure_ascii=False), encoding="utf-8")
        app = create_app({"TESTING": True, "SOLO_CAMPAIGN_PATH": path})
        return _play(app, game)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", nargs="?", type=Path, default=ROOT / "instance" / "gemini_solo_campaign.json",
                        help="Compiled solo campaign JSON")
    args = parser.parse_args()
    try:
        game = json.loads(args.path.read_bytes())
        evidence = verify_campaign(game)
    except (KeyError, IndexError, OSError, TypeError, ValueError) as error:
        print(f"FAIL · {error}")
        return 1
    print(json.dumps({"passed": True, **evidence}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

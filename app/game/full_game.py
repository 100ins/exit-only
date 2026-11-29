"""Check the envelope and self-contained document for a generated browser game."""

from html.parser import HTMLParser
import re

from .expedition import require_fields


MAX_DOCUMENT_BYTES = 1_000_000
MAX_PLAYTEST_STEPS = 85
TEST_ID = re.compile(r"[a-z0-9]+(?:[-_][a-z0-9]+)*")
PRESS_KEYS = {
    "Enter", "Space", " ", "Escape", "Backspace", "Tab",
    "ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight",
    "Home", "End", "PageUp", "PageDown",
}
UNSUPPORTED_TAGS = {
    "applet", "base", "embed", "fencedframe", "form", "frame", "frameset",
    "iframe", "link", "object", "portal",
}
RESOURCE_ATTRS = {
    "action", "background", "cite", "data", "formaction", "href", "imagesrcset",
    "longdesc", "manifest", "ping", "poster", "src", "srcdoc", "srcset", "xlink:href",
}
CLASSIC_SCRIPT_TYPES = {"", "text/javascript", "application/javascript", "text/ecmascript", "application/ecmascript"}
IMAGE_DATA = re.compile(r"data:image/(?:png|jpeg|webp|gif|svg\+xml)(?:;[^,]*)?,", re.IGNORECASE)
STYLE_URL = re.compile(r"""\burl\s*\(\s*(?:"([^"]*)"|'([^']*)'|([^)]*))\s*\)""", re.IGNORECASE)
FORBIDDEN_SCRIPT = re.compile(
    r"\b(?:eval|Function|fetch|import)\s*\("
    r"|\b(?:XMLHttpRequest|WebSocket|EventSource|WebTransport|RTCPeerConnection"
    r"|Worker|SharedWorker|BroadcastChannel|localStorage|sessionStorage|indexedDB"
    r"|CacheStorage|FileSystemHandle|showOpenFilePicker|showSaveFilePicker)\b"
    r"|\bnavigator\s*\.\s*(?:sendBeacon|serviceWorker|clipboard)\b"
    r"|\bdocument\s*\.\s*(?:cookie|domain|write|writeln)\b"
    r"|\b(?:window|self|globalThis|document)\s*\.\s*(?:location|parent|top|opener|frames)\b"
    r"|\b(?:window|self|globalThis)\s*\.\s*open\s*\("
    r"|\b(?:parent|top|opener)\s*\.\s*(?:postMessage|location|document|window|frames)\b"
    r"|\blocation\s*\.\s*(?:assign|replace|href|reload)\b"
    r"|(?:^|[;\n{])\s*location\s*="
)


def _text(value, limit, field, *, optional=False):
    if type(value) is not str or len(value) > limit or (not optional and not value.strip()):
        raise ValueError(f"{field}은 {limit}자 이내의 텍스트여야 합니다.")
    if re.search(r"[\x00-\x08\x0b-\x0c\x0e-\x1f\uD800-\uDFFF]", value):
        raise ValueError(f"{field}에 사용할 수 없는 문자가 들어 있습니다.")
    return value


def _fragment(value):
    return bool(re.fullmatch(r"#[^\s]+", value) or value == "#")


def _check_style(css):
    if re.search(r"@import\b", css, re.IGNORECASE):
        raise ValueError("게임 스타일은 외부 파일을 불러올 수 없습니다.")
    for match in STYLE_URL.finditer(css):
        address = next(value for value in match.groups() if value is not None).strip()
        if not (_fragment(address) or IMAGE_DATA.match(address)):
            raise ValueError("게임 스타일에 외부 파일 주소가 들어 있습니다.")


def _check_script(script):
    if FORBIDDEN_SCRIPT.search(script):
        raise ValueError("게임 스크립트에 미리보기에서 제공하지 않는 브라우저 기능이 들어 있습니다.")


class _GameDocument(HTMLParser):
    """Reject ordinary external dependencies before loading the isolated frame.

    The browser iframe and response policies enforce isolation at runtime.
    """

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.opened = set()
        self.closed = set()
        self.raw_tag = None
        self.has_style = False
        self.has_script = False

    def handle_starttag(self, tag, attrs):
        if tag in UNSUPPORTED_TAGS:
            raise ValueError(f"게임 HTML에서 <{tag}> 요소를 사용할 수 없습니다.")

        attributes = {name: (value or "").strip() for name, value in attrs}
        if len(attributes) != len(attrs):
            raise ValueError(f"게임 HTML의 <{tag}> 요소에 중복된 속성이 있습니다.")
        if tag == "meta" and "http-equiv" in attributes:
            raise ValueError("게임 HTML의 meta 요소에서 http-equiv를 사용할 수 없습니다.")
        if tag == "script" and attributes.get("type", "").lower() not in CLASSIC_SCRIPT_TYPES:
            raise ValueError("게임은 문서 안에 작성된 일반 JavaScript를 사용해야 합니다.")

        for name, value in attributes.items():
            if name == "style":
                _check_style(value)
            elif name.startswith("on"):
                _check_script(value)
            elif name in RESOURCE_ATTRS:
                if name in ("href", "xlink:href") and _fragment(value):
                    continue
                if name in ("src", "href", "xlink:href") and tag in ("img", "image") and IMAGE_DATA.match(value):
                    continue
                raise ValueError(f"게임 HTML의 <{tag}> 요소에 지원하지 않는 {name} 주소가 있습니다.")
            elif name == "target" and value not in ("", "_self"):
                raise ValueError("게임의 링크는 같은 화면 안에서만 이동할 수 있습니다.")
        self.opened.add(tag)
        if tag in ("script", "style"):
            self.raw_tag = tag

    def handle_endtag(self, tag):
        self.closed.add(tag)
        if tag == self.raw_tag:
            self.raw_tag = None

    def handle_data(self, data):
        if self.raw_tag == "script" and data.strip():
            _check_script(data)
            self.has_script = True
        elif self.raw_tag == "style" and data.strip():
            _check_style(data)
            self.has_style = True


def _validate_document(html):
    _text(html, MAX_DOCUMENT_BYTES, "게임 HTML")
    if len(html.encode("utf-8")) > MAX_DOCUMENT_BYTES:
        raise ValueError("게임 HTML의 크기는 1MB 이하여야 합니다.")
    document = _GameDocument()
    try:
        document.feed(html)
        document.close()
    except AssertionError as error:
        raise ValueError("게임 HTML의 문서 형식을 읽을 수 없습니다.") from error
    required = {"html", "head", "body", "style", "script"}
    if not required <= document.opened or not required <= document.closed:
        raise ValueError("게임에는 HTML 문서 전체와 문서 안의 style 및 script가 필요합니다.")
    if not document.has_style or not document.has_script:
        raise ValueError("게임의 스타일과 조작 코드는 비어 있을 수 없습니다.")
    if not re.search(r"\b(?:data-game-outcome|gameOutcome)\b", html) or not re.search(r"\bescaped\b", html):
        raise ValueError("탈출 성공 상태를 나타내는 data-game-outcome 표시가 필요합니다.")


def _validate_step(step, index):
    label = f"{index}번째 플레이 테스트"
    require_fields(step, "action target value expected", label)
    action = step["action"]
    if action not in ("click", "press", "fill"):
        raise ValueError(f"{label}에서 지원하지 않는 조작입니다.")
    target = _text(step["target"], 80, f"{label}의 대상")
    if not TEST_ID.fullmatch(target):
        raise ValueError(f"{label}의 대상은 영문 소문자와 숫자로 이루어진 data-testid 값이어야 합니다.")
    value = _text(step["value"], 240, f"{label}의 입력값", optional=True)
    if action == "click" and value:
        raise ValueError(f"{label}의 클릭 입력값은 비워야 합니다.")
    if action == "press" and value not in PRESS_KEYS and not re.fullmatch(r"[A-Za-z0-9]", value):
        raise ValueError(f"{label}에서는 방향키 또는 게임 내 일반 키만 누를 수 있습니다.")
    _text(step["expected"], 480, f"{label}의 예상 화면", optional=True)


def validate_full_game(draft, *, require_playtest=True):
    """Check one game and its action trace without executing model-authored code."""
    require_fields(draft, "title description html playtest", "게임 응답")
    title = _text(draft["title"], 100, "게임 제목").strip()
    description = _text(draft["description"], 700, "게임 소개").strip()
    _validate_document(draft["html"])
    steps = draft["playtest"]
    minimum_steps = 1 if require_playtest else 0
    if type(steps) is not list or not minimum_steps <= len(steps) <= MAX_PLAYTEST_STEPS:
        raise ValueError(f"플레이 테스트는 {minimum_steps}~{MAX_PLAYTEST_STEPS}단계여야 합니다.")
    for index, step in enumerate(steps, 1):
        _validate_step(step, index)
    return {**draft, "title": title, "description": description}

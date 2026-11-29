"""Read a standalone HTML game from a Gemini plain-text response."""

import json
from html.parser import HTMLParser
import re

from .full_game import MAX_PLAYTEST_STEPS, _validate_step


COMPLETION_MARKER = "<!-- GEMINI_GAME_COMPLETE -->"
PLAYTEST_MARKER = "<!-- NIGHT_ARCHIVE_PLAYTEST"
DOCUMENT_START = re.compile(r"<!doctype\s+html\s*>", re.IGNORECASE)
DOCUMENT_END = re.compile(r"</html\s*>\Z", re.IGNORECASE)
FENCED_OUTPUT = re.compile(r"```(?:html)?[ \t]*\r?\n(.*?)\r?\n```", re.DOTALL | re.IGNORECASE)


class _Metadata(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.in_head = False
        self.in_title = False
        self.title_parts = []
        self.description = ""

    def handle_starttag(self, tag, attrs):
        if tag == "head":
            self.in_head = True
        elif tag == "title" and self.in_head and not self.title_parts:
            self.in_title = True
        elif tag == "meta" and self.in_head and not self.description:
            fields = dict(attrs)
            if (fields.get("name") or "").strip().lower() == "description":
                self.description = (fields.get("content") or "").strip()

    def handle_endtag(self, tag):
        if tag == "title":
            self.in_title = False
        elif tag == "head":
            self.in_head = False
            self.in_title = False

    def handle_data(self, data):
        if self.in_title:
            self.title_parts.append(data)


def _response_text(envelope, report):
    if not isinstance(envelope, dict):
        raise ValueError("Gemini 응답 형식을 읽을 수 없습니다.")
    report["model_version"] = envelope.get("modelVersion")
    report["usage"] = envelope.get("usageMetadata", {})
    candidates = envelope.get("candidates")
    if not isinstance(candidates, list) or len(candidates) != 1 or not isinstance(candidates[0], dict):
        raise ValueError("Gemini 응답에는 게임 후보 하나가 필요합니다.")
    candidate = candidates[0]
    report["finish_reason"] = candidate.get("finishReason")
    if report["finish_reason"] not in ("STOP", "MAX_TOKENS"):
        raise ValueError("Gemini가 게임 문서 생성을 완료하지 못했습니다.")
    content = candidate.get("content")
    parts = content.get("parts") if isinstance(content, dict) else None
    if not isinstance(parts, list):
        raise ValueError("Gemini 응답에 게임 코드가 없습니다.")
    texts = []
    for part in parts:
        if not isinstance(part, dict):
            raise ValueError("Gemini 응답의 게임 코드 형식이 올바르지 않습니다.")
        if part.get("thought"):
            continue
        text = part.get("text", "")
        if not isinstance(text, str):
            raise ValueError("Gemini 응답의 게임 코드 형식이 올바르지 않습니다.")
        texts.append(text)
    return "".join(texts).strip()


def _parse_playtest(manifest):
    try:
        steps = json.loads(manifest)
        if not isinstance(steps, list) or not 1 <= len(steps) <= MAX_PLAYTEST_STEPS:
            return []
        for index, step in enumerate(steps, 1):
            _validate_step(step, index)
    except (ValueError, TypeError):
        return []
    return steps


def extract_raw_game(envelope, report):
    """Extract complete HTML and optional private replay instructions."""
    source = _response_text(envelope, report)
    fenced = FENCED_OUTPUT.fullmatch(source)
    if fenced:
        source = fenced.group(1).strip()
    has_marker = source.endswith(COMPLETION_MARKER)
    report["completion_marker_seen"] = has_marker
    if has_marker:
        source = source[:-len(COMPLETION_MARKER)].rstrip()

    document, separator, footer = source.rpartition(PLAYTEST_MARKER)
    has_manifest = bool(separator and DOCUMENT_END.search(document.rstrip()))
    report["playtest_manifest_seen"] = has_manifest
    if has_manifest:
        manifest, closing, tail = footer.rpartition("-->")
        playtest = _parse_playtest(manifest) if closing and not tail.strip() and "-->" not in manifest else []
        html = document.rstrip()
    else:
        playtest = []
        html = source
    report["playtest_manifest_valid"] = bool(playtest)
    if not DOCUMENT_START.match(html) or not DOCUMENT_END.search(html):
        raise ValueError("Gemini 응답에 처음부터 </html>까지 닫힌 게임 문서가 없습니다.")

    metadata = _Metadata()
    try:
        metadata.feed(html)
        metadata.close()
    except AssertionError as error:
        raise ValueError("게임 문서의 제목과 소개를 읽을 수 없습니다.") from error
    title = "".join(metadata.title_parts).strip()
    if not title:
        raise ValueError("게임 문서의 <title>에 제목이 필요합니다.")
    return {
        "title": title,
        "description": metadata.description or "Gemini가 생성한 1인 방탈출 게임.",
        "html": html,
        "playtest": playtest,
    }

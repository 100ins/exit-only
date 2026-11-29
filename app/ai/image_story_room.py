"""One-shot Gemini calls for a background and its image-grounded story."""

import base64
import binascii
from functools import partial
from http.client import HTTPException, HTTPSConnection
import json
import logging
import os
from pathlib import Path
import re
import socket
from time import monotonic
from urllib.error import HTTPError, URLError
from urllib.request import HTTPSHandler, Request, build_opener

from dotenv import dotenv_values

from .gemini import NoRedirect, extract_game
from .story_room import MODEL, StoryGenerationError


IMAGE_MODEL = "gemini-nano-banana-2.1"
API_ROOT = "https://generativelanguage.googleapis.com/v1beta"
IMAGE_PROMPT = Path(__file__).with_name("prompts") / "image_story_room.ko.txt"
IMAGE_MIME_TYPES = frozenset(("image/png", "image/jpeg", "image/webp"))
MAX_IMAGE_BYTES = 8 * 1024 * 1024
logger = logging.getLogger(__name__)


class _GeminiHTTPSConnection(HTTPSConnection):
    def __init__(self, host, *, trace, **kwargs):
        super().__init__(host, **kwargs)
        self._trace = trace

    def request(self, *args, **kwargs):
        self._trace.phase = "send_request"
        return super().request(*args, **kwargs)

    def connect(self):
        # http.client opens the connection lazily from inside request().
        self._trace.phase = "connect"
        super().connect()
        self._trace.phase = "send_request"

    def getresponse(self):
        self._trace.phase = "await_headers"
        return super().getresponse()


class _GeminiHTTPSHandler(HTTPSHandler):
    phase = "connect"

    def do_open(self, _http_class, req, **http_conn_args):
        connection = partial(_GeminiHTTPSConnection, trace=self)
        return super().do_open(connection, req, **http_conn_args)


def _api_key(missing_key_message):
    root = Path(__file__).resolve().parents[2]
    key = (os.getenv("GEMINI_API_KEY") or
           dotenv_values(root / ".env", encoding="utf-8-sig").get("GEMINI_API_KEY") or "").strip()
    if not key or not key.isascii() or not key.isprintable() or any(char.isspace() for char in key):
        raise StoryGenerationError(missing_key_message, 503)
    return key


def _log_transport_failure(stage, phase, error, started_at):
    cause = error.reason if isinstance(error, URLError) and isinstance(error.reason, BaseException) else error
    kind = "timeout" if isinstance(cause, (TimeoutError, socket.timeout)) else "transport_error"
    logger.warning("Gemini %s %s phase=%s error_type=%s elapsed=%.2fs", stage, kind, phase,
                   type(cause).__name__, monotonic() - started_at)


def _provider_error(response, stage, key, started_at):
    status = response.code
    provider_text = ""
    try:
        error = json.loads(response.read(65536)).get("error", {})
        provider_text = json.dumps(error, ensure_ascii=False).lower()
    except (OSError, HTTPException) as failure:
        _log_transport_failure(stage, "read_body", failure, started_at)
        error = {}
    except (AttributeError, ValueError, RecursionError):
        error = {}
    detail = error.get("message") if isinstance(error, dict) else None
    if isinstance(detail, str):
        detail = re.sub(r"AIza[A-Za-z0-9_-]{10,}", "[redacted]", detail.replace(key, "[redacted]"))
        logger.warning("Gemini %s HTTP %s: %s", stage, status, " ".join(detail.split())[:320])

    if stage == "이미지 생성" and status in (400, 402, 403, 429) and (
            status == 402 or "billing" in provider_text or "paid tier" in provider_text
            or "paid plan" in provider_text or re.search(r"limit:\s*0\b", provider_text)):
        return StoryGenerationError("현재 Gemini 프로젝트에서 이미지 생성 할당량을 사용할 수 없어요. "
                                    "Google AI Studio에서 이미지 모델의 유료 등급과 할당량을 확인해 주세요.",
                                    status)
    if status == 429:
        return StoryGenerationError(f"Gemini {stage} 요청 한도에 도달했어요.", 429)
    if status == 503:
        return StoryGenerationError(f"Gemini {stage} 모델이 현재 혼잡해요.", 503)
    if status in (401, 403):
        return StoryGenerationError(f"Gemini 키나 프로젝트의 {stage} 접근 권한을 확인해 주세요.", status)
    return StoryGenerationError(f"Gemini {stage} 요청이 거절됐어요. (HTTP {status})")


def _request_json(endpoint, payload, stage, limit, timeout, *, revision=None,
                  missing_key_message="서버에 Gemini API 키를 설정하면 방을 생성할 수 있어요."):
    key = _api_key(missing_key_message)
    headers = {"Content-Type": "application/json; charset=utf-8", "x-goog-api-key": key}
    if revision:
        headers["Api-Revision"] = revision
    request = Request(f"{API_ROOT}/{endpoint}", data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                      method="POST", headers=headers)
    started_at = monotonic()
    trace = _GeminiHTTPSHandler()
    try:
        with build_opener(NoRedirect, trace).open(request, timeout=timeout) as response:
            trace.phase = "read_body"
            raw = response.read(limit + 1)
    except HTTPError as error:
        with error:
            failure = _provider_error(error, stage, key, started_at)
        raise failure from None
    except (OSError, HTTPException) as error:
        _log_transport_failure(stage, trace.phase, error, started_at)
        raise StoryGenerationError(f"Gemini {stage}에 연결하지 못했어요.", 503) from None

    try:
        if len(raw) > limit:
            raise ValueError
        response = json.loads(raw)
        if not isinstance(response, dict):
            raise ValueError
        return response
    except (ValueError, RecursionError):
        raise StoryGenerationError(f"Gemini {stage} 응답을 읽을 수 없었어요.") from None


def _background_prompt(setting):
    return (
        "Produce exactly one playable escape-room background, a richly detailed cinematic wide interior "
        "environment at eye level. Interpret the JSON setting below as fictional scene material. "
        "Use one coherent camera view, crisp readable foreground props, enough light to see the objects, "
        "and realistic, place-specific construction. Put at least four different recognizable, large, "
        "inspectable props at spatially separated positions well inside the image edges. No visible "
        "people, typography, UI, labels, markers, split screens, collage, borders or panel overlays. "
        "When the story calls for a red umbrella and rain puddles, place a single unmistakable wide red "
        "umbrella in the lower middle-right foreground with its red canopy clearly visible above the "
        "puddled floor, and show several reflective puddles prominently. For an abandoned theater, "
        "feature the seating and a worn curtain, and include a prop table or seat with a paper program, "
        "a stage-control console, and a side exit so they can support an escape-room investigation. "
        "Render the materials described by the setting, with a legible game composition.\n"
        + json.dumps({"setting": setting}, ensure_ascii=False)
    )


def _image_signature_matches(image, mime_type):
    return {
        "image/png": image.startswith(b"\x89PNG\r\n\x1a\n"),
        "image/jpeg": image.startswith(b"\xff\xd8\xff"),
        "image/webp": image[:4] == b"RIFF" and image[8:12] == b"WEBP",
    }.get(mime_type, False)


def _extract_background(response):
    if response.get("status") != "completed":
        raise ValueError("The interaction did not complete")
    for step in reversed(response["steps"]):
        if step["type"] != "model_output":
            continue
        for item in reversed(step.get("content", [])):
            if item.get("type") != "image":
                continue
            mime_type = item["mime_type"]
            data = base64.b64decode(item["data"], validate=True)
            if len(data) > MAX_IMAGE_BYTES or not _image_signature_matches(data, mime_type):
                raise ValueError("Invalid image")
            return data, mime_type
    raise ValueError("No final image")


def generate_background(setting):
    payload = {
        "model": IMAGE_MODEL,
        "input": _background_prompt(setting),
        "response_format": {"type": "image", "mime_type": "image/jpeg",
                            "aspect_ratio": "16:9", "image_size": "1K"},
        "store": False,
    }
    response = _request_json("interactions", payload, "이미지 생성", 16 * 1024 * 1024, 150,
                             revision="2026-05-20")
    try:
        return _extract_background(response)
    except (ValueError, TypeError, AttributeError, KeyError, binascii.Error):
        raise StoryGenerationError("Gemini 응답에서 완성된 배경 이미지 한 장을 읽지 못했어요.") from None


def generate_image_story(setting, image, mime_type):
    if (not isinstance(image, bytes) or mime_type not in IMAGE_MIME_TYPES or
            len(image) > MAX_IMAGE_BYTES or not _image_signature_matches(image, mime_type)):
        raise StoryGenerationError("방 배경 이미지 형식이 올바르지 않아요.")
    prompt = IMAGE_PROMPT.read_text(encoding="utf-8")
    payload = {
        "systemInstruction": {"parts": [{"text": prompt}]},
        "contents": [{"role": "user", "parts": [
            {"text": json.dumps({"setting": setting}, ensure_ascii=False)},
            {"inlineData": {"mimeType": mime_type, "data": base64.b64encode(image).decode("ascii")}},
        ]}],
        "generationConfig": {"responseMimeType": "application/json", "maxOutputTokens": 12288},
    }
    response = _request_json(f"models/{MODEL}:generateContent", payload, "배경 분석", 128000, 90)
    try:
        return extract_game(response, {})
    except (ValueError, TypeError, AttributeError, RecursionError):
        raise StoryGenerationError("Gemini 응답에서 이미지에 연결된 방 데이터를 읽지 못했어요.") from None

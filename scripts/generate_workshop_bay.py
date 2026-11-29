"""Request a Gemini-designed repair bay and publish only a verified game."""

import argparse
import json
import os
import re
from datetime import datetime, timezone
from hashlib import sha256
from urllib.error import HTTPError
from urllib.request import Request, build_opener

from dotenv import dotenv_values

from app.game.workshop_bay import (
    MAX_ACTIONS, MIN_ACTIONS, OBJECTS, STATE_OPTIONS, TOOLS, TOOL_TARGETS,
    initial_state, validate_workshop,
)
from scripts.generate_game import AI_DIR, INSTANCE, ROOT, NoRedirect, extract_game, json_bytes, publish_file
from scripts.generate_workshop import MODEL, http_error_report, redact_error_text


PUBLICATION = "workshop_bay_gemini.json"
OUTPUT_LIMIT = 32768
MAX_RESPONSE_BYTES = 384_000


def response_schema():
    facts = {
        "type": "object",
        "properties": {
            key: {"type": "string", "enum": list(options)}
            for key, options in STATE_OPTIONS.items()
        },
        "additionalProperties": False,
    }
    action = {
        "id": {"type": "string"},
        "label": {"type": "string"},
        "object": {"type": "string", "enum": list(OBJECTS)},
        "tool": {"enum": [None, *TOOLS]},
        "description": {"type": "string"},
        "result": {"type": "string"},
        "requires": facts,
        "effects": facts,
    }
    observations = {key: {"type": "string"} for key in OBJECTS}
    return {
        "type": "object",
        "properties": {
            "observations": {
                "type": "object", "properties": observations, "required": list(observations),
                "additionalProperties": False,
            },
            "actions": {
                "type": "array",
                "minItems": MIN_ACTIONS,
                "maxItems": MAX_ACTIONS,
                "items": {
                    "type": "object", "properties": action, "required": list(action),
                    "additionalProperties": False,
                },
            },
        },
        "required": ["observations", "actions"],
        "additionalProperties": False,
    }


def build_payload():
    instructions = (AI_DIR / "prompts" / "workshop_bay.ko.txt").read_text(encoding="utf-8").strip()
    # Gemini accepts JSON mode without compiling the nested state enum schema.
    instructions += "\n\n출력 스키마\n" + json.dumps(response_schema(), ensure_ascii=False, indent=2)
    room = {"objects": OBJECTS, "initial_state": initial_state(), "tool_targets": TOOL_TARGETS}
    return {
        "systemInstruction": {"parts": [{"text": instructions}]},
        "contents": [{"role": "user", "parts": [{"text": json.dumps(room, ensure_ascii=False)}]}],
        "generationConfig": {
            "thinkingConfig": {"thinkingLevel": "HIGH"},
            "responseMimeType": "application/json",
            "maxOutputTokens": OUTPUT_LIMIT,
        },
    }


def attempt_directory(instance, attempt):
    if not 1 <= len(attempt) <= 40 or not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", attempt):
        raise ValueError("시도 이름에는 소문자, 숫자, 단어 사이의 하이픈만 사용할 수 있습니다.")
    return instance / f"workshop-bay-gemini-{attempt}"


def generate_once(key, payload, instance=INSTANCE, *, attempt="first"):
    run_dir = attempt_directory(instance, attempt)
    publication = instance / PUBLICATION
    receipt = run_dir / "report.json"
    if publication.is_file():
        print("A verified repair bay is already published. API calls: 0")
        return 2

    body = json_bytes(payload)
    request = Request(
        f"https://generativelanguage.googleapis.com/v1beta/models/{MODEL}:generateContent",
        data=body, method="POST",
        headers={"Content-Type": "application/json; charset=utf-8", "x-goog-api-key": key},
    )
    report = {
        "source": "gemini", "model": MODEL, "status": "reserved", "attempts": 0,
        "started_at": datetime.now(timezone.utc).isoformat(), "request_sha256": sha256(body).hexdigest(),
    }
    run_dir.mkdir(parents=True, exist_ok=True)
    try:
        with receipt.open("xb") as reservation:
            reservation.write(json_bytes(report))
    except FileExistsError:
        print("This attempt is already recorded. API calls: 0")
        return 2

    stage = "response"
    try:
        publish_file(run_dir / "request.json", body)
        opener = build_opener(NoRedirect)
        report.update(status="dispatching", attempts=1)
        publish_file(receipt, json_bytes(report))
        print(f"Sending one repair bay request to {MODEL}.", flush=True)
        with opener.open(request, timeout=240) as response:
            report["http_status"] = response.status
            raw = response.read(MAX_RESPONSE_BYTES + 1)
        if len(raw) > MAX_RESPONSE_BYTES:
            raise ValueError("Gemini 응답이 저장 크기 한도를 넘었습니다.")
        publish_file(run_dir / "response.json", raw)
        report["response_sha256"] = sha256(raw).hexdigest()
        game = extract_game(json.loads(raw), report)
        publish_file(run_dir / "candidate.json", json_bytes(game))
        stage = "game_validation"
        report["verification"] = validate_workshop(game)
        published = json_bytes({"source": "gemini", "model": MODEL, "game": game})
        publish_file(publication, published, create_only=True)
        report.update(status="published", game_sha256=sha256(published).hexdigest())
    except HTTPError as error:
        with error:
            report.update(http_error_report(error, key))
    except OSError as error:
        report.update(status="request_or_storage_error", error_type=type(error).__name__)
    except (ValueError, KeyError, AttributeError, TypeError) as error:
        report.update(status="invalid_response", failure_stage=stage, detail=redact_error_text(str(error), key))
    finally:
        publish_file(receipt, json_bytes(report))

    print(f"Repair bay: {report['status']}; attempts={report['attempts']}; report={receipt}")
    return 0 if report["status"] == "published" else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true", help="check prompt configuration without a network request")
    mode.add_argument("--live", action="store_true", help="send one real request and validate the returned game")
    parser.add_argument("--attempt", default="first", help="name an attempt while preserving earlier reports")
    args = parser.parse_args()
    try:
        run_dir = attempt_directory(INSTANCE, args.attempt)
    except ValueError as error:
        parser.error(str(error))
    payload = build_payload()
    env_path = ROOT / ".env"
    configured = dotenv_values(env_path, encoding="utf-8-sig") if env_path.is_file() else {}
    key = (os.getenv("GEMINI_API_KEY") or configured.get("GEMINI_API_KEY") or "").strip()
    key_ready = bool(key) and key.isascii() and key.isprintable() and not any(char.isspace() for char in key)
    if args.check:
        attempted = (run_dir / "report.json").is_file()
        print(f"Model: {MODEL}; prompt and schema loaded; key configured: {key_ready}; existing attempt: {attempted}; API calls: 0")
        return 0
    if not key_ready:
        parser.error("프로젝트 .env에 GEMINI_API_KEY를 설정해 주세요. API 호출 0회.")
    return generate_once(key, payload, attempt=args.attempt)


if __name__ == "__main__":
    raise SystemExit(main())

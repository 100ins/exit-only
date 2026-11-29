"""Generate and verify the workshop's interaction rules in one Gemini request."""

import argparse
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
import re
from urllib.error import HTTPError
from urllib.request import Request, build_opener

from dotenv import dotenv_values

from app.game.workshop import OBJECTS, STATE_OPTIONS, initial_state, validate_workshop
from scripts.generate_game import AI_DIR, INSTANCE, ROOT, NoRedirect, extract_game, json_bytes, publish_file


MODEL = "gemini-3.6-flash"
OUTPUT_LIMIT = 16384


def response_schema():
    state = {
        "type": "object",
        "properties": {
            key: {"type": "string", "enum": list(options)}
            for key, options in STATE_OPTIONS.items()
        },
        "additionalProperties": False,
    }
    action_fields = {
        "id": {"type": "string"},
        "label": {"type": "string"},
        "object": {"type": "string", "enum": list(OBJECTS)},
        "description": {"type": "string"},
        "result": {"type": "string"},
        "requires": state,
        "effects": state,
    }
    return {
        "type": "object",
        "properties": {
            "actions": {
                "type": "array",
                "minItems": 6,
                "maxItems": 18,
                "items": {
                    "type": "object",
                    "properties": action_fields,
                    "required": list(action_fields),
                    "additionalProperties": False,
                },
            },
        },
        "required": ["actions"],
        "additionalProperties": False,
    }


def build_payload():
    prompt = (AI_DIR / "prompts" / "workshop.ko.txt").read_text(encoding="utf-8").strip()
    # Keep the state enum schema in the instructions. Applying it as an API-side
    # output constraint can exceed Gemini's grammar complexity limit.
    prompt += "\n\n출력 스키마\n" + json.dumps(response_schema(), ensure_ascii=False, indent=2)
    room = {"objects": OBJECTS, "initial_state": initial_state()}
    return {
        "systemInstruction": {"parts": [{"text": prompt}]},
        "contents": [{"role": "user", "parts": [{"text": json.dumps(room, ensure_ascii=False)}]}],
        "generationConfig": {
            "thinkingConfig": {"thinkingLevel": "HIGH"},
            "responseMimeType": "application/json",
            "maxOutputTokens": OUTPUT_LIMIT,
        },
    }


def run_directory(instance, attempt):
    name = "workshop-gemini"
    if attempt:
        if len(attempt) > 40 or not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", attempt):
            raise ValueError("시도 이름에는 소문자, 숫자, 단어 사이의 하이픈만 사용할 수 있습니다.")
        name += "-" + attempt
    return instance / name


def redact_error_text(value, key):
    if not isinstance(value, str):
        return ""
    value = value.replace(key, "[redacted]")
    value = re.sub(r"AIza[A-Za-z0-9_-]{10,}", "[redacted]", value)
    return " ".join(value.split())[:360]


def http_error_report(error, key):
    report = {"status": "http_error", "http_status": error.code}
    try:
        body = json.loads(error.read(32_768)).get("error")
    except (AttributeError, OSError, ValueError):
        return report
    if not isinstance(body, dict):
        return report

    details = body.get("details")
    items = [item for item in details if isinstance(item, dict)] if isinstance(details, list) else []
    codes = [body.get("status"), *(item.get("reason") for item in items)]
    report["google_error_codes"] = list(dict.fromkeys(
        code for code in codes if isinstance(code, str) and re.fullmatch(r"[A-Z_]{3,70}", code)
    ))
    message = redact_error_text(body.get("message"), key)
    if message:
        report["google_error_detail"] = message

    violations = []
    for item in items:
        fields = item.get("fieldViolations")
        if isinstance(fields, list):
            for field in fields[:5]:
                if isinstance(field, dict):
                    violations.append({
                        "field": redact_error_text(field.get("field"), key),
                        "description": redact_error_text(field.get("description"), key),
                    })
    if violations:
        report["google_field_violations"] = violations[:5]
    return report


def generate_once(key, payload, instance=INSTANCE, *, attempt=None):
    run_dir = run_directory(instance, attempt)
    run_dir.mkdir(parents=True, exist_ok=True)
    publication = instance / "workshop_gemini.json"
    receipt = run_dir / "report.json"
    if publication.is_file():
        print("A verified workshop is already published. API calls: 0")
        return 2

    body = json_bytes(payload)
    request = Request(
        f"https://generativelanguage.googleapis.com/v1beta/models/{MODEL}:generateContent",
        data=body, method="POST",
        headers={"Content-Type": "application/json; charset=utf-8", "x-goog-api-key": key},
    )
    report = {
        "source": "gemini",
        "model": MODEL,
        "started_at": datetime.now(timezone.utc).isoformat(),
        "request_sha256": sha256(body).hexdigest(),
        "status": "reserved",
        "attempts": 0,
    }
    # Reserve the single attempt before dispatch, including across processes.
    try:
        with receipt.open("xb") as reservation:
            reservation.write(json_bytes(report))
    except FileExistsError:
        print("A workshop attempt is already recorded. API calls: 0")
        return 2

    stage = "response"
    try:
        publish_file(run_dir / "request.json", body)
        opener = build_opener(NoRedirect)
        report.update(status="dispatching", attempts=1)
        publish_file(receipt, json_bytes(report))
        print(f"Sending one request to {MODEL}.", flush=True)
        with opener.open(request, timeout=180) as response:
            report["http_status"] = response.status
            raw = response.read(256_001)
        if len(raw) > 256_000:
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

    print(f"Workshop: {report['status']}; attempts={report['attempts']}; report={receipt}")
    return 0 if report["status"] == "published" else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true", help="check prompt, schema and key without a network request")
    mode.add_argument("--live", action="store_true", help="generate and verify one real Gemini response")
    parser.add_argument("--attempt", help="explicit name for a new one-request attempt, preserving previous reports")
    args = parser.parse_args()

    try:
        run_dir = run_directory(INSTANCE, args.attempt)
    except ValueError as error:
        parser.error(str(error))
    payload = build_payload()
    key = (os.getenv("GEMINI_API_KEY") or dotenv_values(ROOT / ".env", encoding="utf-8-sig").get("GEMINI_API_KEY") or "").strip()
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

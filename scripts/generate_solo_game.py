"""Generate one standalone browser game with a single Gemini request."""

import argparse
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
import re
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, build_opener

from dotenv import dotenv_values

from app.game.full_game import validate_full_game
from app.routes.generated_solo import GAME_SLOTS, RUN_DIRECTORY
from scripts.generate_game import AI_DIR, INSTANCE, ROOT, NoRedirect, extract_game, json_bytes, publish_file


MODEL = "gemini-3.6-flash"
OUTPUT_LIMIT = 65536
RUN_DIR = INSTANCE / RUN_DIRECTORY
SETTINGS = {
    "theme": "고요한 심해 관측 정거장",
    "player_count": 1,
    "story": "혼자 남은 관측원이 정거장의 이상 원인을 알아내고, 구조를 요청해 구명정으로 빠져나가는 방탈출.",
    "preferences": (
        "공포와 시간제한 없이. 정거장을 탐색하고 조작하는 재미와 심해 특유의 고요함을 살린다. "
        "어떤 핵심 조작과 공간 구조가 이야기에 어울릴지는 직접 설계한다. "
        "관측창, 장치 반응, 조명, 공간 이동 등 플레이어가 보는 장면과 행동으로 사건을 전달한다."
    ),
}
CASTLE_SETTINGS = {
    "theme": "달빛이 드는 폐허가 된 성",
    "player_count": 1,
    "story": "홀로 폐성에 들어간 탐험가가 무너진 건물의 구조와 거기에 남은 장치를 이용해 바깥으로 빠져나온다.",
    "preferences": (
        "나디르 9호의 UV 관측, 차례로 밸브 맞추기, 주파수 조절, 구조 요청을 다른 이름으로 반복하지 않는다. "
        "성의 공간과 실제 사물 때문에 필요한 조작을 설계한다. 탐색하거나 직접 움직인 결과가 화면과 진행에 남아야 한다. "
        "고요한 달빛과 오래된 돌의 분위기. 공포와 시간제한 없이 한 사람이 화면의 단서만으로 풀 수 있어야 한다."
    ),
}


def build_payload(*, raw_document=False, scenario="nadir"):
    if scenario == "castle":
        prompt_name = "solo_full_game_castle.ko.txt"
        settings = CASTLE_SETTINGS
        raw_document = True
    else:
        prompt_name = "solo_full_game_raw.ko.txt" if raw_document else "solo_full_game.ko.txt"
        settings = SETTINGS
    prompt = (AI_DIR / "prompts" / prompt_name).read_text(encoding="utf-8").strip()
    generation_config = {
        "thinkingConfig": {"thinkingLevel": "HIGH"},
        "responseMimeType": "text/plain" if raw_document else "application/json",
        "maxOutputTokens": OUTPUT_LIMIT,
    }
    if not raw_document:
        generation_config["responseJsonSchema"] = response_schema()
    return {
        "systemInstruction": {"parts": [{"text": prompt}]},
        "contents": [{"role": "user", "parts": [{"text": json.dumps(settings, ensure_ascii=False)}]}],
        "generationConfig": generation_config,
    }


def response_schema():
    string = {"type": "string"}
    step = {
        "type": "object",
        "properties": {
            "action": {"type": "string", "enum": ["click", "press", "fill"]},
            "target": string, "value": string, "expected": string,
        },
        "required": ["action", "target", "value", "expected"],
        "additionalProperties": False,
    }
    return {
        "type": "object",
        "properties": {
            "title": string, "description": string, "html": string,
            "playtest": {"type": "array", "items": step},
        },
        "required": ["title", "description", "html", "playtest"],
        "additionalProperties": False,
    }


def google_error_codes(error):
    # Keep Google's symbolic status and reasons. Never store the response message.
    try:
        data = json.loads(error.read(32768)).get("error", {})
        values = [data.get("status")]
        values.extend(detail.get("reason") for detail in data.get("details", []) if isinstance(detail, dict))
    except (ValueError, AttributeError, TypeError, OSError):
        return []
    return list(dict.fromkeys(value for value in values if isinstance(value, str) and re.fullmatch(r"[A-Z_]{3,70}", value)))


def generate_once(key, payload, run_dir):
    run_dir.mkdir(parents=True, exist_ok=True)
    receipt = run_dir / "report.json"
    body = json_bytes(payload)
    raw_document = payload["generationConfig"]["responseMimeType"] == "text/plain"
    request = Request(f"https://generativelanguage.googleapis.com/v1beta/models/{MODEL}:generateContent",
                      data=body, method="POST",
                      headers={"Content-Type": "application/json; charset=utf-8", "x-goog-api-key": key})
    report = {
        "source": "gemini", "model": MODEL, "attempts": 0, "status": "reserved",
        "response_format": "html-document" if raw_document else "json",
        "started_at": datetime.now(timezone.utc).isoformat(),
        "request_sha256": sha256(body).hexdigest(),
    }
    if (run_dir / "game.json").exists():
        print("Already published. No request sent.")
        return 2
    try:
        with receipt.open("xb") as reservation:
            reservation.write(json_bytes(report))
    except FileExistsError:
        print("An attempt is already recorded. No request sent.")
        return 2

    started = time.monotonic()
    stage = "response"
    try:
        publish_file(run_dir / "request.json", body)
        opener = build_opener(NoRedirect)
        report.update(status="dispatching", attempts=1)
        publish_file(receipt, json_bytes(report))
        print(f"Sending one request to {MODEL} (HIGH, maxOutputTokens={OUTPUT_LIMIT}).", flush=True)
        with opener.open(request, timeout=420) as response:
            report["http_status"] = response.status
            raw = response.read(2_000_001)
        if len(raw) > 2_000_000:
            raise ValueError("Gemini 응답이 로컬 저장 크기 한도를 넘었습니다.")
        publish_file(run_dir / "response.json", raw)
        report["response_sha256"] = sha256(raw).hexdigest()
        if raw_document:
            from app.game.raw_solo import extract_raw_game

            draft = extract_raw_game(json.loads(raw), report)
        else:
            draft = extract_game(json.loads(raw), report)
        publish_file(run_dir / "candidate.json", json_bytes(draft))
        stage = "game_validation"
        report["status"] = "validating"
        publish_file(receipt, json_bytes(report))
        game = validate_full_game(draft, require_playtest=not raw_document)
        game_bytes = json_bytes({field: game[field] for field in ("title", "description", "html")})
        publish_file(run_dir / "game.json", game_bytes, create_only=True)
        report.update(status="published", game_sha256=sha256(game_bytes).hexdigest())
    except HTTPError as error:
        with error:
            report.update(status="http_error", http_status=error.code, google_error_codes=google_error_codes(error))
    except (OSError, URLError) as error:
        report.update(status="request_or_storage_error", error_type=type(error).__name__)
    except (KeyError, ValueError, AttributeError, TypeError) as error:
        report.update(status="invalid_response", failure_stage=stage,
                      detail=str(error).replace(key, "[redacted]")[:280])
    finally:
        report["elapsed_ms"] = round((time.monotonic() - started) * 1000)
        publish_file(receipt, json_bytes(report))
    print(f"Gemini full game: {report['status']}; attempts={report['attempts']}; report={receipt}")
    return 0 if report["status"] == "published" else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true", help="check the local request without network access")
    mode.add_argument("--live", action="store_true", help="send one actual generation request")
    parser.add_argument("--raw-document", action="store_true", help="receive complete HTML as plain text")
    parser.add_argument("--scenario", choices=GAME_SLOTS, default="nadir", help="select a separate game slot")
    args = parser.parse_args()

    payload = build_payload(raw_document=args.raw_document, scenario=args.scenario)
    run_dir = RUN_DIR if args.scenario == "nadir" else INSTANCE / GAME_SLOTS[args.scenario][0]
    key = (dotenv_values(ROOT / ".env", encoding="utf-8-sig").get("GEMINI_API_KEY") or "").strip()
    key_ready = bool(key) and key.isascii() and key.isprintable() and not any(char.isspace() for char in key)
    if args.check:
        config = payload["generationConfig"]
        print(f"Model: {MODEL}; format: {config['responseMimeType']}; thinking: HIGH; max output: {OUTPUT_LIMIT}; key configured: {key_ready}")
        print(f"Scenario: {args.scenario}; existing attempt: {(run_dir / 'report.json').is_file()}; API calls: 0")
        return 0
    if not key_ready:
        parser.error("프로젝트의 .env에 유효한 형식의 GEMINI_API_KEY가 필요합니다.")
    return generate_once(key, payload, run_dir)


if __name__ == "__main__":
    raise SystemExit(main())

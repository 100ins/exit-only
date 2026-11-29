"""Prepare or send one generation request for a solo or cooperative expedition."""

import argparse
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import tempfile
import time
import urllib.error
import urllib.request

from dotenv import dotenv_values

from app.ai.gemini import NoRedirect, extract_game
from app.game.generation import generation_settings
from app.game.recovery import prepare_game
from app.game.solo_campaign import compile_campaign
from scripts.verify_expedition import verify_candidate


ROOT = Path(__file__).resolve().parents[1]
AI_DIR = ROOT / "app" / "ai"
INSTANCE = ROOT / "instance"


def json_bytes(value):
    return (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def publish_file(path, contents, *, create_only=False):
    # Readers either see the entire previous file or the entire new one.
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        tmp_path = Path(tmp.name)
        try:
            tmp.write(contents)
        except OSError:
            tmp.close()
            tmp_path.unlink(missing_ok=True)
            raise
    try:
        if create_only:
            os.link(tmp_path, path)
        else:
            tmp_path.replace(path)
    finally:
        tmp_path.unlink(missing_ok=True)


def build_payload(settings=None, *, campaign=False, thinking_level=None):
    if settings is None:
        example = "deep_sea_campaign.json" if campaign else "deep_sea_duo.json"
        settings = json.loads((AI_DIR / "examples" / example).read_text(encoding="utf-8"))
    settings = generation_settings(settings)
    prompts = AI_DIR / "prompts"
    if campaign:
        if settings["player_count"] != 1:
            raise ValueError("새 캠페인은 1인 설정이 필요합니다.")
        instructions = (prompts / "solo_campaign.ko.txt").read_text(encoding="utf-8").strip()
        schema_name = "solo_campaign_schema.json"
    else:
        mode = "solo" if settings["player_count"] == 1 else "duo"
        instructions = "\n\n".join((prompts / filename).read_text(encoding="utf-8").strip()
                                    for filename in ("game_generation.ko.txt", f"{mode}.ko.txt"))
        schema_name = "game_schema.json"
    schema = json.loads((prompts / schema_name).read_text(encoding="utf-8"))
    generation_config = {
        "responseMimeType": "application/json",
        "responseJsonSchema": schema,
        "maxOutputTokens": 32768 if campaign else 8192,
    }
    if thinking_level is not None:
        generation_config["thinkingConfig"] = {"thinkingLevel": thinking_level}
    return {
        "systemInstruction": {"parts": [{"text": instructions}]},
        "contents": [{"role": "user", "parts": [{"text": json.dumps(settings, ensure_ascii=False)}]}],
        "generationConfig": generation_config,
    }


def generate_once(key, payload, instance, model, *, campaign=False):
    run_dir = instance / ("solo-gemini" if campaign else "gemini")
    run_dir.mkdir(parents=True, exist_ok=True)
    report_path = run_dir / "report.json"
    game_path = instance / ("gemini_solo_campaign.json" if campaign else "gemini_game.json")
    if game_path.exists():
        print("A published game already exists. No request sent.")
        return 2

    body = json_bytes(payload)
    endpoint = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    request = urllib.request.Request(
        endpoint, data=body, method="POST",
        headers={"Content-Type": "application/json; charset=utf-8", "x-goog-api-key": key},
    )
    report = {
        "source": "gemini",
        "format_version": 1 if campaign else 3,
        "model": model,
        "started_at": datetime.now(timezone.utc).isoformat(),
        "status": "reserved",
        "attempts": 0,
        "request_sha256": sha256(body).hexdigest(),
    }
    # Reserve the single attempt before dispatch, also across competing processes.
    try:
        with report_path.open("xb") as reservation:
            reservation.write(json_bytes(report))
    except FileExistsError:
        print("This test already has an attempt recorded. No request sent.")
        return 2

    started = time.monotonic()
    stage = "response"
    try:
        publish_file(run_dir / "request.json", body)
        opener = urllib.request.build_opener(NoRedirect)
        report.update(status="dispatching", attempts=1)
        publish_file(report_path, json_bytes(report))
        with opener.open(request, timeout=300 if campaign else 90) as response:
            report["http_status"] = response.status
            raw = response.read(2_000_001)
        if len(raw) > 2_000_000:
            raise ValueError("Response exceeded expected size")
        publish_file(run_dir / "response.json", raw)
        report["response_sha256"] = sha256(raw).hexdigest()
        draft = extract_game(json.loads(raw), report)
        publish_file(run_dir / "candidate.json", json_bytes(draft))
        settings = json.loads(payload["contents"][0]["parts"][0]["text"])
        stage = "draft"
        if campaign:
            from scripts.verify_solo_campaign import verify_campaign

            game = compile_campaign(draft)
            stage = "playtest"
            report["playtest"] = verify_campaign(game)
        else:
            game, repairs = prepare_game(draft, settings)
            report["repairs"] = repairs
            stage = "playtest"
            report["playtest"] = verify_candidate(game)
        game_data = json_bytes(game)
        publish_file(game_path, game_data)
        report.update(status="published", game_sha256=sha256(game_data).hexdigest())
    except urllib.error.HTTPError as error:
        report.update(status="http_error", http_status=error.code)
        error.close()
    except (OSError, urllib.error.URLError) as error:
        report.update(status="request_or_storage_error", error_type=type(error).__name__)
    except (KeyError, ValueError, AttributeError, TypeError) as error:
        report.update(status="invalid_response", failure_stage=stage, error_type=type(error).__name__)
        # Server-supplied error bodies are never logged. This message originates
        # locally from the JSON decoder, extractor, or game validator.
        report["detail"] = str(error).replace(key, "[redacted]")[:280]
    finally:
        report["elapsed_ms"] = round((time.monotonic() - started) * 1000)
        publish_file(report_path, json_bytes(report))
    print(f"Gemini test: {report['status']}; attempts={report['attempts']}; report={report_path}")
    return 0 if report["status"] == "published" else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true", help="check local inputs without network access")
    mode.add_argument("--live", action="store_true", help="send one real generation request")
    parser.add_argument("--model", help="use this exact Gemini model for the single request")
    parser.add_argument("--campaign", action="store_true", help="generate the four-scene solo game")
    parser.add_argument("--thinking-level", choices=("MINIMAL", "LOW", "MEDIUM", "HIGH"),
                        help="set the reasoning level on a compatible Gemini model")
    parser.add_argument("--settings", type=Path, help="read a settings JSON file")
    args = parser.parse_args()
    if args.live and not args.model:
        parser.error("--live requires an explicit --model")
    if args.model and not re.fullmatch(r"gemini-[a-z0-9][a-z0-9.-]{0,90}", args.model):
        parser.error("invalid Gemini model identifier")
    try:
        if args.settings:
            settings = json.loads(args.settings.read_text(encoding="utf-8-sig"))
            if not isinstance(settings, dict):
                raise ValueError("게임 설정은 JSON 객체여야 합니다.")
            payload = build_payload(settings, campaign=args.campaign, thinking_level=args.thinking_level)
        else:
            payload = build_payload(campaign=args.campaign, thinking_level=args.thinking_level)
    except (ValueError, OSError) as error:
        parser.error(f"설정을 읽을 수 없습니다. {error}")
    env_path = ROOT / ".env"
    file_values = dotenv_values(env_path, encoding="utf-8-sig") if env_path.is_file() else {}
    key = (os.getenv("GEMINI_API_KEY") or file_values.get("GEMINI_API_KEY") or "").strip()
    key_available = bool(key) and key.isascii() and key.isprintable() and not any(c.isspace() for c in key)
    if args.check:
        count = json.loads(payload["contents"][0]["parts"][0]["text"])["player_count"]
        run_dir = INSTANCE / ("solo-gemini" if args.campaign else "gemini")
        print(f"Model: {args.model or 'not selected'}; players: {count}; prompt and schema loaded; key configured: {key_available}")
        print(f"Existing attempt: {(run_dir / 'report.json').exists()}; API calls: 0")
        return 0
    if not key_available:
        print("Set GEMINI_API_KEY in the project .env. API calls: 0")
        return 2
    return generate_once(key, payload, INSTANCE, args.model, campaign=args.campaign)


if __name__ == "__main__":
    raise SystemExit(main())

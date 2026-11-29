"""Repair a previously archived Gemini draft and publish it after offline playtesting."""

import errno
from hashlib import sha256
import json
import os
from pathlib import Path

from app.game.recovery import prepare_game
from scripts.generate_game import INSTANCE, json_bytes, publish_file
from scripts.verify_expedition import archived_draft, require, same_json, verify_candidate


def lock_recovery(stream):
    # All recovery entry points share this lock. Closing the handle releases it,
    # including when a worker dies before it can finish the two-file publication.
    if os.name == "nt":
        import msvcrt

        stream.seek(0)
        msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
    else:
        import fcntl

        fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)


def recover_locked(game_path, archive):
    report_path = archive / "report.json"
    report_bytes = report_path.read_bytes()
    receipt = json.loads(report_bytes)
    status = receipt["status"]
    if status in ("published", "dispatching", "reserved"):
        return 2
    resuming = status == "recovering"
    if not resuming and game_path.exists():
        return 2
    require(status == "invalid_response" or resuming, "보관된 검증 실패 초안이 필요합니다.")
    original = receipt["initial_failure"] if resuming else receipt
    require(original.get("status") == "invalid_response" and original.get("failure_stage") in ("draft", "playtest"),
            "초안이나 플레이 검증에서 실패한 기록이 필요합니다.")
    require(original.get("format_version") in (2, 3) and original.get("source") == "gemini"
            and type(original.get("attempts")) is int and original["attempts"] == 1,
            "설정과 원본 초안을 보관한 1회 호출 기록이 필요합니다.")
    draft, settings = archived_draft(archive, original)
    game, repairs = prepare_game(draft, settings)
    playtest = verify_candidate(game)
    data = json_bytes(game)

    # Record precisely what passed verification before exposing the game. A retry
    # can finish an interrupted publication, but cannot adopt an unrelated file.
    pending = {key: value for key, value in original.items() if key not in ("failure_stage", "error_type", "detail")}
    pending.update(status="recovering", initial_failure=original, format_version=3, repairs=repairs,
                   playtest=playtest, game_sha256=sha256(data).hexdigest())
    require(report_path.read_bytes() == report_bytes, "복구 중 생성 기록이 변경됐습니다.")
    if resuming:
        require(same_json(receipt, pending), "중단된 게시 기록과 재검증한 결과가 다릅니다.")
    else:
        publish_file(report_path, json_bytes(pending))
    try:
        publish_file(game_path, data, create_only=True)
    except FileExistsError:
        require(resuming and game_path.read_bytes() == data, "다른 게임이 이미 게시되어 있습니다.")
    pending["status"] = "published"
    publish_file(report_path, json_bytes(pending))
    return 0


def recover_saved(instance):
    """Return 0 for success, 1 for unavailable/invalid data, 2 for busy/already published."""
    instance = Path(instance)
    archive = instance / "gemini"
    game_path = instance / "gemini_game.json"
    if not (archive / "report.json").is_file():
        return 2 if game_path.is_file() else 1
    try:
        with (archive / "recovery.lock").open("a+b") as lock:
            try:
                lock_recovery(lock)
            except OSError as error:
                if error.errno in (errno.EACCES, errno.EAGAIN, errno.EDEADLK):
                    return 2
                raise
            return recover_locked(game_path, archive)
    except (ValueError, KeyError, TypeError, IndexError, AttributeError, OSError):
        return 1


if __name__ == "__main__":
    result = recover_saved(INSTANCE)
    print((
        "저장된 응답으로 원정을 복구하고 탈출까지 검증했습니다.",
        "복구할 원본과 설정을 확인할 수 없거나, 로컬 검증을 통과하지 못했습니다.",
        "게시된 원정이 있거나 생성 또는 복구가 진행 중입니다.",
    )[result])
    raise SystemExit(result)

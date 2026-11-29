"""Recover the previous verified Gemini circuit as an option in the repair bay."""

import json
from hashlib import sha256

from app.game.workshop import validate_workshop as validate_archive
from app.game.workshop_bay import escape_method, initial_state, perform_action, validate_workshop
from scripts.generate_game import AI_DIR, INSTANCE, json_bytes, publish_file


ORIGIN = INSTANCE / "workshop_gemini.json"
SAMPLE = AI_DIR / "examples" / "workshop_bay.json"
PUBLICATION = INSTANCE / "workshop_bay_adapted.json"

ARCHIVE_RULES = {
    "connect_battery": ("battery", "battery", {"battery": "charged", "lever": "idle"},
                        {"battery": "connected"}),
    "disconnect_battery": ("battery", "battery", {"battery": "connected", "panel": "offline"},
                           {"battery": "charged"}),
    "bridge_panel_wiring": ("panel", "cable", {"battery": "connected", "cable": "loose", "panel": "offline"},
                            {"cable": "bridged", "panel": "powered"}),
    "unbridge_panel_wiring": ("cable", "cable", {"cable": "bridged", "panel": "powered"},
                              {"cable": "loose", "panel": "offline"}),
}

FACT_KEYS = {"panel": "console"}
FACT_VALUES = {
    "battery": {"charged": "carried", "connected": "console"},
    "cable": {"loose": "carried", "bridged": "console"},
    "panel": {"powered": "online"},
}
OBSERVATIONS = {
    "console": ("중계기 표시가 찍힌 퓨즈 소켓 옆에 별도의 비상 전원 포트가 있다. "
                "포트 아래의 두 접점은 정비 케이블로 이을 수 있다."),
    "log": ("일반 제어 회로는 펌프의 평형 신호를 기다린다. "
            "수동 레버가 복귀 위치면 제어판 아래 비상 포트에 배터리를 꽂을 수 있다. "
            "해치를 열기 전에 격실 압력을 맞춰야 한다."),
    "battery": ("충전 표시가 켜져 있다. 케이스는 레버 틈에 들어갈 만큼 작고 단단하며, "
                "커넥터에는 중계기와 비상 전원 포트에 쓰는 규격이 표시돼 있다."),
}


def translate_facts(facts):
    return {FACT_KEYS.get(key, key): FACT_VALUES.get(key, {}).get(value, value)
            for key, value in facts.items()}


def translate_circuit(archive):
    archived_actions = {action["id"]: action for action in archive["actions"]}
    circuit = []
    for action_id, (target, tool, requires, effects) in ARCHIVE_RULES.items():
        action = archived_actions.get(action_id)
        if (not action or action["object"] != target
                or action["requires"] != requires or action["effects"] != effects):
            raise ValueError(f"보관된 Gemini 동작을 확인할 수 없습니다. {action_id}")
        circuit.append({**action, "object": "console", "tool": tool,
                        "requires": translate_facts(requires), "effects": translate_facts(effects)})
    return circuit


def verify_route(game, route, method):
    state = initial_state()
    for action_id in route:
        state = perform_action(game, state, action_id)
    if escape_method(state) != method:
        raise ValueError(f"적용 후 탈출 경로를 다시 검증할 수 없습니다. {method}")


def adapt_workshop_bay(archive_raw, sample_raw):
    archive = json.loads(archive_raw)
    if not isinstance(archive, dict) or archive.get("source") != "gemini":
        raise ValueError("보관된 Gemini 생성본의 출처를 확인할 수 없습니다.")
    model = archive.get("model")
    if not isinstance(model, str) or not model.strip():
        raise ValueError("보관된 Gemini 생성본의 출처를 확인할 수 없습니다.")
    validate_archive(archive["game"])
    circuit = translate_circuit(archive["game"])

    sample = json.loads(sample_raw)
    sample_routes = validate_workshop(sample)["routes"]
    game = {
        "observations": {**sample["observations"], **OBSERVATIONS},
        "actions": [action for action in sample["actions"] if action["id"] != "lock_electrical"] + circuit,
    }
    validation = validate_workshop(game)
    for method, route in sample_routes.items():
        verify_route(game, route, method)
    direct_route = ["open_locker", "take_wrench", "balance_valve", "take_battery", "take_cable",
                    "connect_battery", "bridge_panel_wiring", "unlock_electrical", "escape_electrical"]
    verify_route(game, direct_route, "electrical")
    undo_circuit = ["unbridge_panel_wiring", "disconnect_battery", "connect_battery", "bridge_panel_wiring"]
    verify_route(game, direct_route[:-2] + undo_circuit + direct_route[-2:], "electrical")

    return {
        "source": "gemini_adapted", "model": model, "game": game,
        "origin_sha256": sha256(archive_raw).hexdigest(),
        "origin_actions": [action["id"] for action in circuit],
    }, validation


def main():
    try:
        data, validation = adapt_workshop_bay(ORIGIN.read_bytes(), SAMPLE.read_bytes())
        raw = json_bytes(data)
        try:
            publish_file(PUBLICATION, raw, create_only=True)
        except FileExistsError:
            if PUBLICATION.read_bytes() != raw:
                raise ValueError("이미 게시한 복구본과 내용이 달라 저장하지 않았습니다.")
    except (OSError, ValueError, KeyError) as error:
        raise SystemExit(str(error)) from error
    print(f"Published verified archive adaptation at {PUBLICATION.name}.")
    print(f"Reachable states: {validation['reachable_states']}; network requests: 0")


if __name__ == "__main__":
    main()

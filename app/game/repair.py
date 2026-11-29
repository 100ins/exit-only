"""Local, deterministic edits to a generated draft. The caller must validate and play it."""

from itertools import permutations
import re
import unicodedata


VISUAL_DEFAULTS = {
    "background": "#101614", "accent": "#d5b57a", "lighting": "soft", "motif": "sonar",
}


def _note(changes, path, reason):
    changes.append({"path": path, "reason": reason})


def _drop_extras(obj, allowed, prefix, changes):
    for field in sorted(obj.keys() - set(allowed)):
        del obj[field]
        _note(changes, f"{prefix}{field}", "게임이 사용하지 않거나 서버가 생성하는 항목을 제거했습니다.")


def _repair_visual(draft, changes):
    visual = draft.get("visual")
    if not isinstance(visual, dict):
        draft["visual"] = VISUAL_DEFAULTS.copy()
        _note(changes, "visual", "사용할 수 있는 화면 설정이 없어 로컬 기본 색상과 효과를 적용했습니다.")
        return
    _drop_extras(visual, VISUAL_DEFAULTS, "visual.", changes)
    for field in ("background", "accent"):
        original = visual.get(field)
        if isinstance(original, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", original):
            continue
        color = original.strip() if isinstance(original, str) else ""
        match = re.fullmatch(r"#?([0-9a-fA-F]{3}|[0-9a-fA-F]{6})", color)
        if match:
            hex_digits = match[1]
            if len(hex_digits) == 3:
                hex_digits = "".join(char * 2 for char in hex_digits)
            visual[field] = "#" + hex_digits
            _note(changes, "visual." + field, "같은 색을 여섯 자리 HEX 표기로 고쳤습니다.")
        else:
            visual[field] = VISUAL_DEFAULTS[field]
            _note(changes, "visual." + field, "원래 색을 확인할 수 없어 이 항목에 로컬 기본 색상을 적용했습니다.")
    for field, choices in (("lighting", ("dim", "soft", "alert")),
                           ("motif", ("sonar", "stars", "stone", "waves"))):
        value = visual.get(field)
        if value in choices:
            continue
        if isinstance(value, str) and value.strip().lower() in choices:
            visual[field] = value.strip().lower()
            _note(changes, "visual." + field, "화면 효과 이름의 공백과 대소문자를 맞췄습니다.")
        else:
            visual[field] = VISUAL_DEFAULTS[field]
            _note(changes, "visual." + field, "원래 효과를 표시할 수 없어 이 항목에 로컬 기본 효과를 적용했습니다.")


def _repair_rooms(rooms, changes):
    if not isinstance(rooms, list) or len(rooms) != 2 or not all(isinstance(room, dict) for room in rooms):
        return
    for index, room in enumerate(rooms):
        prefix = f"rooms.{index}."
        _drop_extras(room, ("role", "name", "description", "station", "clue"), prefix, changes)
        role = room.get("role")
        if isinstance(role, str) and role not in ("A", "B") and role.strip().upper() in ("A", "B"):
            room["role"] = role.strip().upper()
            _note(changes, prefix + "role", "역할 이름의 표기를 맞췄습니다.")
    for index, room in enumerate(rooms):
        other = rooms[1 - index].get("role")
        if room.get("role") not in ("A", "B") and other in ("A", "B"):
            room["role"] = "B" if other == "A" else "A"
            _note(changes, f"rooms.{index}.role", "다른 방의 역할을 확인해 남은 역할을 배정했습니다.")
    if [room.get("role") for room in rooms] == ["B", "A"]:
        rooms.reverse()
        _note(changes, "rooms", "역할별 내용을 보존하고 방의 배열을 A, B 순서로 정리했습니다.")


def _symbol(value):
    if isinstance(value, str) and len(value) <= 32 and value.strip():
        return unicodedata.normalize("NFKC", value).strip().casefold()
    return None


def _digit(value):
    if type(value) is int and 0 <= value <= 9:
        return str(value)
    if isinstance(value, str):
        value = unicodedata.normalize("NFKC", value).strip()
        if re.fullmatch("[0-9]", value):
            return value
    return None


def _table(key, sequence):
    """Complete the table's labels from the other record when there is sufficient evidence."""
    if not isinstance(key, list) or len(key) > 3 or not all(isinstance(row, dict) for row in key):
        return None
    rows = [row.copy() for row in key]
    labels = [_symbol(row.get("symbol")) for row in rows]
    if len(rows) == 3 and all(labels) and len(set(labels)) == 3:
        return rows
    observed = [_symbol(value) for value in sequence]
    if len(observed) != 3 or not all(observed) or len(set(observed)) != 3:
        return None
    present = [label for label in labels if label is not None]
    if len(set(present)) != len(present) or not set(present) <= set(observed):
        return None
    missing = [value for value in sequence if _symbol(value) not in present]
    if None in labels:
        if len(missing) != 1:
            return None
        rows[labels.index(None)]["symbol"] = missing.pop()
    rows.extend({"symbol": value} for value in missing)
    return rows


def _sequence_choices(sequence, labels):
    """Respect known positions; allow alternative order for a complete but trivial code."""
    all_orders = list(permutations(labels))
    if not sequence:
        return [order for order in all_orders if order != labels]
    matched = []
    for value in sequence:
        if value in labels:
            matched.append(value)
            continue
        name = _symbol(value)
        matches = [label for label in labels if name and _symbol(label).replace(" ", "") == name.replace(" ", "")]
        matched.append(matches[0] if len(matches) == 1 else None)
    known = {value for value in matched if value is not None}
    if len(sequence) == 3 and len(known) == 3:
        return sorted(all_orders, key=lambda order: sum(a != b for a, b in zip(order, matched)))
    if len(sequence) - len(known) > 1:
        return []
    # Any singly observed valid symbol must keep its position. For a repeat,
    # preserve its first occurrence where the numeric puzzle permits it.
    return [order for order in sorted(all_orders, key=lambda order: [a != b for a, b in zip(order, matched)])
            if all(value is None or matched.count(value) > 1 or order[i] == value
                   for i, value in enumerate(matched))]


def _repair_puzzle(puzzle, changes):
    if not isinstance(puzzle, dict):
        return
    _drop_extras(puzzle, ("name", "key", "sequence"), "puzzle.", changes)
    sequence = puzzle.get("sequence")
    if sequence is None:
        sequence = []
    if not isinstance(sequence, list) or len(sequence) > 3:
        return
    key = puzzle.get("key")
    if key is None:
        key = []
    if isinstance(key, list):
        for index, row in enumerate(key):
            if isinstance(row, dict):
                _drop_extras(row, ("symbol", "digit"), f"puzzle.key.{index}.", changes)
    rows = _table(key, sequence)
    if rows is None:
        return
    labels = tuple(row["symbol"] for row in rows)
    digits = tuple(_digit(row.get("digit")) for row in rows)
    if not sequence and (None in digits or len(set(digits)) != 3):
        return
    orders = _sequence_choices(sequence, labels)
    if not orders:
        return
    # When the table is incomplete, the intact observation is the source of order.
    observed = [_symbol(value) for value in sequence]
    if (None in digits or len(set(digits)) < 3) and len(set(observed)) == 3 and all(observed):
        orders = orders[:1]
    # Prefer existing digit assignments, then the closest observed order.
    # The first repeated digit is kept on a tie. A code has exactly three digits.
    assignments = sorted(permutations("0123456789", 3), key=lambda values: (
        sum(old is not None and old != new for old, new in zip(digits, values)),
        tuple(old is not None and old != new for old, new in zip(digits, values)),
    ))
    best = None
    best_rank = None
    for order_index, order in enumerate(orders):
        positions = [labels.index(label) for label in order]
        for values in assignments:
            first, middle, last = (values[index] for index in positions)
            if first < middle < last or first > middle > last:
                continue
            edits = sum(old is not None and old != new for old, new in zip(digits, values))
            rank = edits, order_index
            if best_rank is None or rank < best_rank:
                best_rank, best = rank, (order, values)
            break
        if best_rank[0] == 0:
            break
    order, values = best
    for index, (row, value) in enumerate(zip(rows, values)):
        path = f"puzzle.key.{index}"
        if index >= len(key):
            _note(changes, path, "관측 기록에 있는 기호에 새 식별 숫자를 배정했습니다.")
        else:
            if key[index].get("symbol") != row["symbol"]:
                _note(changes, path + ".symbol", "두 기록을 대조해 비어 있던 기호를 찾았습니다.")
            if row.get("digit") != value:
                reason = ("같은 숫자를 한 자리 문자열로 고쳤습니다." if digits[index] == value
                          else "구별할 수 있는 퍼즐이 되도록 이 기호의 식별 숫자를 새로 배정했습니다.")
                _note(changes, path + ".digit", reason)
        row["digit"] = value
    if list(order) == list(labels):
        rows[1], rows[2] = rows[2], rows[1]
        _note(changes, "puzzle.key", "기호와 숫자의 짝을 보존하고 표의 표시 순서를 관측 기록과 구분했습니다.")
    puzzle["key"] = rows
    for index, value in enumerate(order):
        if index >= len(sequence):
            _note(changes, f"puzzle.sequence.{index}", "해독표의 기호를 사용해 새 관측 순서를 배정했습니다.")
        elif sequence[index] != value:
            _note(changes, f"puzzle.sequence.{index}", "해독표와 대조해 잘못된 관측 기호나 순서를 고쳤습니다.")
    puzzle["sequence"] = list(order)


def repair_structure(draft, changes):
    """Edit the caller's working copy, adding field paths in edit order to changes."""
    if not isinstance(draft, dict):
        return
    _drop_extras(draft, ("title", "briefing", "objective", "ending", "visual", "rooms", "puzzle"), "", changes)
    _repair_visual(draft, changes)
    _repair_rooms(draft.get("rooms"), changes)
    _repair_puzzle(draft.get("puzzle"), changes)

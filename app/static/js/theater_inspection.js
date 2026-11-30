function mountTheaterInspection(campaign) {
  const inspection = campaign.querySelector('[data-theater-inspection]');
  if (!inspection) return;

  const form = inspection.querySelector('[data-inspection-form]');
  const submit = form.querySelector('[data-inspection-submit]');
  const status = form.querySelector('[data-inspection-status]');
  const valueField = form.elements.namedItem('value');
  const locked = inspection.dataset.inspectionLocked === 'true';
  const saved = JSON.parse(inspection.dataset.inspectionDraft || '[]');
  const draft = Array.isArray(saved) ? saved : [];

  function update(message, value) {
    if (locked) {
      message = '수첩에 표시된 기록을 모두 복원하면 장치 설정을 확인할 수 있어요.';
      value = null;
    }
    if (status.textContent !== message) status.textContent = message;
    submit.disabled = value === null;
    valueField.value = value === null ? '' : JSON.stringify(value);
  }

  function mountOptics() {
    const {mask, film, pattern} = JSON.parse(form.querySelector('[data-optics-layout]').textContent);
    const shift = form.querySelector('[data-optics-shift]');
    const steps = [...form.querySelectorAll('[data-optics-step]')];
    const positionLabel = form.querySelector('[data-optics-position]');
    const turn = form.querySelector('[data-optics-turn]');
    const output = form.querySelector('[data-optics-output]');
    const direction = form.querySelector('[data-optics-direction]');
    const cells = [...output.querySelectorAll('[data-optics-cell]')];
    let turns = draft[1] ?? 0;
    let drag = null;
    shift.value = draft[0] ?? 0;

    function render() {
      const position = shift.valueAsNumber;
      const positionText = ['왼쪽', '가운데', '오른쪽'][position];
      positionLabel.value = positionText;
      shift.setAttribute('aria-valuetext', positionText);
      steps.forEach(button => {
        const next = position + Number(button.dataset.opticsStep);
        button.disabled = next < Number(shift.min) || next > Number(shift.max);
      });
      const lit = film.map(([row, col]) => {
        for (let step = 0; step < turns; step++) [row, col] = [col, 2 - row];
        return (row + 1) * 5 + col + position;
      }).filter(cell => mask.includes(cell));
      cells.forEach((cell, index) => { cell.dataset.lit = String(lit.includes(index)); });
      const coordinates = lit.map(cell => Math.floor(cell / 5) + 1 + '행 ' + (cell % 5 + 1) + '열');
      output.setAttribute('aria-label', '필름 투사면, ' + (coordinates.join(', ') || '켜진 칸 없음'));
      direction.value = (turns * 90) + '°';
      const matches = lit.length === pattern.length && pattern.every(cell => lit.includes(cell));
      update(matches ? '검수 카드와 빛무늬가 겹쳐요.' : '투사면과 검수 카드에서 같은 칸에 빛이 들어오는지 보세요.',
        [position, turns]);
    }

    shift.addEventListener('input', render);
    steps.forEach(button => button.addEventListener('click', () => {
      shift.stepUp(Number(button.dataset.opticsStep));
      render();
    }));
    turn.addEventListener('click', () => { turns = (turns + 1) % 4; render(); });
    output.addEventListener('pointerdown', event => {
      if (!event.isPrimary || event.button !== 0) return;
      drag = {x: event.clientX, shift: shift.valueAsNumber, cellWidth: output.clientWidth / 5};
      output.setPointerCapture(event.pointerId);
    });
    output.addEventListener('pointermove', event => {
      if (!drag || !event.isPrimary) return;
      const position = drag.shift + Math.round((event.clientX - drag.x) / drag.cellWidth);
      const next = Math.max(0, Math.min(2, position));
      if (shift.valueAsNumber === next) return;
      shift.value = next;
      render();
    });
    output.addEventListener('lostpointercapture', () => { drag = null; });
    render();
  }

  function mountAlign() {
    const pieces = [...form.querySelectorAll('[data-inspection-piece]')];
    const slots = [...form.querySelectorAll('[data-inspection-slot]')];
    const placements = slots.map(() => null);
    let selected = null;
    let dragged = null;

    if (draft.length === slots.length && new Set(draft).size === slots.length &&
        draft.every(piece => Number.isInteger(piece) && piece >= 0 && piece < pieces.length)) {
      placements.splice(0, placements.length, ...draft);
    }

    function render() {
      pieces.forEach((piece, index) => {
        piece.setAttribute('aria-pressed', String(index === selected));
        piece.dataset.placed = String(placements.includes(index));
      });

      slots.forEach((slot, index) => {
        const piece = placements[index];
        slot.dataset.filled = String(piece !== null);
        if (piece === null) {
          const number = document.createElement('span');
          number.setAttribute('aria-hidden', 'true');
          number.textContent = String(index + 1);
          slot.replaceChildren(number);
          slot.setAttribute('aria-label', `${index + 1}번 자리, 비어 있음`);
        } else {
          slot.replaceChildren(...Array.from(pieces[piece].children, child => child.cloneNode(true)));
          slot.setAttribute('aria-label', `${index + 1}번 자리, ${pieces[piece].getAttribute('aria-label')}`);
        }
      });

      const ready = placements.every(piece => piece !== null);
      const note = selected !== null ? '선택한 조각을 놓을 자리를 누르세요.' :
        ready ? '양쪽 끝과 맞닿은 가장자리의 표식을 확인하세요.' :
          '조각을 끌어 놓거나, 조각을 선택한 뒤 자리를 누르세요.';
      update(note, ready ? placements : null);
    }

    function place(piece, at) {
      const previous = placements.indexOf(piece);
      if (previous !== -1) placements[previous] = placements[at];
      placements[at] = piece;
      selected = null;
      render();
    }

    pieces.forEach((piece, index) => {
      piece.addEventListener('click', () => {
        selected = selected === index ? null : index;
        render();
      });
      piece.addEventListener('dragstart', event => {
        if (!event.dataTransfer) return;
        dragged = index;
        event.dataTransfer.effectAllowed = 'move';
        event.dataTransfer.setData('text/plain', String(index));
      });
      piece.addEventListener('dragend', () => {
        dragged = null;
        slots.forEach(slot => { delete slot.dataset.dragOver; });
      });
    });

    slots.forEach((slot, index) => {
      slot.addEventListener('click', () => {
        if (selected !== null) {
          place(selected, index);
        } else if (placements[index] !== null) {
          placements[index] = null;
          render();
        }
      });
      slot.addEventListener('dragover', event => {
        if (dragged === null) return;
        event.preventDefault();
        slot.dataset.dragOver = 'true';
      });
      slot.addEventListener('dragleave', () => { delete slot.dataset.dragOver; });
      slot.addEventListener('drop', event => {
        if (dragged === null) return;
        event.preventDefault();
        delete slot.dataset.dragOver;
        place(dragged, index);
        dragged = null;
      });
    });

    render();
  }

  function mountWeights() {
    const balance = form.querySelector('[data-theater-balance]');
    const weights = [...balance.querySelectorAll('[data-balance-weight]')];
    const displays = [...balance.querySelectorAll('[data-balance-mass]')];
    const arms = balance.dataset.balanceArms.split(',').map(Number);

    function render() {
      const loads = [0, 0];
      const positions = weights.map(weight => {
        const side = Number(weight.value);
        if (side) loads[side - 1] += Number(weight.dataset.balanceWeight);
        weight.closest('label').dataset.weightPlace = weight.value;
        return side;
      });
      displays.forEach((display, index) => { display.textContent = loads[index] + 'kg'; });
      const difference = loads[1] * arms[1] - loads[0] * arms[0];
      balance.style.setProperty('--balance-tilt', Math.max(-11, Math.min(11, difference)) + 'deg');
      const message = difference > 0 ? '무대 쪽으로 기울었어요.' :
        difference < 0 ? '객석 쪽으로 기울었어요.' : '발판이 수평이에요. 추 장착 조건을 확인하세요.';
      update(message, positions);
    }

    weights.forEach((weight, index) => {
      weight.value = draft[index] ?? 0;
      weight.addEventListener('change', render);
    });
    render();
  }

  const mount = { optics: mountOptics, align: mountAlign, weights: mountWeights };
  mount[inspection.dataset.inspectionKind]?.();

  form.addEventListener('submit', event => {
    if (submit.disabled || !valueField.value) event.preventDefault();
  });
}

document.addEventListener('theater:mount', ({detail: {campaign}}) => mountTheaterInspection(campaign));

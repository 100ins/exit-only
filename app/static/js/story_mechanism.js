function mountStoryMechanism(campaign, signal) {
  const panel = campaign?.querySelector('[data-story-mechanism]');
  if (!panel) return;

  const settings = JSON.parse(panel.querySelector('[data-mechanism-settings]').textContent);
  const form = panel.querySelector('[data-mechanism-form]');
  const submit = form.querySelector('[data-mechanism-submit]');
  const status = form.querySelector('[data-mechanism-status]');
  const reset = form.querySelector('[data-mechanism-reset]');
  const assistantDraft = campaign.querySelector('[data-theater-assistant-form] [name=draft]');

  function shareDraft(draft) {
    if (assistantDraft) assistantDraft.value = JSON.stringify(draft);
  }

  function update(message, value) {
    if (status.textContent !== message) status.textContent = message;
    submit.disabled = value === null;
    form.elements.namedItem('value').value = value === null ? '' : JSON.stringify(value);
    form.dataset.ready = String(value !== null);
  }

  form.addEventListener('submit', (event) => {
    if (submit.disabled) event.preventDefault();
  });

  function mountPatch() {
    const board = form.querySelector('[data-patch-board]');
    const canvas = board.querySelector('[data-cable-canvas]');
    const context = canvas.getContext('2d');
    const plugs = [...board.querySelectorAll('[data-cable]')];
    const sockets = [...board.querySelectorAll('[data-socket]')];
    const empty = sockets.map(() => null);
    const palette = ['#f98186', '#8ac8ff', '#f2c16b', '#dfc2ff', '#7cd8ac', '#e4edf3'];
    const namedColors = [
      [/붉|적색|빨간|red/i, '#f98186'],
      [/파란|푸른|청색|blue/i, '#8ac8ff'],
      [/노란|황색|yellow/i, '#f2c16b'],
      [/백색|흰|white/i, '#e4edf3'],
      [/녹색|초록|green/i, '#7cd8ac'],
      [/보라|purple/i, '#dfc2ff'],
    ];
    const colors = settings.options.map((name, index) => {
      const match = namedColors.find(([pattern]) => pattern.test(name));
      return match ? match[1] : palette[index % palette.length];
    });
    const startTips = plugs.map((plug) => plug.querySelector('.story-plug-tip'));
    const finishTips = sockets.map((socket) => socket.querySelector('.story-socket-tip'));
    let wiring = settings.draft?.length === sockets.length ? [...settings.draft] : empty.slice();
    let selected = null;
    let drag = null;
    let suppressClick = false;

    function center(element, bounds) {
      const rect = element.getBoundingClientRect();
      return { x: rect.left + rect.width / 2 - bounds.left, y: rect.top + rect.height / 2 - bounds.top };
    }

    function draw() {
      if (!context) return;
      const bounds = canvas.getBoundingClientRect();
      const scale = window.devicePixelRatio || 1;
      const pixelWidth = Math.round(bounds.width * scale);
      const pixelHeight = Math.round(bounds.height * scale);
      if (canvas.width !== pixelWidth || canvas.height !== pixelHeight) {
        canvas.width = pixelWidth;
        canvas.height = pixelHeight;
      }
      context.setTransform(scale, 0, 0, scale, 0, 0);
      context.clearRect(0, 0, bounds.width, bounds.height);
      context.lineCap = 'round';

      function cord(cable, finish, preview = false) {
        const start = center(startTips[cable], bounds);
        const bend = Math.max(18, (finish.y - start.y) * .55);
        context.beginPath();
        context.moveTo(start.x, start.y);
        context.bezierCurveTo(start.x, start.y + bend, finish.x, finish.y - bend, finish.x, finish.y);
        context.strokeStyle = '#080b0d';
        context.lineWidth = 9;
        context.stroke();
        context.strokeStyle = colors[cable];
        context.globalAlpha = preview ? .82 : 1;
        context.lineWidth = 5;
        context.stroke();
        context.strokeStyle = '#fff';
        context.globalAlpha = .24;
        context.lineWidth = 1;
        context.stroke();
        context.globalAlpha = 1;
      }

      wiring.forEach((cable, index) => {
        if (cable !== null && !(drag?.active && cable === drag.cable)) cord(cable, center(finishTips[index], bounds));
      });
      if (drag?.active) {
        const target = sockets.findIndex((socket) => socket.dataset.drop === 'true');
        const finish = target >= 0 ? center(finishTips[target], bounds) : {
          x: drag.x - bounds.left,
          y: drag.y - bounds.top,
        };
        cord(drag.cable, finish, true);
      }
    }

    function render() {
      const filled = wiring.filter((cable) => cable !== null).length;
      plugs.forEach((plug, index) => {
        plug.setAttribute('aria-pressed', String(index === selected));
        plug.dataset.connected = String(wiring.includes(index));
        plug.style.setProperty('--wire', colors[index]);
      });
      sockets.forEach((socket, index) => {
        const cable = wiring[index];
        const wire = cable === null ? '' : settings.options[cable];
        socket.dataset.connected = String(cable !== null);
        socket.dataset.accepting = String(selected !== null);
        socket.style.setProperty('--wire', cable === null ? '#748389' : colors[cable]);
        const label = socket.querySelector('[data-socket-wire]');
        if (label) label.textContent = wire || '미연결';
        socket.setAttribute('aria-label', (index + 1) + '번 단자, ' + (wire ? wire + ' 연결됨' : '미연결'));
      });
      const message = selected !== null
        ? settings.options[selected] + ' 선택됨. 연결할 단자를 지정하세요.'
        : filled === sockets.length
          ? '모든 단자가 연결됐습니다. 신호를 전송하세요.'
          : sockets.length + '개 단자 중 ' + filled + '개 연결됨';
      update(message, filled === sockets.length && selected === null ? wiring : null);
      shareDraft(wiring);
      draw();
    }

    function connect(cable, target) {
      wiring = wiring.map((current) => current === cable ? null : current);
      wiring[target] = cable;
      selected = null;
      render();
    }

    plugs.forEach((plug, cable) => {
      plug.addEventListener('click', (event) => {
        if (suppressClick && event.detail > 0) return;
        selected = selected === cable ? null : cable;
        render();
      });
      plug.addEventListener('pointerdown', (event) => {
        if (!event.isPrimary || event.button !== 0) return;
        drag = { cable, id: event.pointerId, x: event.clientX, y: event.clientY, active: false };
      });
    });

    function socketAt(event) {
      const socket = document.elementFromPoint(event.clientX, event.clientY)?.closest('[data-socket]');
      return sockets.indexOf(socket);
    }

    board.addEventListener('pointermove', (event) => {
      if (!drag || drag.id !== event.pointerId) return;
      if (!drag.active) {
        if (Math.hypot(event.clientX - drag.x, event.clientY - drag.y) < 7) return;
        drag.active = true;
        plugs[drag.cable].setPointerCapture(event.pointerId);
      }
      drag.x = event.clientX;
      drag.y = event.clientY;
      const target = socketAt(event);
      sockets.forEach((socket, index) => { socket.dataset.drop = String(index === target); });
      draw();
    });

    function endDrag(event) {
      if (!drag || drag.id !== event.pointerId) return;
      const { active, cable } = drag;
      drag = null;
      if (!active) return;
      suppressClick = true;
      setTimeout(() => { suppressClick = false; }, 0);
      sockets.forEach((socket) => { delete socket.dataset.drop; });
      const target = event.type === 'pointerup' ? socketAt(event) : -1;
      if (target >= 0) {
        connect(cable, target);
      } else {
        render();
      }
    }
    window.addEventListener('pointerup', endDrag, {signal});
    window.addEventListener('pointercancel', endDrag, {signal});
    sockets.forEach((socket, index) => {
      socket.addEventListener('click', () => {
        if (suppressClick) return;
        if (selected !== null) {
          connect(selected, index);
        } else if (wiring[index] !== null) {
          wiring[index] = null;
          render();
        }
      });
    });
    reset.addEventListener('click', () => {
      selected = null;
      wiring = empty.slice();
      render();
    });
    panel.addEventListener('keydown', (event) => {
      if (event.key === 'Escape' && selected !== null) {
        selected = null;
        render();
      }
    });
    if (typeof ResizeObserver !== 'undefined') {
      const observer = new ResizeObserver(draw);
      observer.observe(board);
      signal?.addEventListener('abort', () => observer.disconnect(), {once: true});
    } else {
      window.addEventListener('resize', draw, {signal});
    }
    render();
  }

  function mountCircuit() {
    const board = form.querySelector('[data-circuit-grid]');
    const { width, height, tiles, inlet, targets, options, output_count: outputCount = 1 } = settings;
    const initial = tiles.map((tile) => tile.turns);
    let turns = settings.draft?.length === tiles.length ? [...settings.draft] : initial.slice();
    const sides = ['N', 'E', 'S', 'W'];
    const directionLabels = { N: '위', E: '오른쪽', S: '아래', W: '왼쪽' };
    const deltas = { N: [0, -1], E: [1, 0], S: [0, 1], W: [-1, 0] };
    board.style.setProperty('--columns', width);
    board.style.setProperty('--rows', height);

    function place(el, index, column) {
      el.style.gridColumn = String(column);
      el.style.gridRow = String(Math.floor(index / width) + 1);
      board.append(el);
      return el;
    }

    function terminal(index, column, label, cssClass) {
      const element = document.createElement('div');
      element.className = 'story-terminal ' + cssClass;
      element.textContent = label;
      element.setAttribute('role', 'img');
      element.setAttribute('aria-label', label);
      return place(element, index, column);
    }

    terminal(inlet.index, 1, '전원', 'story-terminal-inlet');
    const outputs = targets.map((target) =>
      terminal(target.index, width + 2, options[target.option], 'story-terminal-output'));

    const cells = tiles.map((tile, index) => {
      const element = document.createElement(tile.fixed ? 'div' : 'button');
      element.className = 'story-circuit-cell';
      element.dataset.circuitTile = String(index);
      element.dataset.fixed = String(tile.fixed);
      element.dataset.empty = String(!tile.ports.length);
      if (tile.fixed && tile.ports.length) element.setAttribute('role', 'img');
      if (tile.fixed && !tile.ports.length) element.setAttribute('aria-hidden', 'true');
      if (!tile.fixed) {
        element.type = 'button';
        element.addEventListener('click', () => {
          turns[index] = (turns[index] + 1) % 4;
          render();
        });
      }
      const tracks = Object.fromEntries(sides.map((side) => {
        const track = document.createElement('span');
        track.className = 'story-circuit-track';
        track.dataset.port = side;
        track.setAttribute('aria-hidden', 'true');
        element.append(track);
        return [side, track];
      }));
      if (tile.ports.length) {
        const join = document.createElement('span');
        join.className = 'story-circuit-joint';
        join.setAttribute('aria-hidden', 'true');
        element.append(join);
      }
      place(element, index, index % width + 2);
      return { element, tracks };
    });

    function render() {
      const ports = tiles.map((tile, index) => new Set(tile.ports.map((side) =>
        sides[(sides.indexOf(side) + turns[index]) % sides.length])));
      const powered = new Set();
      const pending = ports[inlet.index].has(inlet.side) ? [inlet.index] : [];
      while (pending.length) {
        const index = pending.pop();
        if (powered.has(index)) continue;
        powered.add(index);
        const x = index % width;
        const y = Math.floor(index / width);
        for (const side of ports[index]) {
          const [dx, dy] = deltas[side];
          if (x + dx < 0 || y + dy < 0 || x + dx >= width || y + dy >= height) continue;
          const next = index + dx + dy * width;
          if (ports[next].has(sides[(sides.indexOf(side) + 2) % 4])) pending.push(next);
        }
      }

      cells.forEach(({ element, tracks }, index) => {
        for (const side of sides) tracks[side].hidden = !ports[index].has(side);
        element.dataset.powered = String(powered.has(index));
        if (ports[index].size) {
          const label = (Math.floor(index / width) + 1) + '행 ' + (index % width + 1) + '열, ' +
            [...ports[index]].map((side) => directionLabels[side]).join(' · ') +
            (tiles[index].fixed ? ', 고정' : ', 회전 ' + turns[index] * 90 + '도');
          element.setAttribute('aria-label', label);
        }
      });

      const reached = targets.filter((target, index) => {
        const active = powered.has(target.index) && ports[target.index].has(target.side);
        outputs[index].dataset.powered = String(active);
        outputs[index].setAttribute('aria-label', options[target.option] + (active ? ', 연결됨' : ', 연결 안 됨'));
        return active;
      });
      if (outputCount > 1) {
        const message = reached.length > outputCount
          ? outputCount + '개 출력만 연결하세요.'
          : '출력 ' + reached.length + ' / ' + outputCount + '개 연결됨';
        update(message, reached.length === outputCount ? turns : null);
      } else if (reached.length === 1) {
        update(options[reached[0].option] + ' 출력에 연결됨', turns);
      } else {
        update(reached.length ? '한 개의 출력만 연결하세요.' : '전원이 출력에 닿지 않았습니다.', null);
      }
      shareDraft(turns);
    }

    reset.addEventListener('click', () => {
      turns = initial.slice();
      render();
    });
    render();
  }

  function mountLatch() {
    const board = form.querySelector('[data-latch-board]');
    const [safety, lock] = board.querySelectorAll('[data-latch-handle]');
    const [safetyOutput, lockOutput] = board.querySelectorAll('[data-latch-output]');
    const winch = board.querySelector('[data-shutter-winch]');
    const liftGauge = board.querySelector('[data-shutter-progress]');
    let lift = 0;
    let hold;

    function stopWinding() {
      window.clearInterval(hold);
    }

    function wind() {
      if (winch.disabled) return;
      lift = Math.min(100, lift + 20);
      render();
    }

    function render() {
      const safetyPosition = safety.valueAsNumber;
      lock.disabled = safetyPosition !== 100;
      if (lock.disabled) lock.value = '0';
      const lockPosition = lock.valueAsNumber;
      const unlocked = lockPosition === 100;
      if (winch) {
        if (!unlocked) lift = 0;
        winch.disabled = !unlocked || lift === 100;
        if (winch.disabled) stopWinding();
        liftGauge.value = lift;
        board.style.setProperty('--winch-turn', lift * 7.2 + 'deg');
        campaign.style.setProperty('--theater-shutter-open', lift / 100);
      }
      const ready = unlocked && (!winch || lift === 100);
      safetyOutput.textContent = safetyPosition === 100 ? '해제' : safetyPosition ? '이동 중' : '잠김';
      lockOutput.textContent = unlocked ? '해제' : lock.disabled ? '대기' : lockPosition ? '이동 중' : '조작 가능';
      safety.setAttribute('aria-valuetext', safetyPosition + '%, ' + safetyOutput.textContent);
      lock.setAttribute('aria-valuetext', lockPosition + '%, ' + lockOutput.textContent);
      board.style.setProperty('--safety', safetyPosition / 100);
      board.style.setProperty('--lock', lockPosition / 100);
      board.dataset.open = String(ready);
      update(ready ? '통로 확보. 출구로 나갈 수 있습니다.' : lock.disabled
        ? '안전 레버가 걸려 있습니다.' : unlocked
          ? `셔터 ${lift}% · 권양기를 누르고 있거나 여러 번 눌러 감으세요.` : '잠금 레버를 끝까지 밀어 주세요.',
      ready ? (winch ? [100, 100, lift] : [100, 100]) : null);
    }

    safety.addEventListener('input', render);
    lock.addEventListener('input', render);
    if (winch) {
      signal?.addEventListener('abort', stopWinding, {once: true});
      winch.addEventListener('click', wind);
      winch.addEventListener('pointerdown', (event) => {
        if (event.button !== 0 || winch.disabled) return;
        winch.setPointerCapture(event.pointerId);
        stopWinding();
        hold = window.setInterval(wind, 200);
      });
      for (const event of ['pointerup', 'pointercancel', 'lostpointercapture', 'blur']) {
        winch.addEventListener(event, stopWinding);
      }
    }
    render();
  }

  const mount = { patch: mountPatch, circuit: mountCircuit, latch: mountLatch };
  mount[settings.kind]();
}

document.addEventListener('theater:mount', ({detail: {campaign, signal}}) => mountStoryMechanism(campaign, signal));
const storyMechanismCampaign = document.querySelector('[data-solo-campaign]:not(.solo-campaign-theater)');
mountStoryMechanism(storyMechanismCampaign);

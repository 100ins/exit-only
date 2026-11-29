(() => {
  const bay = document.getElementById("bay");
  if (!bay) return;

  const field = (name) => document.getElementById(`bay-${name}`);
  const scene = field("scene");
  const hotspots = field("hotspots");
  const inventory = field("inventory");
  const actions = field("actions");
  const reset = field("reset");
  const sound = field("sound");
  const targetIds = ["locker", "log", "valve", "pump", "relay", "console", "lever", "rail", "hatch"];
  const stateLabels = {
    closed: "닫힘", open: "열림", idle: "복귀 위치", held: "당겨짐", secured: "고정됨",
    unequal: "압력차 감지", equal: "압력 평형", offline: "전원 차단", online: "전원 복구",
    off: "정지", running: "가동 중", locked: "잠김", mechanical: "수동 잠금 해제",
    electrical: "전기 잠금 해제", stowed: "보관 중", carried: "소지 중",
  };
  const sourceLabels = { gemini: "Gemini 설계", gemini_adapted: "이전 Gemini 설계 적용", sample: "로컬 설계" };

  let view = JSON.parse(field("initial").textContent);
  let selected = null;
  let equipped = null;
  let pending = false;
  let audio;
  let drag = null;
  let skipInventoryClick = false;

  function setStatus(message = "", error = false) {
    const status = field("status");
    status.textContent = message;
    status.classList.toggle("is-error", error);
  }

  function styleReadout(name, value, complete) {
    const display = field(name);
    display.textContent = stateLabels[value];
    display.dataset.active = String(complete);
  }

  function renderScene() {
    const state = view.state;
    for (const [key, value] of Object.entries(state)) scene.dataset[key] = value;
    styleReadout("pressure", state.pressure, state.pressure === "equal");
    styleReadout("power", state.console, state.console === "online");
    styleReadout("hatch", state.hatch, state.hatch !== "locked");
  }

  function affordance(target, tool = equipped) {
    return view.actions.filter((action) => action.object === target && action.tool === tool);
  }

  function updateSelection() {
    for (const target of hotspots.children) {
      const id = target.dataset.object;
      target.setAttribute("aria-pressed", String(id === selected));
      target.dataset.affordance = String(equipped !== null && affordance(id).length > 0);
    }
    for (const slot of inventory.children) {
      slot.setAttribute("aria-pressed", String(slot.dataset.tool === equipped));
    }
    field("inventory-hint").textContent = equipped
      ? `${view.objects[equipped].label} · 사용할 장치를 고르세요.`
      : "장비를 골라 장치에 사용하세요. 끌어다 놓아도 됩니다.";
  }

  function renderInventory() {
    if (equipped && view.state[equipped] !== "carried") equipped = null;
    const visibleTools = view.tools.filter((id) => view.state[id] !== "stowed");
    inventory.replaceChildren();
    if (!visibleTools.length) {
      const empty = document.createElement("p");
      empty.className = "bay-inventory-empty";
      empty.textContent = "장비함에서 쓸 만한 도구를 찾아보세요.";
      inventory.append(empty);
    }

    for (const id of visibleTools) {
      const slot = document.createElement("button");
      const name = document.createElement("strong");
      const status = document.createElement("small");
      const location = view.state[id];
      const carried = location === "carried";
      slot.type = "button";
      slot.className = "bay-tool";
      slot.dataset.tool = id;
      slot.dataset.location = location;
      slot.title = view.objects[id].description;
      name.textContent = view.objects[id].label;
      status.textContent = carried ? "소지 중" : `${view.objects[location]?.label || "장치"}에 설치됨`;
      slot.append(name, status);
      slot.addEventListener("click", () => {
        if (pending || skipInventoryClick || view.state.exit !== "inside") return;
        if (carried) {
          equipped = equipped === id ? null : id;
          selected = id;
          updateSelection();
          renderDetail();
        } else {
          equipped = null;
          inspect(location, false);
        }
      });
      slot.addEventListener("pointerdown", (event) => {
        if (!carried || pending || view.state.exit !== "inside"
          || event.pointerType !== "mouse" || event.button !== 0) return;
        drag = { id, pointer: event.pointerId, x: event.clientX, y: event.clientY };
      });
      inventory.append(slot);
    }
  }

  function inspect(target, allowUse = true) {
    if (pending || view.state.exit !== "inside") return;
    selected = target;
    updateSelection();
    renderDetail();

    if (allowUse && equipped) {
      const matching = affordance(target);
      const enabled = matching.filter((action) => action.available);
      if (enabled.length === 1) {
        perform(enabled[0]);
        return;
      }
      if (!matching.length) setStatus("이 장비를 여기에 연결할 지점을 찾지 못했습니다.");
    }
    if (window.matchMedia("(max-width: 910px)").matches) {
      field("object").scrollIntoView({ block: "nearest" });
    }
  }

  function buildTargets() {
    for (const id of targetIds) {
      const target = document.createElement("button");
      target.type = "button";
      target.className = "bay-hotspot";
      target.dataset.object = id;
      target.setAttribute("aria-controls", "bay-object");
      target.textContent = view.objects[id].label;
      target.addEventListener("click", () => inspect(id));
      hotspots.append(target);
      scene.querySelector(`.bay-${id}-art`).dataset.bayDevice = id;
    }
  }

  function sceneTarget(event) {
    const point = document.elementFromPoint(event.clientX, event.clientY);
    const target = point?.closest("[data-object], [data-bay-device]");
    if (!target || !scene.contains(target)) return null;
    return target.dataset.object || target.dataset.bayDevice;
  }

  scene.addEventListener("click", (event) => {
    const device = event.target.closest("[data-bay-device]");
    if (device) inspect(device.dataset.bayDevice);
  });

  window.addEventListener("pointermove", (event) => {
    if (!drag || drag.pointer !== event.pointerId) return;
    if (!drag.ghost) {
      if (Math.hypot(event.clientX - drag.x, event.clientY - drag.y) < 8) return;
      drag.ghost = document.createElement("span");
      drag.ghost.className = "bay-drag-ghost";
      drag.ghost.textContent = view.objects[drag.id].label;
      drag.ghost.setAttribute("aria-hidden", "true");
      document.body.append(drag.ghost);
      equipped = drag.id;
      updateSelection();
    }
    drag.ghost.style.left = `${event.clientX}px`;
    drag.ghost.style.top = `${event.clientY}px`;
    const hover = sceneTarget(event);
    for (const target of hotspots.children) {
      target.classList.toggle("is-drop-hover", target.dataset.object === hover);
    }
  });

  function finishDrag(event, apply) {
    if (!drag || drag.pointer !== event.pointerId) return;
    const { ghost } = drag;
    drag = null;
    if (!ghost) return;
    ghost.remove();
    for (const target of hotspots.children) target.classList.remove("is-drop-hover");
    skipInventoryClick = true;
    setTimeout(() => { skipInventoryClick = false; }, 0);
    const target = apply ? sceneTarget(event) : null;
    if (target) {
      inspect(target);
    } else {
      selected = equipped;
      renderDetail();
    }
  }

  window.addEventListener("pointerup", (event) => finishDrag(event, true));
  window.addEventListener("pointercancel", (event) => finishDrag(event, false));

  function addAction(action) {
    const group = document.createElement("div");
    const button = document.createElement("button");
    const detail = document.createElement("p");
    button.className = "bay-action";
    button.type = "button";
    button.dataset.action = action.id;
    button.textContent = action.label;
    button.disabled = pending || !action.available;
    button.addEventListener("click", () => perform(action));
    detail.className = "bay-action-detail";
    detail.textContent = action.available ? action.description : action.missing[0] || action.description;
    group.append(button, detail);
    actions.append(group);
  }

  function renderAlternatives() {
    const details = field("alternatives");
    if (!details) return;
    const rows = [];
    for (const tool of view.tools) {
      const targets = new Set(view.actions.filter((action) => action.tool === tool).map((action) => action.object));
      if (targets.size < 2) continue;
      const item = document.createElement("li");
      const targetsText = [...targets].map((id) => view.objects[id].label).join(" · ");
      item.textContent = `${view.objects[tool].label} → ${targetsText}`;
      rows.push(item);
    }
    details.hidden = !rows.length;
    field("alternatives-list").replaceChildren(...rows);
  }

  function renderDetail() {
    const ended = view.state.exit !== "inside";
    const object = view.objects[selected];
    field("object").hidden = ended;
    field("ending").hidden = !ended;
    field("source").textContent = sourceLabels[view.source];
    field("source").title = view.model || "";
    reset.disabled = pending;
    hotspots.hidden = ended;
    actions.replaceChildren();

    if (ended) {
      const release = view.state.exit === "mechanical" ? "수동 레버로" : "복구한 제어판으로";
      field("ending-copy").textContent = `${release} 해치를 열었습니다. 조작 ${view.moves}회.`;
      const recentActions = view.record.map(({ label }) => {
        const item = document.createElement("li");
        item.textContent = label;
        return item;
      });
      field("ending-record").replaceChildren(...recentActions);
      renderAlternatives();
      return;
    }

    field("object-name").textContent = object?.label || "격실 조사";
    field("object-description").textContent = object?.description
      || "장비함과 정비 일지를 먼저 살펴보세요. 정거장의 장비는 서로 연결해 쓸 수 있습니다.";
    const label = stateLabels[view.state[selected]];
    field("object-state").textContent = label || "";
    field("object-state").hidden = !label;
    if (!object) return;

    const choices = view.actions.filter((action) => {
      if (action.object !== selected) return false;
      if (!action.tool) return true;
      return action.tool === equipped || view.state[action.tool] === selected;
    });
    choices.sort((a, b) => Number(b.available) - Number(a.available));
    for (const action of choices) addAction(action);
  }

  function render() {
    renderScene();
    renderInventory();
    updateSelection();
    renderDetail();
  }

  function signal(success) {
    if (!audio || sound.getAttribute("aria-pressed") !== "true") return;
    const pulse = audio.createOscillator();
    const level = audio.createGain();
    pulse.type = "sine";
    pulse.frequency.setValueAtTime(success ? 416 : 142, audio.currentTime);
    pulse.frequency.exponentialRampToValueAtTime(success ? 602 : 96, audio.currentTime + 0.095);
    level.gain.setValueAtTime(0.055, audio.currentTime);
    level.gain.exponentialRampToValueAtTime(0.001, audio.currentTime + 0.16);
    pulse.connect(level).connect(audio.destination);
    pulse.start();
    pulse.stop(audio.currentTime + 0.17);
  }

  async function perform(action) {
    if (pending) return;
    const previous = view.state;
    const url = action ? bay.dataset.actionUrl : bay.dataset.resetUrl;
    pending = true;
    bay.setAttribute("aria-busy", "true");
    renderDetail();
    let result = "";
    let failed = false;

    try {
      const body = { revision: view.revision };
      if (action) body.action_id = action.id;
      const response = await fetch(url, {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
      });
      const updated = await response.json();
      if (updated.state) view = updated;
      failed = !response.ok;
      result = updated.message || "";
      if (!failed) {
        if (!action) selected = null;
        equipped = null;
      }
    } catch {
      failed = true;
      result = "정거장 연결이 끊겼습니다. 잠시 뒤 다시 시도하세요.";
    } finally {
      pending = false;
      bay.removeAttribute("aria-busy");
      render();
      setStatus(result, failed);
      signal(!failed);
    }

    if (previous.exit === "inside" && view.state.exit !== "inside") {
      field("ending-title").focus({ preventScroll: true });
      if (window.matchMedia("(max-width: 910px)").matches) field("ending").scrollIntoView({ block: "nearest" });
    } else if (action && !failed) {
      const focus = actions.querySelector("button:not(:disabled)")
        || hotspots.querySelector(`[data-object=${action.object}]`);
      focus?.focus({ preventScroll: true });
    }
  }

  sound?.addEventListener("click", async () => {
    if (sound.getAttribute("aria-pressed") === "true") {
      sound.setAttribute("aria-pressed", "false");
      return;
    }
    try {
      audio ||= new AudioContext();
      await audio.resume();
      sound.setAttribute("aria-pressed", "true");
      signal(true);
    } catch {
      setStatus("현재 브라우저에서 소리를 재생할 수 없습니다.", true);
    }
  });
  reset.addEventListener("click", () => perform(null));
  buildTargets();
  render();
})();

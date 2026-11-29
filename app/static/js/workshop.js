(() => {
  const game = document.getElementById("workshop");
  if (!game) return;

  const byId = (id) => document.getElementById(`workshop-${id}`);
  const scene = byId("scene");
  const hotspots = byId("hotspots");
  const actions = byId("actions");
  const inspector = game.querySelector(".workshop-inspector");
  const inspectorContent = game.querySelector(".workshop-inspector-content");
  const message = byId("message");
  const reset = byId("reset");
  const targetButtons = new Map();
  const objectOrder = ["hatch", "lever", "panel", "locker", "rail", "cable", "battery"];
  const labels = {
    locker: { closed: "닫힘", open: "열림" },
    cable: { stowed: "보관함에 있음", loose: "사용 가능", attached: "레버에 고정됨", bridged: "전원 회로에 연결됨" },
    lever: { idle: "복귀 위치", held: "당겨진 상태", secured: "고정됨" },
    battery: { stowed: "보관함에 있음", charged: "충전됨", connected: "전원에 연결됨", wedged: "레버에 끼워짐" },
    panel: { offline: "전원 차단", powered: "전원 복구" },
    hatch: { closed: "닫힘", open: "열림" },
  };
  const endings = {
    mechanical: "레버가 해치를 열린 채로 유지하는 동안 격실을 빠져나왔습니다.",
    electrical: "제어판에 전원을 복구해 해치를 열고 격실을 빠져나왔습니다.",
  };

  let view = JSON.parse(byId("initial").textContent);
  let selected = null;
  let pending = false;

  function setMessage(text, error = false) {
    message.textContent = text || "";
    message.classList.toggle("is-error", error);
  }

  function hatchState(state) {
    if (state.hatch) return state.hatch;
    const open = Boolean(endings[state.exit]) || state.lever === "held" || state.lever === "secured";
    return open ? "open" : "closed";
  }

  function updateReadout(name, value, active) {
    const readout = byId(`${name}-status`);
    readout.textContent = labels[name][value] || "–";
    readout.dataset.active = String(active);
  }

  function renderScene(state) {
    for (const object of ["locker", "cable", "lever", "battery", "panel"]) {
      scene.dataset[object] = state[object] || "";
    }
    scene.dataset.hatch = hatchState(state);
    updateReadout("hatch", scene.dataset.hatch, scene.dataset.hatch === "open");
    updateReadout("lever", state.lever, state.lever === "secured");
    updateReadout("panel", state.panel, state.panel === "powered");
  }

  function selectObject(id) {
    selected = id;
    renderTargets();
    renderInspector();
    if (window.matchMedia("(max-width: 900px)").matches) {
      inspector.scrollIntoView({ block: "nearest" });
    }
  }

  function renderTargets() {
    const objects = new Map((view.objects || []).map((object) => [object.id, object]));
    const state = view.state || {};
    for (const id of objectOrder) {
      const object = objects.get(id);
      if (!object) continue;
      let target = targetButtons.get(id);
      if (!target) {
        target = document.createElement("button");
        target.type = "button";
        target.className = "workshop-target";
        target.dataset.object = id;
        target.setAttribute("aria-controls", "workshop-actions");
        target.addEventListener("click", () => selectObject(id));
        targetButtons.set(id, target);
        hotspots.append(target);
      }
      const isStowed = state[id] === "stowed" && state.locker === "closed";
      const hasAvailableAction = (view.actions || []).some((action) => action.object === id && action.available);
      target.hidden = Boolean(endings[state.exit]) || (isStowed && !hasAvailableAction);
      target.dataset.position = state[id] || "";
      target.setAttribute("aria-pressed", String(selected === id));
      target.textContent = object.label;
    }
  }

  function addAction(action) {
    const card = document.createElement("div");
    card.className = "workshop-action";
    card.classList.toggle("is-available", action.available);
    const button = document.createElement("button");
    button.type = "button";
    button.dataset.action = action.id;
    button.disabled = pending || !action.available;
    const label = document.createElement("span");
    label.textContent = action.label;
    button.append(label);
    if (action.available) {
      const arrow = document.createElement("span");
      arrow.setAttribute("aria-hidden", "true");
      arrow.textContent = "→";
      button.append(arrow);
      button.addEventListener("click", () => perform(game.dataset.actionUrl, action.id));
    }
    card.append(button);

    const description = document.createElement("p");
    description.textContent = action.description || "";
    if (description.textContent) card.append(description);
    if (!action.available && Array.isArray(action.missing) && action.missing.length) {
      const reason = document.createElement("p");
      reason.className = "workshop-reason";
      reason.textContent = action.missing.join(" · ");
      card.append(reason);
    }
    actions.append(card);
  }

  function renderInspector() {
    const state = view.state || {};
    const ending = endings[state.exit];
    const object = (view.objects || []).find(({ id }) => id === selected);
    const source = byId("source");
    source.textContent = view.source === "gemini" ? "Gemini 설계" : view.source === "sample" ? "로컬 샘플" : "";
    source.title = view.model || "";
    inspectorContent.hidden = Boolean(ending);
    byId("escape").hidden = !ending;
    byId("escape-route").textContent = ending || "";
    byId("object-title").textContent = object ? object.label : "격실 조사";
    byId("object-description").textContent = object
      ? object.description
      : "장치를 선택해 조사하세요. 확인한 물건에서 사용할 수 있는 행동이 열립니다.";
    byId("object-icon").dataset.object = selected || "";
    const stateLabel = selected === "hatch" ? labels.hatch[hatchState(state)] : labels[selected]?.[state[selected]];
    byId("object-state").hidden = !stateLabel;
    byId("object-state").textContent = stateLabel || "";
    reset.disabled = pending;
    actions.replaceChildren();
    if (ending || !object) return;

    const choices = (view.actions || []).filter((action) => action.object === selected);
    choices.sort((left, right) => Number(right.available) - Number(left.available));
    for (const action of choices) addAction(action);
    if (!choices.length) {
      const note = document.createElement("p");
      note.className = "workshop-no-actions";
      note.textContent = "주변 장비를 함께 살펴보세요.";
      actions.append(note);
    }
  }

  function render() {
    renderScene(view.state || {});
    renderTargets();
    renderInspector();
  }

  async function perform(url, actionId) {
    if (pending || !url) return;
    pending = true;
    reset.disabled = true;
    inspector.setAttribute("aria-busy", "true");
    for (const button of actions.querySelectorAll("button")) button.disabled = true;

    let errorMessage;
    try {
      const body = { revision: view.revision };
      if (actionId) body.action_id = actionId;
      const response = await fetch(url, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      const nextView = await response.json();
      if (nextView && nextView.state) view = nextView;
      if (!response.ok) {
        errorMessage = nextView.message || "장치를 조작하지 못했습니다. 현재 상태를 확인해 주세요.";
      } else if (!actionId) {
        selected = null;
      }
    } catch (error) {
      errorMessage = "연결이 끊겼습니다. 잠시 뒤 다시 시도해 주세요.";
    } finally {
      pending = false;
      inspector.removeAttribute("aria-busy");
      render();
      setMessage(errorMessage || view.message, Boolean(errorMessage));
    }

    if (endings[view.state?.exit]) {
      byId("escape-title").focus({ preventScroll: true });
    } else if (actionId) {
      const nextButton = actions.querySelector("button:not(:disabled)") || targetButtons.get(selected);
      nextButton?.focus({ preventScroll: true });
    }
  }

  reset.addEventListener("click", () => perform(game.dataset.resetUrl));
  render();
  setMessage(view.message);
})();

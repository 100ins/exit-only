function mountTheaterWater(campaign, signal) {
  const panel = campaign?.querySelector("[data-theater-water]");
  if (!panel) return;

  const settings = JSON.parse(panel.querySelector("[data-water-settings]").textContent);
  const assistant = campaign.querySelector("[data-theater-assistant-form]");
  const elements = {};
  for (const name of ["board", "level", "gauge", "safety", "trend", "pump", "pin", "pump-power", "pin-power",
    "allocation", "hold", "hold-label", "status", "reset", "resume", "form", "draft", "submit"]) {
    elements[name] = panel.querySelector(`[data-water-${name}]`);
  }

  const initialAllocation = Math.floor(settings.capacity / 2);
  const maxReplayLength = 8192;
  const storageKey = `night-archive:water:${window.location.pathname}:${campaign.dataset.theaterStart || "untimed"}`;
  let allocation = initialAllocation;
  let runs = [];
  let elapsed = 0;
  let water = settings.start_water;
  let charge = 0;
  let interrupted = false;
  let started = false;
  let logFull = false;
  let timer = null;

  assistant?.addEventListener("submit", () => {
    assistant.elements.namedItem("draft").value = JSON.stringify({
      water, allocation, charge, running: timer !== null,
    });
  }, {capture: true, signal});

  function hasLatched() {
    return charge >= settings.hold_ticks;
  }

  function applyTick(pump) {
    const pin = settings.capacity - pump;
    water = pump >= settings.pump_min ? Math.max(0, water - settings.pump_rate) :
      Math.min(100, water + settings.rise_rate);
    if (pin >= settings.pin_min && water <= settings.safe_water) {
      charge += 1;
      interrupted = false;
    } else {
      interrupted ||= charge > 0;
      charge = 0;
    }
    elapsed += 1;
  }

  function isAllocation(value) {
    return Number.isInteger(value) && value >= 0 && value <= settings.capacity;
  }

  function resetModel() {
    allocation = initialAllocation;
    runs = [];
    elapsed = 0;
    water = settings.start_water;
    charge = 0;
    interrupted = false;
    started = false;
    logFull = false;
  }

  function restore() {
    try {
      const raw = sessionStorage.getItem(storageKey);
      if (!raw || raw.length > maxReplayLength + 128) return;
      const saved = JSON.parse(raw);
      if (!Array.isArray(saved.runs) || !isAllocation(saved.allocation) ||
          typeof saved.started !== "boolean" || typeof saved.logFull !== "boolean" ||
          JSON.stringify(saved.runs).length > maxReplayLength) return;

      for (const run of saved.runs) {
        if (!Array.isArray(run) || run.length !== 2 || !isAllocation(run[0]) ||
            !Number.isInteger(run[1]) || run[1] < 1 || run[1] > settings.max_ticks - elapsed) {
          throw new Error("Invalid water control record");
        }
        for (let index = 0; index < run[1]; index += 1) {
          if (hasLatched()) throw new Error("Water control record continues after latch");
          applyTick(run[0]);
        }
      }
      runs = saved.runs;
      allocation = saved.allocation;
      started = saved.started || elapsed > 0;
      logFull = saved.logFull;
    } catch {
      resetModel();
    }
  }

  function save() {
    try {
      if (!started) {
        sessionStorage.removeItem(storageKey);
        return;
      }
      sessionStorage.setItem(storageKey, JSON.stringify({allocation, runs, started, logFull}));
    } catch {
      // The controls still work while storage is unavailable.
    }
  }

  function stopped() {
    return logFull || elapsed >= settings.max_ticks;
  }

  function stopTimer() {
    window.clearInterval(timer);
    timer = null;
  }

  function advance() {
    const previous = runs.at(-1);
    const extendsRun = previous?.[0] === allocation;
    if (extendsRun) previous[1] += 1;
    else runs.push([allocation, 1]);

    if (JSON.stringify(runs).length > maxReplayLength) {
      if (extendsRun) previous[1] -= 1;
      else runs.pop();
      logFull = true;
    } else {
      applyTick(allocation);
    }
    if (stopped() || hasLatched()) {
      stopTimer();
      save();
    }
    render();
  }

  function begin() {
    if (stopped() || hasLatched()) return;
    started = true;
    if (timer === null) timer = window.setInterval(advance, settings.tick_ms);
    render();
  }

  function statusMessage(pumpOn, pinOn, safe, latched) {
    if (latched) return "잠금핀이 빠졌습니다. 해제를 확정하면 배전실을 통과할 수 있어요.";
    if (stopped()) return "이 시도의 제어 기록이 꽉 찼습니다. 조작을 초기화해 다시 시도할 수 있어요.";
    if (!started) return "손잡이를 움직이면 제한된 전력이 두 장치로 나뉩니다.";
    if (timer === null) return "조작이 일시정지되었습니다. 손잡이를 움직이거나 재개 버튼을 눌러 이어갈 수 있어요.";
    if (charge > 0) return "잠금핀을 빼는 중입니다. 수위가 안전선을 넘으면 진행이 초기화됩니다.";
    if (pinOn && !safe && interrupted) return "수위가 안전선을 넘어 잠금핀 해제가 중단됐습니다. 다시 물을 뺄 수 있어요.";
    if (pinOn && !safe) return "잠금핀에 전력이 들어왔지만 수위가 안전선을 넘었습니다.";
    if (pinOn) return "잠금핀에 전력이 들어왔습니다. 펌프가 멈추면 수위가 조금씩 올라갑니다.";
    if (pumpOn) return "펌프가 물을 빼는 동안 잠금핀은 대기합니다.";
    return "두 장치 모두 작동에 필요한 전력이 부족합니다. 수위가 높아집니다.";
  }

  function render() {
    const pin = settings.capacity - allocation;
    const running = timer !== null;
    const latched = hasLatched();
    const pumpOn = running && allocation >= settings.pump_min;
    const pinOn = running && pin >= settings.pin_min;
    const safe = water <= settings.safe_water;
    campaign.style.setProperty("--theater-water-level", `${water}%`);
    panel.dataset.waterSafe = String(safe);
    panel.dataset.waterLatched = String(latched);
    elements.safety.textContent = safe ? "안전선 이내" : "안전선 초과";
    elements.level.textContent = `${water}%`;
    elements.gauge.setAttribute("aria-valuenow", String(water));
    elements.trend.textContent = latched ? "해제 완료" : !running ? (started ? "일시정지" : "전원 대기") :
      pumpOn ? (water === 0 ? "↓ 배수 완료" : "↓ 배수 중") : (water === 100 ? "최대 수위" : "↑ 유입 중");
    elements["pump-power"].textContent = allocation;
    elements["pin-power"].textContent = pin;
    elements.pump.dataset.powerOn = String(pumpOn);
    elements.pin.dataset.powerOn = String(pinOn || latched);
    elements.allocation.value = allocation;
    elements.allocation.setAttribute("aria-valuetext", `배수 펌프 ${allocation}칸, 잠금핀 ${pin}칸`);
    elements.allocation.disabled = latched || stopped();
    elements.hold.value = charge;
    const seconds = (ticks) => (ticks * settings.tick_ms / 1000).toFixed(1);
    elements["hold-label"].textContent = `${seconds(charge)} / ${seconds(settings.hold_ticks)}초`;
    elements.reset.disabled = !started;
    elements.resume.hidden = !started || running || stopped() || latched;
    elements.draft.value = latched ? JSON.stringify(runs) : "";
    elements.submit.disabled = !latched;
    const status = statusMessage(pumpOn, pinOn, safe, latched);
    if (elements.status.textContent !== status) elements.status.textContent = status;
  }

  campaign.setAttribute("data-theater-water-active", "");
  panel.style.setProperty("--theater-water-safe", `${settings.safe_water}%`);
  restore();
  for (const control of elements.board.querySelectorAll("[data-water-control]")) {
    control.hidden = false;
  }
  render();

  elements.allocation.addEventListener("input", () => {
    allocation = elements.allocation.valueAsNumber;
    begin();
  });
  elements.reset.addEventListener("click", () => {
    stopTimer();
    resetModel();
    save();
    render();
    elements.allocation.focus();
  });
  elements.resume.addEventListener("click", () => {
    begin();
    elements.allocation.focus();
  });
  elements.form.addEventListener("submit", (event) => {
    if (!hasLatched()) event.preventDefault();
  });
  function pause() {
    stopTimer();
    save();
  }
  signal?.addEventListener("abort", pause, {once: true});
  window.addEventListener("pagehide", pause, {signal});
  window.addEventListener("pageshow", (event) => {
    if (event.persisted) render();
  }, {signal});
}

document.addEventListener("theater:mount", ({detail: {campaign, signal}}) => mountTheaterWater(campaign, signal));
const waterCampaign = document.querySelector("[data-solo-campaign]:not(.solo-campaign-theater)");
mountTheaterWater(waterCampaign);

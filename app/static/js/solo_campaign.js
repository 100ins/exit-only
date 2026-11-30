const soloCampaign = document.querySelector("[data-solo-campaign]:not(.solo-campaign-theater)");
const assistantSessions = new Map();
let assistantRun;
let assistantBudget;

function mountCampaignControls(campaign, signal) {
  const run = campaign.dataset.theaterStart;
  if (run !== assistantRun) {
    assistantSessions.clear();
    assistantBudget = null;
  }
  assistantRun = run;
  keepCampaignFocus(campaign);
  bindCampaignKeypad(campaign);
  bindTheaterAssistant(campaign, signal);
}

if (soloCampaign) mountCampaignControls(soloCampaign);
document.addEventListener("theater:mount", ({detail: {campaign, signal}}) => mountCampaignControls(campaign, signal));

function keepCampaignFocus(campaign) {
  const storageKey = "night-archive:solo-focus:" + window.location.pathname;
  let recentAction;
  try {
    recentAction = JSON.parse(window.sessionStorage.getItem(storageKey));
    window.sessionStorage.removeItem(storageKey);
  } catch {
    // The campaign works with ordinary form navigation when storage is unavailable.
  }

  campaign.addEventListener("submit", (event) => {
    if (event.defaultPrevented) return;
    const fields = event.target.elements;
    if (!fields) return;
    const action = event.target.matches("[data-theater-assistant-form]")
      ? "ask" : fields.namedItem("action")?.value || "start";
    const target = fields.namedItem("target")?.value;
    try {
      window.sessionStorage.setItem(storageKey, JSON.stringify({action, target}));
    } catch {
      // Keeping focus after a post is optional.
    }
  });

  if (!recentAction) return;
  const {action, target} = recentAction;
  const heading = campaign.querySelector("#solo-device-title");
  const firstOption = campaign.querySelector(".solo-options button:not(:disabled)");
  let focusTarget;
  switch (action) {
    case "inspect":
    case "recover_evidence":
      if (/^\d+$/.test(target || "")) {
        focusTarget = campaign.querySelector("[data-inspection-error], #theater-inspection-title") ||
          document.getElementById("solo-evidence-" + target);
      }
      break;
    case "close_inspection":
      if (/^\d+$/.test(target || "")) {
        focusTarget = campaign.querySelector(`[data-solo-hotspot="${target}"] button, [data-solo-hotspot-button="${target}"]`);
      }
      break;
    case "open":
      focusTarget = heading || campaign.querySelector(".solo-feedback");
      break;
    case "hint":
      focusTarget = campaign.querySelector("#solo-hint-title") || heading;
      break;
    case "ask":
      focusTarget = campaign.querySelector("#theater-assistant-error:not([hidden])") ||
        campaign.querySelector("#theater-assistant-answer:not([hidden])") ||
        campaign.querySelector("[data-theater-assistant-toggle]:not([hidden]), #theater-assistant summary");
      break;
    case "walk":
      focusTarget = campaign.querySelector("#theater-room-title");
      break;
    case "match_recordings":
      focusTarget = campaign.querySelector("#solo-device-title");
      break;
    case "pick":
    case "undo":
    case "reset":
      focusTarget = firstOption || campaign.querySelector(".solo-sequence-actions .solo-control-primary");
      break;
    case "submit":
    case "story_patch":
    case "story_route":
    case "story_water":
      focusTarget = campaign.dataset.soloSolved === "true" ? heading :
        campaign.querySelector(".solo-feedback, #solo-code") || heading;
      break;
    case "start":
    case "next":
    case "exit":
    case "story_latch":
    case "restart":
      focusTarget = campaign.querySelector("#solo-title");
      break;
  }

  if (!focusTarget) return;
  if (!focusTarget.matches("button, input, summary, [tabindex]")) focusTarget.tabIndex = -1;
  focusTarget.focus({preventScroll: true});
  const bounds = focusTarget.getBoundingClientRect();
  if (bounds.top < 0 || bounds.bottom > window.innerHeight - 18) {
    focusTarget.scrollIntoView({block: "center"});
  }
}

function bindCampaignKeypad(campaign) {
  const keypad = campaign.querySelector(".solo-keypad");
  const input = campaign.querySelector("#solo-code");
  if (!keypad || !input) return;
  keypad.hidden = false;

  keypad.addEventListener("click", (event) => {
    const button = event.target.closest("button");
    if (!button) return;
    if (button.hasAttribute("data-solo-backspace")) {
      input.value = input.value.slice(0, -1);
    } else if (input.value.length < input.maxLength) {
      input.value += button.dataset.soloDigit;
    }
  });
}

function updateAssistantBudget(budget, remaining, limit) {
  if (!Number.isInteger(limit) || limit < 1) return;
  if (budget.limit !== limit) {
    budget.limit = limit;
    budget.remaining = null;
  }
  if (!Number.isInteger(remaining) || remaining < 0 || remaining > limit) return;

  // A scene fetched during the request can arrive after its answer. The count
  // within one run only falls, so that scene cannot restore a spent hint.
  budget.remaining = budget.remaining === null ? remaining : Math.min(budget.remaining, remaining);
}

function bindTheaterAssistant(campaign, signal) {
  const form = campaign.querySelector("[data-theater-assistant-form]");
  if (!form || !window.fetch) return;
  const button = form.querySelector('button[type="submit"]');
  const input = form.elements.namedItem("question");
  const status = campaign.querySelector("[data-theater-assistant-status]");
  const live = campaign.querySelector("[data-theater-assistant-live]");
  const answer = campaign.querySelector("#theater-assistant-answer");
  const question = answer.querySelector("[data-theater-assistant-question]");
  const reply = answer.querySelector("[data-theater-assistant-reply]");
  const error = campaign.querySelector("#theater-assistant-error");
  const inspectionValue = campaign.querySelector('[data-inspection-form] [name="value"]');
  const recordingShift = campaign.querySelector("[data-recording-shift]");
  const details = form.closest("details");
  const toggle = campaign.querySelector("[data-theater-assistant-toggle]");
  const heading = details.querySelector("[data-theater-assistant-heading]");
  const close = details.querySelector("[data-theater-assistant-close]");
  const buttonCount = toggle.querySelector("[data-theater-assistant-count]");
  const panelCount = details.querySelector("[data-theater-assistant-remaining]");
  const exhaustedNotice = details.querySelector("[data-theater-assistant-exhausted]");
  const example = details.querySelector("#theater-question-example");
  const budget = assistantBudget ||= {limit: null, remaining: null, pending: false, render: null};
  updateAssistantBudget(budget, details.dataset.assistantRemaining ? Number(details.dataset.assistantRemaining) : null,
    Number(details.dataset.assistantLimit));
  const context = JSON.stringify([
    campaign.dataset.soloStage,
    campaign.querySelector("#theater-room-title")?.textContent,
    campaign.querySelector("[data-theater-inspection]")?.dataset.inspectionKind,
    campaign.dataset.theaterBoard,
  ]);
  const shared = assistantSessions.get(context) || {pending: false, result: null, draft: input.value, open: details.open};
  assistantSessions.set(context, shared);
  input.value = shared.draft;

  function setOpen(open, focus = false) {
    details.open = open;
    details.hidden = !open;
    toggle.setAttribute("aria-expanded", String(open));
    if (focus) (open ? heading.querySelector("h2") : toggle).focus({preventScroll: true});
  }

  details.querySelector("summary").hidden = true;
  heading.hidden = false;
  toggle.hidden = false;
  setOpen(shared.open);
  toggle.addEventListener("click", () => setOpen(!details.open, true));
  close.addEventListener("click", () => setOpen(false, true));

  function setStatus(state, text) {
    if (status.dataset.state === state) return;
    status.dataset.state = state;
    status.textContent = text;
    live.textContent = text;
  }

  function render(clearedQuestion) {
    const exhausted = budget.remaining === 0;
    const remaining = budget.remaining ?? "—";
    const limit = budget.limit ?? "—";
    buttonCount.textContent = remaining + "/" + limit;
    panelCount.textContent = remaining + " / " + limit + "회";
    buttonCount.parentElement.toggleAttribute("data-exhausted", exhausted);
    details.toggleAttribute("data-exhausted", exhausted);
    exhaustedNotice.hidden = !exhausted;
    example.hidden = exhausted;
    input.readOnly = exhausted;
    button.disabled = budget.pending || exhausted;
    if (shared.pending) {
      answer.hidden = true;
      error.hidden = true;
    } else if (shared.result) {
      const {answered, result} = shared.result;
      if (answered) {
        question.textContent = result.question;
        reply.textContent = result.answer;
        if (input.value === clearedQuestion) input.value = "";
      } else {
        error.textContent = typeof result?.error === "string" ? result.error :
          "AI 답변을 받아오지 못했어요. 질문을 다시 보내 주세요.";
      }
      answer.hidden = !answered;
      error.hidden = answered || (exhausted && result?.remaining === 0);
    }

    if (budget.pending) setStatus("pending", "답변 대기 중");
    else if (!error.hidden) setStatus("error", "응답 실패");
    else if (!answer.hidden) setStatus("ready", "답변 도착");
    else setStatus("", "");
  }

  shared.render = render;
  budget.render = render;
  signal?.addEventListener("abort", () => {
    shared.draft = input.value;
    shared.open = details.open;
    shared.render = null;
    if (budget.render === render) budget.render = null;
  }, {once: true});
  render();

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (budget.pending || budget.remaining === 0) return;

    const controls = inspectionValue || recordingShift;
    if (controls) form.elements.namedItem("draft").value = controls.value;
    const body = new FormData(form);
    budget.pending = true;
    shared.pending = true;
    answer.scrollTop = 0;
    render();

    let result;
    let answered = false;
    try {
      const response = await fetch(form.getAttribute("action"), {
        method: "POST",
        headers: {Accept: "application/json"},
        body,
      });
      result = await response.json();
      answered = response.ok && typeof result?.question === "string" && typeof result.answer === "string";
    } catch {
      // A network failure or an unreadable response uses the same recovery message.
    }

    const clearedQuestion = answered ? body.get("question") : undefined;
    if (shared.draft === clearedQuestion) shared.draft = "";
    updateAssistantBudget(budget, result?.remaining, result?.limit);
    budget.pending = false;
    shared.pending = false;
    shared.result = {answered, result};
    shared.render?.(clearedQuestion);
    if (budget.render !== shared.render) budget.render?.();
  });
}

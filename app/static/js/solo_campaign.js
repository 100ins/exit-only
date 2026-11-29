const soloCampaign = document.querySelector("[data-solo-campaign]");

if (soloCampaign) {
  keepCampaignFocus(soloCampaign);
  bindCampaignKeypad(soloCampaign);
  bindTheaterAssistant(soloCampaign);
}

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
        focusTarget = document.getElementById("solo-evidence-" + target);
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
        campaign.querySelector("#theater-assistant summary");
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

function bindTheaterAssistant(campaign) {
  const form = campaign.querySelector("[data-theater-assistant-form]");
  if (!form || !window.fetch) return;
  const button = form.querySelector('button[type="submit"]');
  const input = form.elements.namedItem("question");
  const status = campaign.querySelector("[data-theater-assistant-status]");
  const answer = campaign.querySelector("#theater-assistant-answer");
  const question = answer.querySelector("[data-theater-assistant-question]");
  const reply = answer.querySelector("[data-theater-assistant-reply]");
  const error = campaign.querySelector("#theater-assistant-error");
  const inspectionValue = campaign.querySelector('[data-inspection-form] [name="value"]');
  const recordingShift = campaign.querySelector("[data-recording-shift]");

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (button.disabled) return;

    const controls = inspectionValue || recordingShift;
    if (controls) form.elements.namedItem("draft").value = controls.value;
    const body = new FormData(form);
    button.disabled = true;
    answer.scrollTop = 0;
    answer.hidden = true;
    error.hidden = true;
    status.dataset.state = "pending";
    status.textContent = "답변 대기 중";

    let result;
    let answered = false;
    try {
      const response = await fetch(form.action, {
        method: form.method,
        headers: {Accept: "application/json"},
        body,
      });
      result = await response.json();
      answered = response.ok && typeof result?.question === "string" && typeof result.answer === "string";
    } catch {
      // A network failure or an unreadable response uses the same recovery message.
    }

    if (answered) {
      question.textContent = result.question;
      reply.textContent = result.answer;
      answer.hidden = false;
      if (input.value === body.get("question")) input.value = "";
    } else {
      error.textContent = typeof result?.error === "string" ? result.error :
        "AI 답변을 받아오지 못했어요. 질문을 다시 보내 주세요.";
      error.hidden = false;
    }

    button.disabled = false;
    status.dataset.state = answered ? "ready" : "error";
    status.textContent = answered ? "답변 도착" : "응답 실패";
  });
}

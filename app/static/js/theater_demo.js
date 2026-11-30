(() => {
  const campaignSelector = ".solo-campaign-theater[data-solo-campaign]";
  let campaign = document.querySelector(campaignSelector);
  if (!campaign) return;

  const page = document.documentElement;
  const storagePrefix = "night-archive:theater-demo:";
  let controls;
  let actionPending = false;
  let fullscreen = document.fullscreenElement === page;
  let fullscreenMode = readPreference("presentation") === "on" || fullscreen;
  let optedIn = readPreference("sound") === "on";
  let audio;
  let master;
  let ambience;
  let ambienceStage;

  function readPreference(name) {
    try {
      return window.sessionStorage.getItem(storagePrefix + name);
    } catch {
      return null;
    }
  }

  function savePreference(name, value) {
    try {
      window.sessionStorage.setItem(storagePrefix + name, value);
    } catch {
      // The controls also work without saved preferences.
    }
  }

  function labelButton(button, text, active) {
    const label = button.querySelector("[data-theater-control-label]") || button;
    if (label.textContent !== text) label.textContent = text;
    button.setAttribute("aria-pressed", String(active));
  }

  function mountClock(signal) {
    const output = campaign.querySelector("[data-theater-clock]");
    const start = Number(campaign.dataset.theaterStart);
    if (!output || !Number.isFinite(start) || start <= 0) return;

    const finish = Number(campaign.dataset.theaterFinish);
    const finished = Number.isFinite(finish) && finish >= start;

    function update() {
      const seconds = Math.max(0, Math.floor((finished ? finish : Date.now() / 1000) - start));
      const minutes = Math.floor(seconds / 60);
      const parts = minutes >= 60 ? [Math.floor(minutes / 60), minutes % 60] : [minutes];
      parts.push(seconds % 60);
      output.textContent = parts.map(value => String(value).padStart(2, "0")).join(":");
    }

    update();
    if (!finished && campaign.dataset.soloFinished !== "true") {
      const timer = window.setInterval(update, 1000);
      signal.addEventListener("abort", () => window.clearInterval(timer), {once: true});
    }
  }

  function updateFullscreen() {
    page.classList.toggle("theater-presentation", fullscreenMode);
    const button = campaign.querySelector("[data-theater-fullscreen]");
    if (button) {
      button.hidden = false;
      labelButton(button, fullscreenMode ? "전체 화면 닫기" : "전체 화면", fullscreenMode);
    }
  }

  function setFullscreenMode(active) {
    fullscreenMode = active;
    savePreference("presentation", active ? "on" : "off");
    updateFullscreen();
  }

  function closeFullscreen() {
    setFullscreenMode(false);
    if (document.fullscreenElement === page) document.exitFullscreen?.().catch(() => {});
  }

  function bindFullscreen() {
    document.addEventListener("click", event => {
      const button = event.target.closest?.("[data-theater-fullscreen]");
      if (!button || !campaign.contains(button)) return;
      if (fullscreenMode) {
        closeFullscreen();
      } else {
        setFullscreenMode(true);
        if (!document.fullscreenElement && document.fullscreenEnabled) {
          // Keep the game expanded in browsers that block native fullscreen.
          page.requestFullscreen?.().catch(() => {});
        }
      }
    });

    document.addEventListener("keydown", event => {
      if (fullscreenMode && !fullscreen && event.key === "Escape" && !event.defaultPrevented) closeFullscreen();
    });

    document.addEventListener("fullscreenchange", () => {
      const entered = document.fullscreenElement === page;
      if (entered !== fullscreen) setFullscreenMode(entered);
      fullscreen = entered;
    });
  }

  function actionError(source) {
    let message = campaign.querySelector("[data-theater-action-error]");
    if (!message) {
      message = document.createElement("p");
      message.className = "solo-feedback theater-action-error";
      message.setAttribute("role", "alert");
      message.setAttribute("data-theater-action-error", "");
      message.tabIndex = -1;
    }
    message.textContent = "조작 결과를 불러오지 못했어요. 페이지를 새로 고쳐 현재 장면을 확인해 주세요.";
    const actions = source.closest(".theater-map, .theater-inspection, .solo-device, .theater-room");
    if (source === campaign) campaign.prepend(message);
    else (actions || source).after(message);
    message.focus();
  }

  async function replaceCampaign(event) {
    const form = event.target;
    if (event.defaultPrevented || !campaign.contains(form) || !form.matches('form[method="post" i][action]')) return;
    // Named puzzle fields can shadow the form's action property.
    const action = new URL(form.getAttribute("action"), document.baseURI);
    const routes = [campaign.dataset.theaterActionUrl, campaign.dataset.theaterStartUrl];
    if (action.origin !== window.location.origin || !routes.includes(action.pathname)) return;
    event.preventDefault();
    if (actionPending) return;

    const body = new FormData(form);
    const submitter = event.submitter;
    if (submitter?.name) body.append(submitter.name, submitter.value);
    actionPending = true;
    campaign.setAttribute("aria-busy", "true");
    campaign.querySelector("[data-theater-action-error]")?.remove();
    try {
      const response = await fetch(action, {method: "POST", body, cache: "no-store"});
      if (!response.ok || new URL(response.url).origin !== window.location.origin) {
        throw new Error("Could not load the next game scene");
      }
      const nextPage = new DOMParser().parseFromString(await response.text(), "text/html");
      const nextCampaign = nextPage.querySelector(campaignSelector);
      if (!nextCampaign) throw new Error("The next game scene was missing");

      controls.abort();
      const mounted = document.importNode(nextCampaign, true);
      campaign.replaceWith(mounted);
      campaign = mounted;
      document.title = nextPage.title;
      mountCampaign();
    } catch {
      actionError(form.isConnected ? form : campaign);
    } finally {
      actionPending = false;
      campaign.removeAttribute("aria-busy");
    }
  }

  function playAmbience(audio, master, stage) {
    const roomTone = audio.createGain();
    roomTone.connect(master);

    if (stage === "1") {
      const hum = audio.createOscillator();
      hum.type = "triangle";
      hum.frequency.value = 60;
      roomTone.gain.value = 0.045;
      hum.connect(roomTone);
      hum.addEventListener("ended", () => roomTone.disconnect(), {once: true});
      hum.start();
      return hum;
    }

    const noise = audio.createBuffer(1, Math.floor(audio.sampleRate * 3), audio.sampleRate);
    const samples = noise.getChannelData(0);
    for (let index = 0; index < samples.length; index++) samples[index] = Math.random() * 2 - 1;
    const rain = audio.createBufferSource();
    const filter = audio.createBiquadFilter();
    filter.type = "bandpass";
    filter.frequency.value = stage === "2" ? 1400 : 1900;
    filter.Q.value = 0.6;
    roomTone.gain.value = stage === "2" ? 0.075 : 0.051;
    rain.buffer = noise;
    rain.loop = true;
    rain.connect(filter);
    filter.connect(roomTone);
    rain.addEventListener("ended", () => {
      filter.disconnect();
      roomTone.disconnect();
    }, {once: true});
    rain.start();
    return rain;
  }

  function playCue(audio, master, notes) {
    notes.forEach((frequency, index) => {
      const tone = audio.createOscillator();
      const volume = audio.createGain();
      const start = audio.currentTime + index * 0.18;
      tone.type = "sine";
      tone.frequency.value = frequency;
      volume.gain.setValueAtTime(0.0001, start);
      volume.gain.exponentialRampToValueAtTime(0.115, start + 0.055);
      volume.gain.exponentialRampToValueAtTime(0.0001, start + 0.58);
      tone.connect(volume);
      volume.connect(master);
      tone.addEventListener("ended", () => volume.disconnect(), {once: true});
      tone.start(start);
      tone.stop(start + 0.6);
    });
  }

  function mountSound(signal) {
    const button = campaign.querySelector("[data-theater-sound]");
    const Audio = window.AudioContext || window.webkitAudioContext;
    if (!button || !Audio) return;

    button.hidden = false;
    const stage = campaign.dataset.soloStage || "0";
    const escaped = campaign.dataset.soloFinished === "true";
    const completed = campaign.dataset.soloSolved === "true";
    const cue = escaped ? "escape" : completed ? `stage-${stage}` : "";
    const cueKey = `${campaign.dataset.theaterStart || "untimed"}:${cue}`;
    let cuePlayed = false;

    function update() {
      if (signal.aborted) return;
      const active = optedIn && audio?.state === "running";
      labelButton(button, active ? "소리 끄기" : optedIn ? "소리 다시 켜기" : "소리 켜기", active);

      if (ambience && (escaped || stage !== ambienceStage)) {
        ambience.stop();
        ambience = null;
      }
      if (!active) return;
      if (!escaped && !ambience) {
        ambience = playAmbience(audio, master, stage);
        ambienceStage = stage;
      }
      if (cue && !cuePlayed && readPreference("last-cue") !== cueKey) {
        cuePlayed = true;
        savePreference("last-cue", cueKey);
        playCue(audio, master, escaped ? [392, 523, 659] : stage === "0" ? [261, 392] : [329, 494]);
      }
    }

    function resume() {
      if (!optedIn) return;
      try {
        if (!audio) {
          audio = new Audio();
          master = audio.createGain();
          master.connect(audio.destination);
          audio.addEventListener("statechange", update, {signal});
        }
        master.gain.value = 1;
        if (audio.state === "running") update();
        else audio.resume().then(update, update);
      } catch {
        update();
      }
    }

    button.addEventListener("click", () => {
      if (optedIn && audio?.state === "running") {
        optedIn = false;
        savePreference("sound", "off");
        master.gain.value = 0;
        audio.suspend().catch(() => {});
        update();
      } else {
        optedIn = true;
        savePreference("sound", "on");
        resume();
        update();
      }
    });

    function resumeAfterGesture(event) {
      if (optedIn && audio?.state !== "running" && !button.contains(event.target)) resume();
    }

    campaign.addEventListener("pointerdown", resumeAfterGesture);
    campaign.addEventListener("keydown", resumeAfterGesture);
    audio?.addEventListener("statechange", update, {signal});
    window.addEventListener("pagehide", () => audio?.suspend().catch(() => {}), {signal});
    window.addEventListener("pageshow", event => { if (event.persisted) resume(); }, {signal});
    update();
    resume();
  }

  function mountCampaign() {
    controls = new AbortController();
    const {signal} = controls;
    mountClock(signal);
    updateFullscreen();
    mountSound(signal);
    document.dispatchEvent(new CustomEvent("theater:mount", {detail: {campaign, signal}}));
  }

  bindFullscreen();
  if (window.fetch) document.addEventListener("submit", replaceCampaign);
  mountCampaign();
})();

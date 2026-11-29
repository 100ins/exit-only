(() => {
  const campaign = document.querySelector(".solo-campaign-theater[data-solo-campaign]");
  if (!campaign) return;

  const storagePrefix = "night-archive:theater-demo:";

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

  function mountClock() {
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
    if (!finished && campaign.dataset.soloFinished !== "true") window.setInterval(update, 1000);
  }

  function mountPresentation() {
    const page = document.documentElement;
    const button = campaign.querySelector("[data-theater-fullscreen]");
    let lastSubmit = -Infinity;
    let wasFullscreen = false;
    let active = readPreference("presentation") === "on";
    if (button) button.hidden = false;

    function update() {
      page.classList.toggle("theater-presentation", active);
      if (button) labelButton(button, active ? "시연 화면 닫기" : "시연 화면", active);
    }

    function setActive(next) {
      active = next;
      savePreference("presentation", active ? "on" : "off");
      update();
    }

    function closePresentation() {
      setActive(false);
      if (document.fullscreenElement === page) document.exitFullscreen?.().catch(() => {});
    }

    button?.addEventListener("click", () => {
      if (active) {
        closePresentation();
        return;
      }
      setActive(true);
      if (!document.fullscreenElement && document.fullscreenEnabled) {
        // The CSS presentation view stays available in embedded browsers.
        page.requestFullscreen?.().catch(() => {});
      }
    });

    document.addEventListener("keydown", event => {
      if (active && event.key === "Escape" && !event.defaultPrevented) closePresentation();
    });

    campaign.addEventListener("submit", event => {
      if (!event.defaultPrevented) lastSubmit = performance.now();
    });

    document.addEventListener("fullscreenchange", () => {
      const entered = document.fullscreenElement === page;
      if (wasFullscreen && !entered && !document.hidden && performance.now() - lastSubmit > 3000) {
        setActive(false);
      }
      wasFullscreen = entered;
    });

    update();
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
      hum.start();
      return;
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
    rain.start();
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

  function mountSound() {
    const button = campaign.querySelector("[data-theater-sound]");
    const Audio = window.AudioContext || window.webkitAudioContext;
    if (!button || !Audio) return;

    button.hidden = false;
    const stage = campaign.dataset.soloStage || "0";
    const escaped = campaign.dataset.soloFinished === "true";
    const completed = campaign.dataset.soloSolved === "true";
    const cue = escaped ? "escape" : completed ? `stage-${stage}` : "";
    const cueKey = `${campaign.dataset.theaterStart || "untimed"}:${cue}`;
    let optedIn = readPreference("sound") === "on";
    let audio;
    let master;
    let ambienceStarted = false;
    let cuePlayed = false;

    function update() {
      const active = optedIn && audio?.state === "running";
      labelButton(button, active ? "소리 끄기" : optedIn ? "소리 다시 켜기" : "소리 켜기", active);
      if (!active) return;

      if (!escaped && !ambienceStarted) {
        playAmbience(audio, master, stage);
        ambienceStarted = true;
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
          audio.addEventListener("statechange", update);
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
    window.addEventListener("pagehide", () => audio?.suspend().catch(() => {}));
    window.addEventListener("pageshow", event => { if (event.persisted) resume(); });
    update();
    resume();
  }

  mountClock();
  mountPresentation();
  mountSound();
})();

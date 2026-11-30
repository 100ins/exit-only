function mountTheaterRecordings(campaign, signal) {
  const board = campaign.querySelector('[data-theater-recordings]');
  const shift = board?.querySelector('[data-recording-shift]');
  if (!shift) return;

  const recordings = JSON.parse(board.querySelector('[data-recording-cues]').textContent);
  const buttons = [...board.querySelectorAll('[data-recording-play]')];
  const marks = [...board.querySelectorAll('[data-recording-track="1"] [data-recording-cue]')];
  const steps = [...board.querySelectorAll('[data-recording-step]')];
  const output = board.querySelector('[data-recording-offset]');
  const labels = {rain: '빗소리', bell: '짧은 종', double: '짧은 종 두 번', voice: '목소리'};
  const Audio = window.AudioContext || window.webkitAudioContext;
  let audio;
  let activeButton = null;
  let sources = [];
  let playbackTimer;

  function render() {
    const offset = shift.valueAsNumber;
    const position = offset === 0 ? '기준 위치' : (offset < 0 ? '왼쪽 ' : '오른쪽 ') + Math.abs(offset) + '칸';
    output.value = position;
    shift.setAttribute('aria-valuetext', position);
    steps.forEach(button => {
      const next = offset + Number(button.dataset.recordingStep);
      button.disabled = next < Number(shift.min) || next > Number(shift.max);
    });
    marks.forEach(mark => {
      const tick = Number(mark.dataset.recordingCue) + offset;
      mark.style.setProperty('--cue-column', tick + 3);
      mark.querySelector('[data-recording-mark]').textContent = tick + '번 눈금, ' + labels[mark.dataset.signal];
    });
  }

  function stopPlayback() {
    window.clearTimeout(playbackTimer);
    sources.forEach(source => source.stop());
    sources = [];
    if (activeButton) {
      activeButton.textContent = '듣기';
      activeButton.setAttribute('aria-pressed', 'false');
    }
    activeButton = null;
  }

  function tone(start, frequency, duration, volume, shape = 'sine') {
    const oscillator = audio.createOscillator();
    const gain = audio.createGain();
    oscillator.type = shape;
    oscillator.frequency.value = frequency;
    gain.gain.setValueAtTime(volume, start);
    gain.gain.exponentialRampToValueAtTime(.0001, start + duration);
    oscillator.connect(gain).connect(audio.destination);
    oscillator.start(start);
    oscillator.stop(start + duration);
    sources.push(oscillator);
  }

  function rain(start, duration) {
    const buffer = audio.createBuffer(1, Math.floor(audio.sampleRate * duration), audio.sampleRate);
    const samples = buffer.getChannelData(0);
    let previous = 0;
    for (let index = 0; index < samples.length; index++) {
      previous = .88 * previous + .12 * (Math.random() * 2 - 1);
      samples[index] = previous * .2;
    }
    const source = audio.createBufferSource();
    source.buffer = buffer;
    source.connect(audio.destination);
    source.start(start);
    sources.push(source);
  }

  async function play(button, index) {
    const wasPlaying = button === activeButton;
    stopPlayback();
    if (wasPlaying) return;
    activeButton = button;
    button.textContent = '정지';
    button.setAttribute('aria-pressed', 'true');
    try {
      audio ||= new Audio();
      await audio.resume();
      if (activeButton !== button) return;
      const start = audio.currentTime + .06;
      const cues = recordings[index].cues;
      const duration = (cues.at(-1)[0] + 1) * .38;
      rain(start, duration);
      cues.forEach(([tick, signal]) => {
        const at = start + tick * .38;
        if (signal === 'bell' || signal === 'double') tone(at, 940, .16, .24);
        if (signal === 'double') tone(at + .15, 940, .16, .24);
        if (signal === 'voice') {
          tone(at, 132, .38, .09, 'triangle');
          tone(at + .19, 173, .34, .07, 'triangle');
        }
      });
      playbackTimer = window.setTimeout(stopPlayback, (duration + .35) * 1000);
    } catch {
      if (activeButton === button) stopPlayback();
    }
  }

  shift.addEventListener('input', render);
  steps.forEach(button => button.addEventListener('click', () => {
    shift.stepUp(Number(button.dataset.recordingStep));
    render();
  }));
  buttons.forEach((button, index) => {
    button.disabled = !Audio;
    button.setAttribute('aria-pressed', 'false');
    button.addEventListener('click', () => play(button, index));
  });
  window.addEventListener('pagehide', stopPlayback, {signal});
  signal.addEventListener('abort', () => {
    stopPlayback();
    audio?.close().catch(() => {});
  }, {once: true});
  render();
}

document.addEventListener('theater:mount', ({detail: {campaign, signal}}) => mountTheaterRecordings(campaign, signal));

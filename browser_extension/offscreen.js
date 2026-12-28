/**
 * HyperDM Offscreen Live Tab Audio Listener & Smart Dubbing Mixer (v2.9.0)
 * - Captures exact digital audio output of the active browser tab via chrome.tabCapture streamId
 * - Routes original video audio through a Web Audio GainNode to speakers so audio NEVER mutes
 * - Runs lightweight RMS Voice Activity Detection (VAD) and slices 4s speech chunks
 * - Sends speech chunks to background.js -> HyperDM Whisper ASR + Translator + TTS
 * - Ducks original video volume smoothly to 18% while playing translated AI voice-over!
 */
let mediaStream = null;
let audioCtx = null;
let gainNode = null;
let analyser = null;
let recorder = null;
let running = false;
let currentTabId = null;
let targetLang = "device";
let voiceGender = "female";
let speakEnabled = true;
let chunkPeakRms = 0;
let rmsTimer = null;
let sliceTimer = null;
let inFlight = false;

// Voice-over playback queue with smooth GainNode ducking
const dubQueue = [];
let currentDubAudio = null;
let playingDub = false;

function duckOriginalAudio(duck) {
  if (!gainNode || !audioCtx) return;
  try {
    const now = audioCtx.currentTime;
    gainNode.gain.cancelScheduledValues(now);
    gainNode.gain.setTargetAtTime(duck ? 0.18 : 1.0, now, 0.12);
  } catch {}
}

function playNextDub() {
  if (!speakEnabled || !dubQueue.length) {
    playingDub = false;
    duckOriginalAudio(false);
    return;
  }
  playingDub = true;
  const dataUrl = dubQueue.shift();
  duckOriginalAudio(true);
  try {
    const a = new Audio(dataUrl);
    currentDubAudio = a;
    a.volume = 1.0;
    const finish = () => {
      if (currentDubAudio === a) currentDubAudio = null;
      playNextDub();
    };
    a.onended = finish;
    a.onerror = finish;
    a.play().catch(finish);
  } catch {
    playNextDub();
  }
}

function enqueueDubAudio(dataUrl) {
  if (!speakEnabled || !dataUrl) return;
  // Keep queue short (max 2 pending lines) so live dubbing never falls far behind video!
  while (dubQueue.length >= 2) dubQueue.shift();
  dubQueue.push(dataUrl);
  if (!playingDub) playNextDub();
}

function stopDubPlayback() {
  dubQueue.length = 0;
  if (currentDubAudio) {
    try { currentDubAudio.pause(); } catch {}
    currentDubAudio = null;
  }
  playingDub = false;
  duckOriginalAudio(false);
}

function blobToBase64(blob) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onloadend = () => resolve(String(reader.result || ""));
    reader.onerror = reject;
    reader.readAsDataURL(blob);
  });
}

function startSegmentRecorder() {
  if (!running || !mediaStream) return;
  const chunks = [];
  chunkPeakRms = 0;
  let mime = "audio/webm;codecs=opus";
  if (!MediaRecorder.isTypeSupported(mime)) mime = "audio/webm";
  try {
    recorder = new MediaRecorder(mediaStream, MediaRecorder.isTypeSupported(mime) ? { mimeType: mime } : undefined);
  } catch {
    recorder = new MediaRecorder(mediaStream);
  }

  recorder.ondataavailable = (e) => {
    if (e.data && e.data.size > 0) chunks.push(e.data);
  };

  recorder.onstop = async () => {
    const peak = chunkPeakRms;
    if (running) startSegmentRecorder(); // Immediately start next 4s window with zero gap!
    if (!chunks.length || peak < 0.008 || inFlight) return;
    const blob = new Blob(chunks, { type: mime });
    if (blob.size < 1800) return;

    inFlight = true;
    try {
      const b64 = await blobToBase64(blob);
      chrome.runtime.sendMessage(
        {
          type: "HYPERTR_ASR_CHUNK",
          tabId: currentTabId,
          audio_b64: b64,
          target_lang: targetLang,
          gender: voiceGender,
          include_tts: speakEnabled,
          browser_locale: navigator.languages ? navigator.languages.join(",") : navigator.language,
        },
        (res) => {
          inFlight = false;
          if (chrome.runtime.lastError || !res?.ok) return;
          if (res.has_speech && !res.same_language && res.audio_data_url && speakEnabled) {
            enqueueDubAudio(res.audio_data_url);
          }
        }
      );
    } catch {
      inFlight = false;
    }
  };

  try {
    recorder.start();
    sliceTimer = setTimeout(() => {
      if (recorder && recorder.state === "recording") {
        try { recorder.stop(); } catch {}
      }
    }, 3800);
  } catch {}
}

async function startCapture(msg) {
  stopCapture();
  currentTabId = msg.tabId;
  targetLang = msg.targetLang || "device";
  voiceGender = msg.gender || "female";
  speakEnabled = msg.speak !== false;

  mediaStream = await navigator.mediaDevices.getUserMedia({
    audio: {
      mandatory: {
        chromeMediaSource: "tab",
        chromeMediaSourceId: msg.streamId,
      },
    },
    video: false,
  });

  // Route tab audio cleanly to speakers via GainNode so user still hears video!
  audioCtx = new AudioContext();
  const source = audioCtx.createMediaStreamSource(mediaStream);
  gainNode = audioCtx.createGain();
  gainNode.gain.value = 1.0;
  analyser = audioCtx.createAnalyser();
  analyser.fftSize = 1024;
  source.connect(analyser);
  source.connect(gainNode);
  gainNode.connect(audioCtx.destination);

  const timeBuf = new Float32Array(analyser.fftSize);
  rmsTimer = setInterval(() => {
    if (!analyser) return;
    analyser.getFloatTimeDomainData(timeBuf);
    let sum = 0;
    for (let i = 0; i < timeBuf.length; i++) sum += timeBuf[i] * timeBuf[i];
    const rms = Math.sqrt(sum / timeBuf.length);
    if (rms > chunkPeakRms) chunkPeakRms = rms;
  }, 150);

  running = true;
  mediaStream.getTracks().forEach((t) => {
    t.onended = () => {
      stopCapture();
      chrome.runtime.sendMessage({ type: "OFFSCREEN_CAPTURE_ENDED", tabId: currentTabId }, () => { void chrome.runtime.lastError; });
    };
  });
  startSegmentRecorder();
}

function stopCapture() {
  running = false;
  inFlight = false;
  if (sliceTimer) { clearTimeout(sliceTimer); sliceTimer = null; }
  if (rmsTimer) { clearInterval(rmsTimer); rmsTimer = null; }
  if (recorder && recorder.state !== "inactive") {
    try { recorder.stop(); } catch {}
  }
  recorder = null;
  stopDubPlayback();
  if (mediaStream) {
    mediaStream.getTracks().forEach((t) => { try { t.stop(); } catch {} });
    mediaStream = null;
  }
  if (audioCtx) {
    try { audioCtx.close(); } catch {}
    audioCtx = null;
  }
  gainNode = null;
  analyser = null;
}

chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  if (msg.target !== "offscreen") return;
  if (msg.type === "OFFSCREEN_START_TAB_ASR") {
    startCapture(msg)
      .then(() => sendResponse({ ok: true }))
      .catch((e) => sendResponse({ ok: false, error: e?.message || String(e) }));
    return true;
  }
  if (msg.type === "OFFSCREEN_STOP_TAB_ASR") {
    stopCapture();
    sendResponse({ ok: true });
    return false;
  }
  if (msg.type === "OFFSCREEN_UPDATE_OPTS") {
    if (msg.targetLang) targetLang = msg.targetLang;
    if (msg.gender) voiceGender = msg.gender;
    if (typeof msg.speak === "boolean") {
      speakEnabled = msg.speak;
      if (!speakEnabled) stopDubPlayback();
    }
    sendResponse({ ok: true });
    return false;
  }
});

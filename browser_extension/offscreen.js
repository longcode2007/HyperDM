/**
 * HyperDM Offscreen Live Tab Audio Listener & Word-Synced Neural Dubbing Mixer (v2.9.5)
 * - Captures exact digital audio output of active tab via chrome.tabCapture
 * - Routes original video audio through Web Audio GainNode so audio NEVER mutes
 * - Smart PAUSE-AWARE Speech Endpointing (cuts on natural breath pauses, NEVER mid-word!)
 * - Passes rolling context (previous_text) for sharper Whisper recognition & natural translation
 * - Broadcasts 45ms WordBoundary karaoke sync events so subtitles highlight word-by-word with the narrator!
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

// Smart pause-aware speech endpointing state
let segStartTs = 0;
let segHadSpeech = false;
let segLastVoiceTs = 0;
let segPeakRms = 0;
let vadTimer = null;
let inFlight = false;
let lastRecognizedText = "";

// Neural dubbing playback queue + karaoke word-sync broadcast
const dubQueue = []; // { audio_data_url, word_timings, duration_ms, original, translated, detected_lang, target_lang }
let currentDubAudio = null;
let dubSyncTimer = null;
let playingDub = false;

function duckOriginalAudio(duck) {
  if (!gainNode || !audioCtx) return;
  try {
    const now = audioCtx.currentTime;
    gainNode.gain.cancelScheduledValues(now);
    gainNode.gain.setTargetAtTime(duck ? 0.16 : 1.0, now, 0.1);
  } catch {}
}

function sendDubSync(item, currentMs, phase) {
  if (!currentTabId) return;
  chrome.runtime.sendMessage(
    {
      type: "HYPERTR_OFFSCREEN_SUB_SYNC",
      tabId: currentTabId,
      phase,
      current_ms: currentMs,
      duration_ms: item.duration_ms || 0,
      word_timings: item.word_timings || [],
      original: item.original || "",
      translated: item.translated || "",
      detected_lang: item.detected_lang || "",
      target_lang: item.target_lang || targetLang,
      same_language: !!item.same_language,
    },
    () => { void chrome.runtime.lastError; }
  );
}

function playNextDub() {
  if (dubSyncTimer) { clearInterval(dubSyncTimer); dubSyncTimer = null; }
  if (!speakEnabled || !dubQueue.length) {
    playingDub = false;
    duckOriginalAudio(false);
    return;
  }
  playingDub = true;
  const item = dubQueue.shift();
  duckOriginalAudio(true);
  sendDubSync(item, 0, "start");

  try {
    const a = new Audio(item.audio_data_url);
    currentDubAudio = a;
    a.volume = 1.0;
    a.preservesPitch = true;
    // Slight natural speed-up if another sentence is already queued so dubbing stays on beat!
    a.playbackRate = dubQueue.length > 0 ? 1.15 : 1.04;

    dubSyncTimer = setInterval(() => {
      if (!currentDubAudio || currentDubAudio.paused) return;
      sendDubSync(item, Math.round(currentDubAudio.currentTime * 1000), "progress");
    }, 45);

    const finish = () => {
      if (dubSyncTimer) { clearInterval(dubSyncTimer); dubSyncTimer = null; }
      if (currentDubAudio === a) currentDubAudio = null;
      sendDubSync(item, item.duration_ms || 99999, "end");
      playNextDub();
    };
    a.onended = finish;
    a.onerror = finish;
    a.play().catch(finish);
  } catch {
    playNextDub();
  }
}

function enqueueDubItem(item) {
  if (!speakEnabled || !item?.audio_data_url) return;
  while (dubQueue.length >= 2) dubQueue.shift();
  dubQueue.push(item);
  if (!playingDub) playNextDub();
}

function stopDubPlayback() {
  if (dubSyncTimer) { clearInterval(dubSyncTimer); dubSyncTimer = null; }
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
  segStartTs = Date.now();
  segHadSpeech = false;
  segLastVoiceTs = 0;
  segPeakRms = 0;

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
    const hadVoice = segHadSpeech && segPeakRms >= 0.009;
    if (running) startSegmentRecorder(); // Seamlessly begin next phrase window
    if (!chunks.length || !hadVoice || inFlight) return;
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
          previous_text: lastRecognizedText,
          browser_locale: navigator.languages ? navigator.languages.join(",") : navigator.language,
        },
        (res) => {
          inFlight = false;
          if (chrome.runtime.lastError || !res?.ok || !res.has_speech) return;
          if (res.original) lastRecognizedText = res.original.slice(-140);
          if (!res.same_language && res.audio_data_url && speakEnabled) {
            enqueueDubItem(res);
          }
        }
      );
    } catch {
      inFlight = false;
    }
  };

  try {
    recorder.start();
  } catch {}
}

async function startCapture(msg) {
  stopCapture();
  currentTabId = msg.tabId;
  targetLang = msg.targetLang || "device";
  voiceGender = msg.gender || "female";
  speakEnabled = msg.speak !== false;
  lastRecognizedText = "";

  mediaStream = await navigator.mediaDevices.getUserMedia({
    audio: {
      mandatory: {
        chromeMediaSource: "tab",
        chromeMediaSourceId: msg.streamId,
      },
    },
    video: false,
  });

  // Route tab audio cleanly to speakers via GainNode so user always hears original video!
  audioCtx = new AudioContext();
  const source = audioCtx.createMediaStreamSource(mediaStream);
  gainNode = audioCtx.createGain();
  gainNode.gain.value = 1.0;
  analyser = audioCtx.createAnalyser();
  analyser.fftSize = 1024;
  source.connect(analyser);
  source.connect(gainNode);
  gainNode.connect(audioCtx.destination);

  // Real-Time Pause-Aware Speech Endpointing (checks RMS every 100ms)
  const timeBuf = new Float32Array(analyser.fftSize);
  vadTimer = setInterval(() => {
    if (!running || !analyser || !recorder || recorder.state !== "recording") return;
    analyser.getFloatTimeDomainData(timeBuf);
    let sum = 0;
    for (let i = 0; i < timeBuf.length; i++) sum += timeBuf[i] * timeBuf[i];
    const rms = Math.sqrt(sum / timeBuf.length);
    const now = Date.now();
    const elapsed = now - segStartTs;

    if (rms > segPeakRms) segPeakRms = rms;
    if (rms > 0.011) {
      segHadSpeech = true;
      segLastVoiceTs = now;
    }

    // Cut cleanly at natural speech pause (420ms silence after >=1.6s speech) OR max 5.2s phrase window
    const silenceAfterSpeech = segHadSpeech && segLastVoiceTs > 0 && (now - segLastVoiceTs) >= 420 && elapsed >= 1600;
    const hitMaxWindow = elapsed >= 5200;
    // If pure silence for 3.5s, reset recorder cleanly to keep buffers lean
    const pureSilenceReset = !segHadSpeech && elapsed >= 3500;

    if (silenceAfterSpeech || hitMaxWindow || pureSilenceReset) {
      try { recorder.stop(); } catch {}
    }
  }, 100);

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
  if (vadTimer) { clearInterval(vadTimer); vadTimer = null; }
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

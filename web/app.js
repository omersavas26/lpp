/* LPP (Language Practice Partner) front-end. No build step: plain JS. Strings go through t() (i18n.js). */
"use strict";

const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const api = async (path, opts = {}) => {
  const r = await fetch(path, {
    headers: { "Content-Type": "application/json" },
    ...opts,
    body: opts.body && typeof opts.body !== "string" ? JSON.stringify(opts.body) : opts.body,
  });
  if (!r.ok) throw new Error(`${r.status} ${await r.text()}`);
  return r.json();
};
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const fmtDate = (t) => (t ? new Date(t * 1000).toLocaleString() : "");

/* ------------------------------------------------------------ tabs */
$$(".tab").forEach((b) =>
  b.addEventListener("click", () => {
    $$(".tab").forEach((x) => x.classList.toggle("active", x === b));
    $$(".panel").forEach((p) => p.classList.toggle("active", p.id === "tab-" + b.dataset.tab));
    if (b.dataset.tab === "sessions") loadSessions();
    if (b.dataset.tab === "memory") loadMemory();
    if (b.dataset.tab === "settings") loadSettings();
  })
);
const showTab = (name) => $(`.tab[data-tab="${name}"]`).click();
const lsGet = (k) => { try { return localStorage.getItem(k); } catch (_) { return null; } };
const lsSet = (k, v) => { try { localStorage.setItem(k, v); } catch (_) {} };

/* ------------------------------------------------------------ interface language */
$("#uiLang").value = UI_LANG;
applyI18n();
$("#uiLang").addEventListener("change", (e) => {
  setUiLang(e.target.value);
  setState(T.state); // refresh the orb label
  if ($("#tab-sessions").classList.contains("active")) loadSessions();
  if ($("#tab-memory").classList.contains("active")) loadMemory();
  if ($("#tab-settings").classList.contains("active")) loadSettings();
});

/* ------------------------------------------------------------ theme */
$("#themeSelect").value = document.documentElement.dataset.theme;
$("#themeSelect").addEventListener("change", (e) => {
  document.documentElement.dataset.theme = e.target.value;
  lsSet("ep.theme", e.target.value);
});

/* ------------------------------------------------------------ voice speed (applies from the next sentence) */
const showSpeed = (v) => { $("#speedRange").value = v; $("#speedVal").textContent = Number(v).toFixed(2) + "×"; };
$("#speedRange").addEventListener("input", (e) => showSpeed(e.target.value));
$("#speedRange").addEventListener("change", (e) =>
  api("/api/settings", { method: "PUT", body: { settings: { tts: { speed: Number(e.target.value) } } } }).catch(() => {}));

/* ------------------------------------------------------------ live stats */
const ST = { start: 0, words: 0, voiceWords: 0, speechSec: 0, mistakes: 0, tokens: 0, total: null, timer: 0 };
const pad2 = (n) => String(n).padStart(2, "0");
const fmtDur = (s) => { s = Math.floor(s); const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60); return h ? `${h}:${pad2(m)}:${pad2(s % 60)}` : `${m}:${pad2(s % 60)}`; };
const fmtHours = (s) => (s < 3600 ? `${Math.round(s / 60)} min` : `${(s / 3600).toFixed(1)} h`);
const fmtNum = (n) => (n >= 1e6 ? (n / 1e6).toFixed(1) + "M" : n >= 1e3 ? (n / 1e3).toFixed(1) + "k" : String(n));
const sessionSec = () => (ST.start ? (Date.now() - ST.start) / 1000 : 0);

function renderStats() {
  $("#st-time").textContent = fmtDur(sessionSec());
  $("#st-words").textContent = ST.words;
  $("#st-wpm").textContent = ST.speechSec >= 5 ? `${Math.round(ST.voiceWords / (ST.speechSec / 60))} wpm` : "";
  $("#st-mistakes").textContent = ST.mistakes;
  $("#st-tokens").textContent = fmtNum(ST.tokens);
  $("#st-total").textContent = ST.total == null ? "–" : fmtHours(ST.total + sessionSec());
}
function statsStart() {
  Object.assign(ST, { start: Date.now(), words: 0, voiceWords: 0, speechSec: 0, mistakes: 0, tokens: 0 });
  clearInterval(ST.timer);
  ST.timer = setInterval(renderStats, 1000);
  renderStats();
}
function statsStop() {
  clearInterval(ST.timer);
  if (ST.total != null) ST.total += sessionSec(); // fold this session into the total, freeze the clock
  $("#st-time").textContent = fmtDur(sessionSec());
  ST.start = 0;
}

/* CPU/RAM meters: one tiny request every 3 s, only while the Talk tab is on screen. */
function meter(id, pct) {
  const el = $(id);
  el.style.width = Math.min(100, pct) + "%";
  el.className = pct > 90 ? "crit" : pct > 70 ? "hot" : "";
}
async function pollResources(first = false) {
  if (!first && (document.hidden || !$("#tab-talk").classList.contains("active"))) return;
  try {
    const s = await api("/api/stats" + (first ? "?totals=1" : ""));
    if (s.totals) { ST.total = s.totals.talk_seconds; renderStats(); }
    $("#st-cpu").textContent = Math.round(s.cpu) + "%";
    meter("#st-cpu-bar", s.cpu);
    $("#st-ram").textContent = s.app_mb + " MB";
    meter("#st-ram-bar", s.ram_used_pct);
    $("#st-sys-box").title = t("CPU: computer {c}%, this app {a}%\nRAM: this app {m} MB; computer {p}% used, {f} MB free\n(bars show the whole computer)",
      { c: Math.round(s.cpu), a: s.app_cpu, m: s.app_mb, p: Math.round(s.ram_used_pct), f: s.ram_free_mb });
  } catch (_) {}
}
pollResources(true);
setInterval(pollResources, 3000);

/* ============================================================ TALK */
const T = {
  ws: null, vad: null, ctx: null, running: false, muted: false,
  resumeId: null, sessionId: null,
  currentRid: 0, droppedRids: new Set(),
  sources: [], nextTime: 0, pendingAudio: 0, replyDone: true,
  assistantEl: null, state: "idle",
};

function setState(state, text) {
  T.state = state;
  const orb = $("#orb");
  orb.className = "orb " + state;
  if (state !== "listening" && state !== "user-speaking") orb.style.setProperty("--level", 0);
  $("#orbLabel").textContent = t(state === "idle" ? "Start" : "End");
  if (text !== undefined) $("#status").textContent = text;
}

function addMsg(role, text, extra = "") {
  const el = document.createElement("div");
  el.className = `msg ${role}`;
  el.textContent = text;
  el.dir = "auto"; // right-to-left for Arabic and friends
  if (extra) el.insertAdjacentHTML("beforeend", `<span class="meta">${esc(extra)}</span>`);
  $("#transcript").appendChild(el);
  $("#transcript").scrollTop = 1e9;
  return el;
}

$("#showTranscript").addEventListener("change", (e) => $("#transcript").classList.toggle("hidden", !e.target.checked));

$("#orb").addEventListener("click", () => (T.running ? endSession() : startSession(T.resumeId)));
$("#resumeCancel").addEventListener("click", () => { T.resumeId = null; $("#resumeBanner").classList.add("hidden"); });
$("#muteBtn").addEventListener("click", async () => {
  if (!T.vad) return;
  T.muted = !T.muted;
  if (T.muted) await T.vad.pause(); else await T.vad.start();
  $("#muteBtn").textContent = t(T.muted ? "Unmute mic" : "Mute mic");
  if (T.state === "listening") setState("listening", t(T.muted ? "Mic muted. Type below, or unmute." : "Listening…"));
});
$("#textForm").addEventListener("submit", (e) => {
  e.preventDefault();
  const v = $("#textInput").value.trim();
  if (!v || !T.ws) return;
  stopPlayback(true);
  T.ws.send(JSON.stringify({ type: "text", text: v }));
  $("#textInput").value = "";
});

async function startSession(resumeId) {
  if (T.running) return;
  T.running = true;
  setState("thinking", t("Connecting…"));
  $("#transcript").innerHTML = "";
  $("#agents").innerHTML = "";
  summaryCard().classList.add("hidden");
  statsStart();
  T.ctx = T.ctx || new (window.AudioContext || window.webkitAudioContext)();
  await T.ctx.resume();
  api("/api/models/preload", { method: "POST" }).catch(() => {});
  keepAwake(true);

  T.retries = 0;
  connectWs(resumeId, false);

  try {
    await startVAD();
  } catch (err) {
    console.error(err);
    $("#status").textContent = t("Microphone unavailable ({e}). You can still type.", { e: err.message });
  }
  $("#textInput").disabled = false;
  $("#textSend").disabled = false;
  $("#muteBtn").disabled = !T.vad;
}

/* One websocket = one live session on the server. If it drops mid-session (server restart, network blip, proxy)
   we reconnect by ourselves and continue the SAME session (history comes back from the database), no greeting. */
function connectWs(resumeId, reconnect) {
  const proto = location.protocol === "https:" ? "wss" : "ws";
  const ws = new WebSocket(`${proto}://${location.host}/ws`);
  ws.binaryType = "arraybuffer";
  T.ws = ws;
  let opened = false;
  ws.onopen = () => { opened = true; ws.send(JSON.stringify({ type: "start", session_id: resumeId || null, reconnect })); };
  ws.onmessage = (ev) => {
    if (typeof ev.data !== "string") return onAudio(ev.data);
    const m = JSON.parse(ev.data);
    if (m.type === "session") T.retries = 0;
    onEvent(m);
  };
  ws.onclose = () => {
    if (!T.running || T.ws !== ws) return;
    const sid = T.sessionId || resumeId;
    if (!sid || T.retries >= 6) return cleanup(t(opened ? "Disconnected." : "Could not connect to the server."));
    stopPlayback(true);
    const wait = Math.min(1000 * 2 ** T.retries, 10000);
    T.retries++;
    setState("thinking", t("Connection lost. Reconnecting…"));
    setTimeout(() => { if (T.running && T.ws === ws) { $("#transcript").innerHTML = ""; connectWs(sid, true); } }, wait);
  };
}

/* Keep the tab alive while a session runs: a Web Lock stops Chrome/Edge from freezing or discarding it in the
   background, a Wake Lock stops the screen from sleeping (the browser drops it when the tab is hidden, so it is
   re-acquired when the tab comes back). The WebSocket + live mic also exempt the tab from throttling. */
const KA = { release: null, wake: null, osc: null, timer: null, pong: 0 };
/* Browsers freeze or throttle a tab that looks idle (memory pressure, background). Besides the locks above we
   (1) play an inaudible tone so the tab counts as "playing audio", (2) ping the server every 8 s so the socket
   is never idle, and (3) every 4 s check that the audio context and the microphone are still alive and revive them. */
function keepAlive(on) {
  clearInterval(KA.timer); KA.timer = null;
  try { KA.osc?.stop(); } catch (_) {}
  KA.osc = null;
  if (!on || !T.ctx) return;
  try {
    const o = T.ctx.createOscillator(), g = T.ctx.createGain();
    o.frequency.value = 30; g.gain.value = 0.0004;
    o.connect(g); g.connect(T.ctx.destination); o.start(); KA.osc = o;
  } catch (_) {}
  KA.pong = Date.now();
  let n = 0;
  KA.timer = setInterval(async () => {
    if (!T.running) return;
    if (T.ctx && T.ctx.state !== "running") { try { await T.ctx.resume(); } catch (_) {} }
    const tr = T.vad?.stream?.getAudioTracks?.()[0];
    if (T.vad && tr && tr.readyState === "ended" && !KA.fixing) {
      KA.fixing = true; // the OS/browser took the microphone away: take it back
      try { await T.vad.destroy(); } catch (_) {}
      T.vad = null;
      try { await startVAD(); if (T.muted) await T.vad.pause(); } catch (_) {}
      KA.fixing = false;
    }
    if (T.ws && T.ws.readyState === 1 && n++ % 2 === 0) {
      T.ws.send(JSON.stringify({ type: "ping" }));
      if (Date.now() - KA.pong > 45000) { try { T.ws.close(); } catch (_) {} } // silent socket = dead: say so
    }
  }, 4000);
}
async function keepAwake(on) {
  keepAlive(on);
  if (!on) {
    KA.release?.(); KA.release = null;
    try { await KA.wake?.release(); } catch (_) {}
    KA.wake = null;
    return;
  }
  if (navigator.locks && !KA.release) {
    navigator.locks.request("lpp-session", () => new Promise((res) => { KA.release = res; })).catch(() => {});
  }
  try { if (navigator.wakeLock && !KA.wake) { KA.wake = await navigator.wakeLock.request("screen"); KA.wake.addEventListener("release", () => { KA.wake = null; }); } } catch (_) {}
}
document.addEventListener("visibilitychange", async () => {
  if (document.hidden || !T.running) return;
  keepAwake(true);
  try { await T.ctx?.resume(); } catch (_) {}
});

/* Input source: any microphone the OS exposes, picked here (remembered per machine). */
const micConstraints = () => {
  const id = $("#micSelect").value;
  return { audio: { deviceId: id ? { exact: id } : undefined, channelCount: 1, echoCancellation: true, autoGainControl: true, noiseSuppression: true } };
};
const getMic = () => navigator.mediaDevices.getUserMedia(micConstraints());
async function listMics() {
  if (!navigator.mediaDevices?.enumerateDevices) return;
  const saved = lsGet("ep.mic") || "";
  const mics = (await navigator.mediaDevices.enumerateDevices()).filter((d) => d.kind === "audioinput" && d.deviceId && d.deviceId !== "default");
  $("#micSelect").innerHTML = `<option value="">${esc(t("System default"))}</option>` +
    mics.map((d, i) => `<option value="${esc(d.deviceId)}">${esc(d.label || "Microphone " + (i + 1))}</option>`).join("");
  $("#micSelect").value = mics.some((d) => d.deviceId === saved) ? saved : "";
}
$("#micSelect").addEventListener("change", async () => {
  lsSet("ep.mic", $("#micSelect").value);
  if (T.running && T.vad) { // switch live
    try { await T.vad.destroy(); } catch (_) {}
    T.vad = null;
    try { await startVAD(); if (T.muted) await T.vad.pause(); } catch (e) { $("#status").textContent = t("Microphone unavailable ({e}).", { e: e.message }); }
  }
});
navigator.mediaDevices?.addEventListener?.("devicechange", listMics);
listMics();

async function startVAD() {
  T.vad = await vad.MicVAD.new({
    model: "v5",
    getStream: getMic,
    resumeStream: getMic,
    baseAssetPath: "/vendor/vad/",
    onnxWASMBasePath: "/vendor/ort/",
    startOnLoad: false,
    positiveSpeechThreshold: 0.5,
    negativeSpeechThreshold: 0.35,
    redemptionMs: 700,
    minSpeechMs: 250,
    preSpeechPadMs: 300,
    onSpeechStart: () => {
      if (isAssistantBusy() && !$("#bargeIn").checked) return;
      if (!isAssistantBusy()) setState("user-speaking", t("You're speaking…"));
    },
    onSpeechRealStart: () => {
      if (T.ws && T.ws.readyState === 1) T.ws.send(JSON.stringify({ type: "speech_start" }));
      if (isAssistantBusy()) {
        if (!$("#bargeIn").checked) return;
        interrupt();
      }
      setState("user-speaking", t("You're speaking…"));
    },
    onSpeechEnd: (audio) => {
      if (isAssistantBusy() && !$("#bargeIn").checked) return; // probably our own voice
      if (!T.ws || T.ws.readyState !== 1) return;
      setState("thinking", t("Got it…"));
      ST.speechSec += audio.length / 16000;
      T.ws.send(audio.buffer.slice(audio.byteOffset, audio.byteOffset + audio.byteLength));
    },
    onVADMisfire: () => { if (T.state === "user-speaking") setState("listening", t("Listening…")); },
    onFrameProcessed: (p) => {
      // The VAD already scores every frame; reuse it to let the orb breathe with your voice (no extra audio work).
      if (T.state === "listening" || T.state === "user-speaking") $("#orb").style.setProperty("--level", p.isSpeech.toFixed(2));
    },
  });
  await T.vad.start();
  listMics(); // labels become visible once permission is granted
}

const isAssistantBusy = () => T.state === "speaking" || (T.state === "thinking" && !T.replyDone);

function interrupt() {
  stopPlayback(true);
  if (T.ws && T.ws.readyState === 1) T.ws.send(JSON.stringify({ type: "interrupt" }));
}

function stopPlayback(dropCurrent) {
  T.sources.forEach((s) => { try { s.stop(); } catch (_) {} });
  T.sources = [];
  T.nextTime = 0;
  T.pendingAudio = 0;
  if (dropCurrent && T.currentRid) T.droppedRids.add(T.currentRid);
  T.replyDone = true;
}

async function onAudio(buf) {
  const dv = new DataView(buf);
  const hlen = dv.getUint32(0);
  const header = JSON.parse(new TextDecoder().decode(new Uint8Array(buf, 4, hlen)));
  if (T.droppedRids.has(header.rid) || header.rid < T.currentRid) return;
  const audioBytes = buf.slice(4 + hlen);
  T.pendingAudio++;
  let decoded;
  try {
    decoded = await T.ctx.decodeAudioData(audioBytes);
  } catch (e) {
    console.error("decode failed", e);
    T.pendingAudio--;
    return;
  }
  if (T.droppedRids.has(header.rid)) { T.pendingAudio--; return; }
  const src = T.ctx.createBufferSource();
  src.buffer = decoded;
  src.connect(T.ctx.destination);
  const start = Math.max(T.ctx.currentTime + 0.02, T.nextTime);
  src.start(start);
  T.nextTime = start + decoded.duration;
  T.sources.push(src);
  if (PIPE.cur && PIPE.cur !== "speaking") setStage({ name: "speaking" });
  setState("speaking", t("Speaking… (just talk to interrupt)"));
  src.onended = () => {
    T.sources = T.sources.filter((s) => s !== src);
    T.pendingAudio--;
    maybeBackToListening();
  };
}

function maybeBackToListening() {
  if (T.running && T.replyDone && T.pendingAudio <= 0 && T.sources.length === 0 && T.state !== "user-speaking") {
    setState("listening", t(T.muted ? "Mic muted." : "Listening…"));
  }
}

const agentState = {};
function renderAgents() {
  const errs = Object.entries(agentState).filter(([, s]) => s.state === "error" && s.error)
    .map(([n, s]) => `<div class="small agent-err">${esc(n)}: ${esc(s.error)}</div>`).join("");
  $("#agents").innerHTML = (Object.entries(agentState)
    .map(([n, s]) => `<span class="chip ${s.state}" title="${esc(s.error || "")}">${esc(n)} · ${esc(s.state)}</span>`)
    .join("") || `<span class="muted small">${esc(t("idle"))}</span>`) + errs;
}

/* What is the server waiting for right now? Driven by "stage" events; the active step counts up live. */
const PIPE = { cur: null, t0: 0, info: {}, done: {}, timer: null };
const PIPE_STEPS = [["stt", "Hearing you"], ["hold", "Waiting for you"], ["llm", "Model"], ["tool", "Tool"], ["voice", "Voice"]];
function setStage(m) {
  const now = performance.now();
  if (!PIPE.cur || PIPE.cur === "speaking" || m.name === "stt") PIPE.done = {};  // a new turn starts from zero
  else if (PIPE.cur !== m.name) PIPE.done[PIPE.cur] = (PIPE.done[PIPE.cur] || 0) + now - PIPE.t0;
  PIPE.cur = m.name === "idle" ? null : m.name;
  PIPE.t0 = now; PIPE.info = m;
  clearInterval(PIPE.timer);
  if (PIPE.cur && PIPE.cur !== "speaking") PIPE.timer = setInterval(renderPipe, 200);
  renderPipe();
}
function renderPipe() {
  const el = $("#pipe");
  const el_s = (performance.now() - PIPE.t0) / 1000;
  const shown = PIPE_STEPS.filter(([k]) => k !== "tool" || PIPE.cur === "tool" || PIPE.done.tool != null);
  if (!T.running || (!PIPE.cur && !Object.keys(PIPE.done).length)) { el.classList.add("hidden"); return; }
  el.classList.remove("hidden");
  const slow = PIPE.cur === "llm" && el_s > 8;
  el.innerHTML = shown.map(([k, label]) => {
    const active = PIPE.cur === k, d = PIPE.done[k];
    const name = k === "tool" && PIPE.info.name && active ? PIPE.info.name : t(label);
    const val = active ? (k === "hold" ? Math.max(0, (PIPE.info.wait_ms || 0) / 1000 - el_s) : el_s) : d != null ? d / 1000 : null;
    return `<span class="step ${active ? "active" + (slow ? " slow" : "") : d != null ? "done" : ""}">${esc(name)}${val != null ? " " + val.toFixed(1) + " s" : ""}</span>`;
  }).join("");
  // Say it in words too (this wins over the generic orb text while we are waiting on something).
  const msg = {
    stt: t("Transcribing what you said…"),
    hold: t("Waiting in case you are not finished…"),
    llm: t("Waiting for the model…") + (slow ? " " + t("It is slow: check Settings → Conversation LLM.") : ""),
    tool: t("Using {name}…", { name: PIPE.info.name || "" }),
    voice: t("Preparing the voice…"),
  }[PIPE.cur];
  if (msg && (T.state === "thinking" || T.state === "listening")) $("#status").textContent = msg;
}

function onEvent(m) {
  switch (m.type) {
    case "session":
      T.sessionId = m.session.id;
      if (m.totals) ST.total = m.totals.talk_seconds;
      for (const t of m.history || []) addMsg(t.role, t.text);
      if (m.reconnected) { addMsg("notice", t("Reconnected.")); setState("listening", t("Listening…")); }
      else if (m.resumed) addMsg("assistant", t("— continuing previous session —"));
      break;
    case "plan":
      $("#planText").textContent = m.session_plan || t("No plan (memory off or planner unavailable).");
      $("#planText").classList.toggle("muted", !m.session_plan);
      $("#memoryCard").textContent = m.memory_card || t("Nothing yet. Just chat; it learns as you talk.");
      break;
    case "status":
      if (m.state === "thinking") { T.currentRid = m.rid; T.replyDone = false; T.assistantEl = null; setState("thinking", t("Thinking…")); }
      else if (m.state === "transcribing") setState("thinking", t("Transcribing…"));
      else if (m.state === "summarizing") setState("thinking", t("Writing your session summary…"));
      else if (m.state === "listening") {
        T.replyDone = true;
        if (m.hold) setState("listening", t("Go on, I'm listening…"));
        else maybeBackToListening();
      }
      break;
    case "pong":
      KA.pong = Date.now();
      break;
    case "stage":
      setStage(m);
      break;
    case "user_text": {
      addMsg("user", m.text, m.stt_ms != null ? `STT ${m.stt_ms} ms` : "");
      const n = (m.text.match(/[\p{L}\p{N}']+/gu) || []).length;
      ST.words += n;
      if (m.stt_ms != null) ST.voiceWords += n;
      renderStats();
      break;
    }
    case "usage": {
      ST.tokens = m.total;
      const u = (x) => t("{i} in / {o} out", { i: fmtNum(x.in || 0), o: fmtNum(x.out || 0) }) + (x.estimated ? t(" (estimated)") : "");
      $("#st-tokens-box").title = t("LLM tokens this session\nConversation: {c}\nBackground agents: {a}", { c: u(m.usage.chat), a: u(m.usage.agents) });
      renderStats();
      break;
    }
    case "assistant_delta":
      if (T.droppedRids.has(m.rid)) break;
      if (!T.assistantEl) T.assistantEl = addMsg("assistant", "");
      T.assistantEl.textContent += m.text;
      $("#transcript").scrollTop = 1e9;
      break;
    case "assistant_done":
      T.replyDone = true;
      showMetrics(m.metrics);
      maybeBackToListening();
      break;
    case "assistant_interrupted":
      if (T.assistantEl) T.assistantEl.classList.add("cut");
      T.assistantEl = null;
      break;
    case "agent":
      agentState[m.name] = m;
      renderAgents();
      break;
    case "notice":
      addMsg("notice", m.text);
      break;
    case "memory_updated":
      ST.mistakes += m.mistakes || 0;
      renderStats();
      break;
    case "error":
      addMsg("assistant", "⚠ " + t("{w} error: {m}", { w: m.where.toUpperCase(), m: m.message }) + t({ llm: " — check Settings → Conversation LLM", stt: " — check Settings → Speech to text", tts: " — check Settings → Text to speech" }[m.where] || ""));
      if (m.where === "llm") { T.replyDone = true; maybeBackToListening(); }
      break;
    case "summary":  // normally handled by endSession's detached connection
      renderSummary(m.data);
      cleanup(t("Session saved. Press start for a new one."));
      break;
  }
}

function showMetrics(x) {
  if (!x) return;
  const row = (k, v) => (v != null ? `<div><span>${esc(t(k))}</span><b>${v} ms</b></div>` : "");
  $("#metrics").innerHTML = row("Speech → text", x.stt_ms) + row("LLM first token", x.llm_first_ms) + row("First audio ready", x.tts_first_ms) + row("Whole reply", x.total_ms);
}

async function endSession() {
  const ws = T.ws;
  if (!ws || ws.readyState !== 1) return cleanup(t("Stopped."));
  ws.send(JSON.stringify({ type: "end" }));
  // Detach this connection from the UI: from now on it only waits for ITS summary, so a new session can start right away.
  T.ws = null;
  let got = false;
  const finish = () => { try { ws.close(); } catch (_) {} };
  ws.onmessage = (ev) => {
    if (typeof ev.data !== "string") return;
    const m = JSON.parse(ev.data);
    if (m.type === "summary") { got = true; renderSummary(m.data); finish(); }
    else if (m.type === "error" && m.where === "summary") { got = true; renderSummary(null, m.message); finish(); }
  };
  ws.onclose = ws.onerror = () => { if (!got) { got = true; renderSummary(null, t("Disconnected.")); } };
  setTimeout(() => { if (!got) { got = true; renderSummary(null, t("The summary took too long. It is still saved in Sessions if it finishes.")); } }, 90000);
  summaryPending();
  await cleanup(t("Session saved. Press start for a new one."));
}

async function cleanup(msg) {
  if (T.running) statsStop();
  T.running = false;
  keepAwake(false);
  stopPlayback(true);
  try { if (T.vad) await T.vad.destroy(); } catch (_) {}
  T.vad = null;
  try { if (T.ws && T.ws.readyState <= 1) T.ws.close(); } catch (_) {}
  T.ws = null;
  T.resumeId = null;
  $("#resumeBanner").classList.add("hidden");
  $("#textInput").disabled = true;
  $("#textSend").disabled = true;
  $("#muteBtn").disabled = true;
  PIPE.cur = null; PIPE.done = {}; clearInterval(PIPE.timer); $("#pipe").classList.add("hidden");
  setState("idle", msg);
}

const summaryCard = () => $("#summaryCard");
function summaryPending() {
  const c = summaryCard();
  c.innerHTML = `<div class="sum-head"><span class="dots"><i></i><i></i><i></i></span><span class="muted">${esc(t("Writing your session summary…"))}</span></div>`;
  c.classList.remove("hidden");
}
function renderSummary(d, err) {
  const c = summaryCard();
  const close = `<button class="ghost small-btn sum-close" id="sumClose">${esc(t("Close"))}</button>`;
  if (!d) {
    c.innerHTML = `<div class="sum-head"><b>${esc(t("Session ended"))}</b>${close}</div><p class="muted">${esc(err || t("Too short for a summary."))}</p>`;
  } else {
    const list = (arr, f) => (arr && arr.length ? `<ul>${arr.map(f).join("")}</ul>` : "<p class='muted small'>—</p>");
    c.innerHTML = `
      <div class="sum-head"><h2 dir="auto">${esc(d.title || t("Session summary"))}</h2>${close}</div>
      <p>${esc(d.summary || "")}</p>
      <h3>${esc(t("Fix these"))}</h3>
      ${list(d.top_mistakes, (m) => `<li><s>${esc(m.original)}</s> → <b>${esc(m.corrected)}</b> <span class="muted small">${esc(m.tip || "")}</span></li>`)}
      <h3>${esc(t("New words"))}</h3>
      ${list(d.new_words, (w) => `<li><b>${esc(w.phrase)}</b> <span class="muted">— ${esc(w.meaning || "")}</span></li>`)}
      <h3>${esc(t("Next time"))}</h3><p>${esc(d.next_topic || "")}</p>
      <p class="muted">${esc(d.encouragement || "")}</p>`;
  }
  c.classList.remove("hidden");
  $("#sumClose").addEventListener("click", () => c.classList.add("hidden"));
  loadMemoryIfVisible();
}
const loadMemoryIfVisible = () => { if ($("#tab-memory").classList.contains("active")) loadMemory(); };
function openModal(html) { $("#modalBody").innerHTML = html; $("#modal").classList.remove("hidden"); }
$("#modalClose").addEventListener("click", () => $("#modal").classList.add("hidden"));
$("#modal").addEventListener("click", (e) => { if (e.target.id === "modal") $("#modal").classList.add("hidden"); });

/* ============================================================ SESSIONS */
async function loadSessions() {
  const { sessions } = await api("/api/sessions");
  $("#sessionList").innerHTML = sessions.length
    ? sessions.map((s) => `
      <div class="item">
        <div class="row" style="justify-content:space-between">
          <div><div class="title">${esc(s.title)}</div>
            <div class="muted small">${fmtDate(s.created_at)} · ${esc(t("{n} turns", { n: s.turn_count }))} · ${esc(s.language || "")}</div></div>
          <div class="actions">
            <button class="primary" data-continue="${s.id}" data-title="${esc(s.title)}">${esc(t("Continue"))}</button>
            <button class="ghost" data-view="${s.id}">${esc(t("Transcript"))}</button>
            <button class="ghost" data-del="${s.id}">${esc(t("Delete"))}</button>
          </div>
        </div>
        ${s.summary ? `<p class="small">${esc(s.summary)}</p>` : ""}
      </div>`).join("")
    : `<p class='muted'>${esc(t("No sessions yet."))}</p>`;
}
$("#sessionList").addEventListener("click", async (e) => {
  const b = e.target.closest("button");
  if (!b) return;
  if (b.dataset.continue) {
    T.resumeId = b.dataset.continue;
    $("#resumeTitle").textContent = b.dataset.title;
    $("#resumeBanner").classList.remove("hidden");
    showTab("talk");
  } else if (b.dataset.view) {
    const { session, turns } = await api(`/api/sessions/${b.dataset.view}`);
    openModal(`<h2>${esc(session.title)}</h2>` + (turns.length
      ? turns.map((x) => `<p dir="auto"><b>${esc(x.role === "user" ? t("You") : "Partner")}:</b> ${esc(x.text)}</p>`).join("")
      : `<p class='muted'>${esc(t("Transcript was deleted (retention) — the summary is kept."))}</p>`));
  } else if (b.dataset.del && confirm(t("Delete this session and its transcript?"))) {
    await api(`/api/sessions/${b.dataset.del}`, { method: "DELETE" });
    loadSessions();
  }
});
$("#newSessionBtn").addEventListener("click", () => { T.resumeId = null; $("#resumeBanner").classList.add("hidden"); showTab("talk"); startSession(null); });

/* ============================================================ MEMORY */
const reviewWhen = (ts) => (!ts || ts * 1000 <= Date.now() ? t("due now") : new Date(ts * 1000).toLocaleDateString());
function renderProgress(p) {
  const xs = p.sessions;
  const cats = p.categories.map((c) => `${esc(c.category)} ${c.n}`).join(" · ");
  $("#progressInfo").textContent = t("Due for review today: {n}", { n: p.due }) + (cats ? t(" · all-time by type: ") + cats : "");
  if (!xs.length) { $("#progressChart").innerHTML = `<p class='muted small'>${esc(t("Talk for a session or two and your trend shows up here."))}</p>`; return; }
  const W = 600, H = 160, pad = 22, max = Math.max(1, ...xs.map((x) => x.per_10_turns));
  const bw = (W - pad) / xs.length;
  const bars = xs.map((x, i) => {
    const h = ((H - 2 * pad) * x.per_10_turns) / max;
    const xPos = pad + i * bw + bw * 0.15;
    return `<rect fill="url(#barGrad)" x="${xPos}" y="${H - pad - h}" width="${bw * 0.7}" height="${h}" rx="2"><title>${esc(t("{t}: {m} mistakes in {n} turns", { t: x.title, m: x.mistakes, n: Math.floor(x.turn_count / 2) }))}</title></rect>` +
      `<text x="${xPos + bw * 0.35}" y="${H - pad - h - 4}" text-anchor="middle">${x.per_10_turns}</text>`;
  }).join("");
  const first = new Date(xs[0].created_at * 1000).toLocaleDateString(), last = new Date(xs.at(-1).created_at * 1000).toLocaleDateString();
  $("#progressChart").innerHTML = `<svg viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" role="img" aria-label="Mistakes per 10 turns by session">
    <defs><linearGradient id="barGrad" x1="0" y1="0" x2="0" y2="1"><stop offset="0" style="stop-color:var(--a2)" /><stop offset="1" style="stop-color:var(--a1)" /></linearGradient></defs>
    <line class="axis" x1="${pad}" y1="${H - pad}" x2="${W}" y2="${H - pad}" />${bars}
    <text x="${pad}" y="${H - 6}">${esc(first)}</text><text x="${W}" y="${H - 6}" text-anchor="end">${esc(last)}</text></svg>`;
}

async function loadMemory() {
  const [m, sys, prog] = await Promise.all([api("/api/memory"), api("/api/system"), api("/api/progress")]);
  renderProgress(prog);
  const d = sys.db;
  $("#memStats").textContent = t("{s} sessions · {t} transcript turns · {f} facts · {m} mistakes · {n} notes · {v} words · {kb} KB · vector search {vs}",
    { s: d.sessions, t: d.turns, f: d.facts, m: d.mistakes, n: d.notes, v: d.vocab, kb: (d.db_bytes / 1024).toFixed(0), vs: t(d.vector_search ? "available" : "off") });
  const item = (kind, id, html, extra = "") =>
    `<div class="item"><div dir="auto">${html}</div><div class="actions">${extra}<button data-edit="${kind}:${id}">${esc(t("Edit"))}</button><button data-delete="${kind}:${id}">✕</button></div></div>`;
  $("#mem-facts").innerHTML = m.facts.map((f) => item("facts", f.id, esc(f.fact) + (f.category ? ` <span class="muted small">${esc(f.category)}</span>` : ""))).join("") || nothingYet();
  $("#mem-mistakes").innerHTML = m.mistakes.map((x) => item("mistakes", x.id,
    `<span class="${x.learned ? "learned" : ""}"><s>${esc(x.original)}</s> → <b>${esc(x.corrected)}</b></span> <span class="muted small">×${x.count} ${esc(x.explanation || "")}${x.learned ? "" : t(" · review ") + reviewWhen(x.due_at)}</span>`,
    `<button data-learned="${x.id}:${x.learned ? 0 : 1}">${esc(t(x.learned ? "Undo" : "Learned"))}</button>`)).join("") || `<p class='muted small'>${esc(t("No mistakes logged."))}</p>`;
  $("#mem-notes").innerHTML = m.notes.map((n) => item("notes", n.id, esc(n.text) + (n.kind ? ` <span class="muted small">${esc(n.kind)}</span>` : ""))).join("") || nothingYet();
  $("#mem-vocab").innerHTML = m.vocab.map((v) => item("vocab", v.id, `<b>${esc(v.phrase)}</b> <span class="muted">${esc(v.meaning || "")}</span>`)).join("") || nothingYet();
}
const nothingYet = () => `<p class='muted small'>${esc(t("Nothing yet."))}</p>`;
$("#tab-memory").addEventListener("click", async (e) => {
  const b = e.target.closest("button");
  if (!b) return;
  if (b.dataset.delete) {
    const [k, id] = b.dataset.delete.split(":");
    await api(`/api/memory/${k}/${id}`, { method: "DELETE" });
    loadMemory();
  } else if (b.dataset.edit) {
    const [k, id] = b.dataset.edit.split(":");
    const field = { facts: "fact", notes: "text", vocab: "meaning", mistakes: "corrected" }[k];
    const current = b.closest(".item").innerText.split("\n")[0];
    const v = prompt(t("New value:") + ` (${field})`, k === "mistakes" ? "" : current);
    if (v != null && v.trim()) { await api(`/api/memory/${k}/${id}`, { method: "PATCH", body: { [field]: v.trim() } }); loadMemory(); }
  } else if (b.dataset.learned) {
    const [id, val] = b.dataset.learned.split(":");
    await api(`/api/memory/mistakes/${id}`, { method: "PATCH", body: { learned: Number(val) } });
    loadMemory();
  }
});
$$(".add-form").forEach((f) => f.addEventListener("submit", async (e) => {
  e.preventDefault();
  const text = $("input", f).value.trim();
  if (!text) return;
  await api(`/api/memory/${f.dataset.kind}`, { method: "POST", body: { text } });
  $("input", f).value = "";
  loadMemory();
}));
$("#resetBtn").addEventListener("click", async () => {
  const scope = $("#resetScope").value;
  const label = $("#resetScope").selectedOptions[0].textContent;
  if (!confirm(t("{label}? This cannot be undone. (Tip: export first.)", { label }))) return;
  if (scope === "all" && prompt(t('Type "reset" to confirm')) !== "reset") return;
  await api("/api/memory/reset", { method: "POST", body: { scope } });
  loadMemory();
});

/* ============================================================ SETTINGS */
let S = null;
const getPath = (o, p) => p.split(".").reduce((a, k) => (a ? a[k] : undefined), o);
const setPath = (o, p, v) => { const ks = p.split("."); let c = o; ks.slice(0, -1).forEach((k) => (c = c[k] = c[k] || {})); c[ks.at(-1)] = v; };

/* Provider registry: saved endpoints (name + base URL + key). Jobs below pick one by id. */
let PROV = [];
let PROV_SECRETS = {};
const provId = (name) => {
  const base = (name || "provider").toLowerCase().replace(/[^a-z0-9]+/g, "") || "provider";
  let id = base, n = 2;
  while (PROV.some((p) => p.id === id)) id = base + n++;
  return id;
};
function renderProviders() {
  $("#providerList").innerHTML = PROV.map((p) => {
    const s = PROV_SECRETS["prov_" + p.id] || {};
    return `<div class="prov-row" data-pid="${esc(p.id)}">
      <label>${esc(t("Name"))} <input data-pf="name" value="${esc(p.name)}" /></label>
      <label>${esc(t("Base URL"))} <input data-pf="base_url" value="${esc(p.base_url)}" placeholder="https://…/v1" /></label>
      <label>${esc(t("API key"))} <input type="password" data-pf="key" placeholder="${esc(s.set ? t("saved ({h}) — leave empty to keep", { h: s.hint }) : t("not set (optional for local servers)"))}" /></label>
      <div class="prov-actions"><button class="ghost" data-pmodels="${esc(p.id)}">${esc(t("Models"))}</button><button class="ghost" data-pdel="${esc(p.id)}">✕</button></div>
    </div>`;
  }).join("") || `<p class="muted small">${esc(t("No providers yet. Add one, then choose it in the cards below."))}</p>`;
}
function fillProviderSelects() {
  $$(".prov-select").forEach((sel) => {
    const cur = sel.value;
    sel.innerHTML = `<option value="">${esc(t("Select a provider…"))}</option>` + PROV.map((p) => `<option value="${esc(p.id)}">${esc(p.name)}</option>`).join("");
    sel.value = PROV.some((p) => p.id === cur) ? cur : "";
  });
}
function syncProvFromDom() {
  $$("#providerList .prov-row").forEach((row) => {
    const p = PROV.find((x) => x.id === row.dataset.pid);
    if (p) { p.name = row.querySelector('[data-pf="name"]').value.trim() || p.id; p.base_url = row.querySelector('[data-pf="base_url"]').value.trim(); }
  });
}
$("#addProvider").addEventListener("click", () => {
  syncProvFromDom();
  PROV.push({ id: provId("provider"), name: "", base_url: "" });
  PROV.at(-1).name = PROV.at(-1).id;
  renderProviders(); fillProviderSelects(); updateShows();
  $("#providerList .prov-row:last-child [data-pf=base_url]").focus();
  $("#saveState").textContent = t("unsaved changes");
});
$("#providerList").addEventListener("input", () => { syncProvFromDom(); $("#saveState").textContent = t("unsaved changes"); });
$("#providerList").addEventListener("change", () => { syncProvFromDom(); fillProviderSelects(); updateShows(); });
$("#providerList").addEventListener("click", async (e) => {
  const b = e.target.closest("button");
  if (!b) return;
  if (b.dataset.pdel) {
    if (!confirm(t("Delete this provider? Jobs using it switch to custom."))) return;
    syncProvFromDom();
    PROV = PROV.filter((p) => p.id !== b.dataset.pdel);
    renderProviders(); fillProviderSelects(); updateShows();
    $("#saveState").textContent = t("unsaved changes");
  } else if (b.dataset.pmodels) {
    $("#providerNote").textContent = t("saving & testing…");
    await api("/api/settings", { method: "PUT", body: collect() });
    MODELS[b.dataset.pmodels] = null;
    const list = await loadModels(b.dataset.pmodels);
    $("#providerNote").textContent = list.length ? t("{n} models found", { n: list.length }) : "✗ " + (MODEL_ERR[b.dataset.pmodels] || "");
    refreshAllModelLists();
  }
});

/* Model pickers: each job's Model box is a combobox fed from its provider's /models, refreshed when the provider changes. */
const MODELS = {}, MODEL_ERR = {};
async function loadModels(pid) {
  if (!pid) return [];
  if (!MODELS[pid]) {
    try {
      const r = await api(`/api/providers/${pid}/models`);
      MODELS[pid] = r.ok ? r.models : [];
      MODEL_ERR[pid] = r.ok ? "" : r.detail;
    } catch (e) { MODELS[pid] = []; MODEL_ERR[pid] = e.message; }
  }
  return MODELS[pid];
}
const modelInputOf = (sel) => $(`[data-path="${sel.dataset.path.replace(/provider_id$/, "model")}"]`);
async function refreshModelList(sel, userChanged = false) {
  const input = modelInputOf(sel);
  if (!input) return;
  const id = "ml-" + input.dataset.path.replace(/\./g, "-");
  let dl = document.getElementById(id);
  if (!dl) { dl = document.createElement("datalist"); dl.id = id; document.body.appendChild(dl); input.setAttribute("list", id); }
  const pid = sel.value;
  // The server only knows saved providers: save first when this one is new or was edited.
  const saved = (S.providers || []).find((p) => p.id === pid);
  const cur = PROV.find((p) => p.id === pid);
  if (pid && (!saved || (cur && saved.base_url !== cur.base_url) || $(`#providerList [data-pid="${pid}"] [data-pf="key"]`)?.value.trim())) {
    await api("/api/settings", { method: "PUT", body: collect() });
    S = (await api("/api/settings")).settings;
    MODELS[pid] = null;
  }
  const list = await loadModels(pid);
  dl.innerHTML = list.map((m) => `<option value="${esc(m)}"></option>`).join("");
  if (userChanged && list.length && !list.includes(input.value)) {
    // New provider: the old model name does not exist there. LLM jobs start from its "auto" router if it has one.
    const auto = /^llm\./.test(input.dataset.path) && list.find((m) => m === "auto" || m.endsWith("/auto"));
    input.value = auto || "";
    if (!auto) input.placeholder = t("pick a model from the list");
  }
  if (!(userChanged && list.length && !input.value)) input.placeholder = pid && !list.length ? t("no model list from this provider — type a name") : "";
}
const refreshAllModelLists = () => $$(".prov-select").forEach(refreshModelList);
// A combobox that still offers every model when it already holds one: clear on focus, restore on blur.
document.addEventListener("focusin", (e) => {
  const el = e.target;
  if (el.matches?.("input[data-models]") && el.value) { el.dataset.prev = el.value; el.value = ""; }
});
document.addEventListener("focusout", (e) => {
  const el = e.target;
  if (el.matches?.("input[data-models]") && el.dataset.prev !== undefined) { if (!el.value) el.value = el.dataset.prev; el.removeAttribute("data-prev"); }
});
$("#tab-settings").addEventListener("change", (e) => {
  if (e.target.matches(".prov-select")) refreshModelList(e.target, true);
  if (e.target.matches('[data-path="llm.background.same_as_chat"]') && !e.target.checked) {
    // Start from the conversation LLM's connection so only the differences need changing.
    const bgSel = $('[data-path="llm.background.provider_id"]'), bgModel = $('[data-path="llm.background.model"]');
    if (!bgSel.value && !bgModel.value) {
      bgSel.value = $('[data-path="llm.chat.provider_id"]').value;
      bgModel.value = $('[data-path="llm.chat.model"]').value;
      $('[data-path="llm.background.base_url"]').value = $('[data-path="llm.chat.base_url"]').value;
      updateShows();
      refreshModelList(bgSel);
    }
  }
});

/* Tools: built-in + MCP tools with on/off switches; MCP servers are a small registry like the providers. */
let MCP = [];
let TOOL_ON = {};
async function loadTools(refresh = false) {
  let r;
  try { r = await api("/api/tools" + (refresh ? "?refresh=true" : "")); } catch (_) { return; }
  TOOL_ON = Object.fromEntries(r.tools.map((x) => [x.name, x.enabled]));
  $("#toolList").innerHTML = r.tools.map((x) => `<label class="switch"><input type="checkbox" data-tool="${esc(x.name)}" ${x.enabled ? "checked" : ""} />
    <span><b>${esc(x.name)}</b> <span class="muted small">${esc(x.source)}</span><br><span class="muted small">${esc(x.description)}</span></span></label>`).join("");
  const errs = Object.entries(r.errors);
  $("#toolNote").textContent = errs.length ? "✗ " + errs.map(([k, v]) => `${k}: ${v}`).join(" · ") : t("{n} tools available", { n: r.tools.length });
}
function renderMcp() {
  $("#mcpList").innerHTML = MCP.map((m) => {
    const sec = PROV_SECRETS["mcp_" + m.id] || {};
    const stdio = m.type === "stdio";
    const saved = sec.set ? t("saved ({h}) — leave empty to keep", { h: sec.hint }) : "";
    return `<div class="prov-row mcp-row" data-mid="${esc(m.id)}">
    <label>${esc(t("Name"))} <input data-mf="name" value="${esc(m.name)}" /></label>
    <label>${esc(t("Type"))} <select data-mf="type"><option value="http" ${stdio ? "" : "selected"}>HTTP</option><option value="stdio" ${stdio ? "selected" : ""}>stdio (command)</option></select></label>
    ${stdio
      ? `<label>${esc(t("Command"))} <input data-mf="command" value="${esc(m.command || "")}" placeholder="npx -y @modelcontextprotocol/server-everything" /></label>
         <label>${esc(t("Environment (KEY=VALUE per line)"))} <textarea data-mf="key" rows="2" placeholder="${esc(saved || "API_KEY=…")}"></textarea></label>`
      : `<label>URL <input data-mf="url" value="${esc(m.url || "")}" placeholder="https://…/mcp" /></label>
         <label>${esc(t("API key"))} <input type="password" data-mf="key" placeholder="${esc(saved || t("optional bearer token"))}" /></label>`}
    <div class="prov-actions"><button class="ghost" data-mdel="${esc(m.id)}">✕</button></div></div>`;
  }).join("");
}
function syncMcpFromDom() {
  $$("#mcpList .prov-row").forEach((row) => {
    const m = MCP.find((x) => x.id === row.dataset.mid);
    if (m) {
      m.name = row.querySelector('[data-mf="name"]').value.trim() || m.id;
      m.type = row.querySelector('[data-mf="type"]').value;
      m.url = row.querySelector('[data-mf="url"]')?.value.trim() ?? m.url;
      m.command = row.querySelector('[data-mf="command"]')?.value.trim() ?? m.command;
    }
  });
}
$("#addMcp").addEventListener("click", () => {
  syncMcpFromDom();
  let id = "mcp", n = 2;
  while (MCP.some((x) => x.id === id)) id = "mcp" + n++;
  MCP.push({ id, name: id, type: "http", url: "", command: "" });
  renderMcp();
  $("#saveState").textContent = t("unsaved changes");
});
$("#mcpList").addEventListener("input", () => { syncMcpFromDom(); $("#saveState").textContent = t("unsaved changes"); });
$("#mcpList").addEventListener("change", (e) => { if (e.target.matches('[data-mf="type"]')) { syncMcpFromDom(); renderMcp(); } });
$("#mcpList").addEventListener("click", (e) => {
  const b = e.target.closest("button[data-mdel]");
  if (!b) return;
  syncMcpFromDom();
  MCP = MCP.filter((x) => x.id !== b.dataset.mdel);
  renderMcp();
  $("#saveState").textContent = t("unsaved changes");
});
$("#refreshTools").addEventListener("click", async () => {
  $("#toolNote").textContent = t("saving & testing…");
  await api("/api/settings", { method: "PUT", body: collect() });
  await loadSettings();
  await loadTools(true);
});
$("#toolList").addEventListener("change", () => { $("#saveState").textContent = t("unsaved changes"); });

async function loadSettings() {
  const r = await api("/api/settings");
  S = r.settings;
  MCP = JSON.parse(JSON.stringify(S.tools.mcp_servers || []));
  PROV = JSON.parse(JSON.stringify(S.providers || []));
  PROV_SECRETS = r.secrets;
  renderMcp();
  loadTools();
  renderProviders();
  fillProviderSelects();
  showSpeed(S.tts.speed);
  $$("[data-path]").forEach((el) => {
    const v = getPath(S, el.dataset.path);
    if (el.type === "checkbox") el.checked = !!v; else el.value = v ?? "";
  });
  $$("[data-secret]").forEach((el) => {
    const s = r.secrets[el.dataset.secret];
    el.value = "";
    el.placeholder = s.set ? t("saved ({h}) — leave empty to keep", { h: s.hint }) : t("not set (optional for local servers)");
  });
  $("#secretsBackend").textContent = r.secrets_backend === "keyring" ? t("your OS keychain") : "data/secrets.json";
  updateShows();
  refreshAllModelLists();
  loadSystem();
  loadVoices();
  loadLangSupport();
  $("#saveState").textContent = "";
}
function updateShows() {
  $$("[data-show]").forEach((el) => {
    const [p, v] = el.dataset.show.split("=");
    const input = $(`[data-path="${p}"]`);
    el.classList.toggle("hidden", input.value !== v);
  });
  $$("[data-conn]").forEach((el) => el.classList.toggle("hidden", $(`[data-path="${el.dataset.conn}"]`).value !== ""));
  $$("[data-own]").forEach((el) => el.classList.toggle("hidden", $(`[data-path="${el.dataset.own}"]`).checked));
}
$("#tab-settings").addEventListener("change", (e) => {
  if (e.target.matches("[data-path], [data-secret]")) { updateShows(); $("#saveState").textContent = t("unsaved changes"); }
  if (e.target.matches('[data-path="tts.provider"], [data-path="conversation.language"]')) loadVoices();
  if (e.target.matches('[data-path="conversation.language"], [data-path="stt.local_whisper.model"]')) loadLangSupport();
});

function collect() {
  const patch = {};
  $$("[data-path]").forEach((el) => {
    let v = el.type === "checkbox" ? el.checked : el.value;
    if (el.dataset.type === "number") v = Number(v);
    setPath(patch, el.dataset.path, v);
  });
  const sec = {};
  $$("[data-secret]").forEach((el) => { if (el.value.trim()) sec[el.dataset.secret] = el.value.trim(); });
  syncProvFromDom();
  patch.providers = PROV.map(({ id, name, base_url }) => ({ id, name, base_url }));
  $$("#providerList .prov-row").forEach((row) => {
    const k = row.querySelector('[data-pf="key"]').value.trim();
    if (k) sec["prov_" + row.dataset.pid] = k;
  });
  syncMcpFromDom();
  patch.tools = { enabled: { ...TOOL_ON }, mcp_servers: MCP.map(({ id, name, type, url, command }) => ({ id, name, type: type || "http", url: url || "", command: command || "" })) };
  $$("#toolList [data-tool]").forEach((el) => { patch.tools.enabled[el.dataset.tool] = el.checked; });
  $$("#mcpList .prov-row").forEach((row) => {
    const k = row.querySelector('[data-mf="key"]').value.trim();
    if (k) sec["mcp_" + row.dataset.mid] = k;
  });
  return { settings: patch, secrets: sec };
}
async function save() {
  const lang = $('[data-path="conversation.language"]').value;
  const sttModel = $('[data-path="stt.local_whisper.model"]').value;
  if (lang !== "en" && sttModel.endsWith(".en") && $('[data-path="stt.provider"]').value === "local_whisper") {
    if (!confirm(t('"{m}" only understands English. Switch to "{n}"?', { m: sttModel, n: sttModel.replace(".en", "") }))) return;
    $('[data-path="stt.local_whisper.model"]').value = sttModel.replace(".en", "");
  }
  await api("/api/settings", { method: "PUT", body: collect() });
  await loadSettings();
  $("#saveState").textContent = t("saved ✓");
}
$("#saveBtn").addEventListener("click", save);
$("#resetSettings").addEventListener("click", async () => {
  if (!confirm(t("Reset all settings to defaults? (API keys are kept.)"))) return;
  await api("/api/settings/reset", { method: "POST" });
  loadSettings();
});
$$("[data-profile]").forEach((b) => b.addEventListener("click", async () => {
  await api("/api/settings", { method: "PUT", body: collect() }); // keep unsaved edits
  await api(`/api/settings/profile/${b.dataset.profile}`, { method: "POST" });
  await loadSettings();
  $("#saveState").textContent = t('profile "{p}" applied ✓', { p: b.textContent });
}));
$$("[data-test]").forEach((b) => b.addEventListener("click", async () => {
  const what = b.dataset.test;
  const out = $(`[data-result="${what}"]`);
  out.className = "test-result";
  out.textContent = t("saving & testing…");
  await api("/api/settings", { method: "PUT", body: collect() });
  try {
    const r = await api(`/api/test/${what}`, { method: "POST" });
    out.className = "test-result " + (r.ok ? "ok" : "bad");
    out.textContent = r.ok ? `✓ ${r.ms} ms ${r.detail ? "— " + r.detail : ""}` : `✗ ${r.detail}`;
    if (r.audio_b64) {
      const ctx = T.ctx || (T.ctx = new AudioContext());
      const bytes = Uint8Array.from(atob(r.audio_b64), (c) => c.charCodeAt(0));
      const buf = await ctx.decodeAudioData(bytes.buffer);
      const src = ctx.createBufferSource(); src.buffer = buf; src.connect(ctx.destination); src.start();
    }
  } catch (e) {
    out.className = "test-result bad";
    out.textContent = "✗ " + e.message;
  }
  $("#saveState").textContent = t("saved ✓");
}));

async function loadSystem() {
  const s = await api("/api/system");
  const dl = Object.entries(s.downloads || {}).filter(([, v]) => v.state === "downloading")
    .map(([k, v]) => `${k}: ${v.total ? Math.round((100 * v.done) / v.total) : 0}%`).join(", ");
  const yn = (b) => `<b>${esc(t(b ? "yes" : "no"))}</b>`;
  $("#sysInfo").innerHTML =
    esc(t("{os} · {c} CPU threads · GPU (CUDA): {g} · RAM free {f} MB of {t} MB · app uses {a} MB",
      { os: s.os, c: s.cpu_count, g: t(s.cuda ? "yes" : "no"), f: s.ram_available_mb, t: s.ram_total_mb, a: s.app_rss_mb })) + "<br>" +
    t("Local STT installed: {s} · Local TTS installed: {t}", { s: yn(s.local_stt_installed), t: yn(s.local_tts_installed) }) +
    (!s.local_stt_installed || !s.local_tts_installed ? esc(t(" — run pip install -r requirements.txt in the project folder, or use the Light profile.")) : "") +
    (s.ram_available_mb < (S?.resources?.low_ram_warning_mb || 1500) ? `<br><b style="color:var(--warn)">${esc(t("Low free RAM: the Light profile is recommended."))}</b>` : "") +
    (dl ? "<br>" + esc(t("Downloading: ") + dl) : "");
  if (dl) setTimeout(loadSystem, 1500);
  return dl;
}

/* Language support: what each STT/TTS engine offers for the practice language; "Use" fills the form (Save keeps it). */
async function loadLangSupport() {
  const box = $("#langSupport");
  const lang = $('[data-path="conversation.language"]').value;
  let r;
  try { r = await api(`/api/lang_support?lang=${encodeURIComponent(lang)}`); } catch (_) { box.textContent = t("Could not load the list (offline?)"); return; }
  if (r.lang !== $('[data-path="conversation.language"]').value) return; // language changed meanwhile
  const yes = (txt) => `<span class="yes">✓ ${esc(txt)}</span>`, no = (txt) => `<span class="no">✗ ${esc(txt)}</span>`;
  const row = (name, status, extra = "") => `<div class="ls-row"><span class="ls-name">${esc(t(name))}</span>${status}${extra}</div>`;
  const whisper = $('[data-path="stt.local_whisper.model"]').value;
  const pick = (id, opts) => `<select id="${id}">${opts.map(([v, label]) => `<option value="${esc(v)}">${esc(label)}</option>`).join("")}</select>`;
  const btn = (attr, label) => ` <button class="ghost small-btn" ${attr}>${esc(t(label))}</button>`;
  const offline = (err) => no(t(err ? "Could not load the list (offline?)" : "no voices for this language"));
  const piper = r.piper.voices, edge = r.edge.voices;
  box.innerHTML =
    row("Speech to text · local Whisper", lang !== "en" && whisper.endsWith(".en")
      ? no(t("current model {m} is English-only", { m: whisper })) : yes(t("multilingual models (not .en)"))) +
    row("Speech to text · cloud API", yes(t("Whisper API: yes"))) +
    row("Voice · Kokoro", r.kokoro.ok ? yes(t("supported")) : no(t("not supported")), r.kokoro.ok ? btn('data-use="kokoro"', "Use") : "") +
    row("Voice · Piper (offline)", piper.length ? yes(t("{n} voices", { n: piper.length })) : offline(r.piper.error),
      piper.length ? " " + pick("lsPiper", piper.map((v) => [v.name, v.name + (v.downloaded ? " ✓ " + t("downloaded") : "")])) +
        btn('data-dl="piper"', "Download") + btn('data-use="piper"', "Use") : "") +
    row("Voice · Edge (online)", edge.length ? yes(t("{n} voices", { n: edge.length })) : offline(r.edge.error),
      edge.length ? " " + pick("lsEdge", edge.map((v) => [v, v])) + btn('data-use="edge"', "Use") : "") +
    row("Voice · OpenAI-compatible API", yes(t("most multilingual models")));
  const cur = { piper: $('[data-path="tts.piper.voice"]').value, edge: $('[data-path="tts.edge.voice"]').value };
  if ($("#lsPiper") && piper.some((v) => v.name === cur.piper)) $("#lsPiper").value = cur.piper;
  if ($("#lsEdge") && edge.includes(cur.edge)) $("#lsEdge").value = cur.edge;
}
$("#langSupport").addEventListener("click", async (e) => {
  const b = e.target.closest("button");
  if (!b) return;
  if (b.dataset.use) {
    const p = b.dataset.use;
    $('[data-path="tts.provider"]').value = p;
    if (p === "piper") $('[data-path="tts.piper.voice"]').value = $("#lsPiper").value;
    if (p === "edge") $('[data-path="tts.edge.voice"]').value = $("#lsEdge").value;
    updateShows();
    loadVoices();
    $("#saveState").textContent = t("Picked. Press Save to keep it.");
  } else if (b.dataset.dl === "piper") {
    b.disabled = true;
    await api(`/api/models/piper/${encodeURIComponent($("#lsPiper").value)}`, { method: "POST" }).catch(() => {});
    const wait = async () => { if (await loadSystem()) setTimeout(wait, 1500); else loadLangSupport(); };
    setTimeout(wait, 500);
  }
});

async function loadVoices() {
  const provider = $('[data-path="tts.provider"]').value;
  const lang = $('[data-path="conversation.language"]').value;
  const listId = { kokoro: "kokoroVoices", edge: "edgeVoices", piper: "piperVoices" }[provider];
  if (!listId) return;
  try {
    const { voices } = await api(`/api/voices?provider=${provider}&lang=${lang}`);
    $("#" + listId).innerHTML = voices.map((v) => `<option value="${esc(v)}">`).join("");
  } catch (_) {}
}

/* ------------------------------------------------------------ boot */
api("/api/settings").then((r) => {
  S = r.settings;
  showSpeed(S.tts.speed);
  const chat = S.llm.chat;
  if (!r.secrets.llm_chat.set && !/localhost|127\.0\.0\.1/.test(chat.base_url)) {
    $("#status").innerHTML = `${esc(t("First, set your LLM in"))} <a href="#" id="goSettings">${esc(t("Settings"))}</a>.`;
    $("#goSettings").addEventListener("click", (e) => { e.preventDefault(); showTab("settings"); });
  }
}).catch(() => {});

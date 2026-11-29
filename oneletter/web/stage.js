// Stage page: the big screen the audience and the camera see.
// It only draws the state the hub sends; every decision (focus, suggestions, what is spoken) is made by the hub.
// stage.html?demo=1 plays a built-in scripted conversation in a loop and never opens the WebSocket.

import { connect, el, bindKeys, percent, isLetter, fiveWay, padSlots } from "./shared.js";
import { drawStageTranslation } from "./translate.js";

const APP_FALLBACK = "One Letter";
const QUICK_FALLBACK = [
  { id: "yes", label: "Yes" },
  { id: "no", label: "No" },
  { id: "thanks", label: "Thanks" },
  { id: "hold", label: "One moment" },
  { id: "sorry", label: "Not that" },
  { id: "again", label: "Say again" },
];
const SLOTS = 3;               // three suggestions, in fixed places
const RECENT_TURNS = 6;        // older bubbles are dimmed
const MOMENT_MIN_MS = 2600;    // the spoken moment stays at least this long
const MOMENT_MAX_MS = 8000;
const MAX_HEARD = 300;

const DEMO = new URLSearchParams(location.search).get("demo") === "1";

const $ = (id) => document.getElementById(id);

let quick = QUICK_FALLBACK;
let prev = null;               // the state drawn last time
let latest = null;
let seenTurns = null;          // keys of turns already drawn; null until the first state
let send = () => {};
let moment = { open: false, at: 0, timer: 0 };

// ---------------------------------------------------------------- small helpers

function h(tag, cls, ...children) {
  const node = el(tag, {}, ...children.filter((c) => c !== null && c !== undefined && c !== false));
  if (cls) node.className = cls;
  return node;
}

function arr(x) { return Array.isArray(x) ? x : []; }
function str(x) { return typeof x === "string" ? x : ""; }
function num(x) { return typeof x === "number" && Number.isFinite(x) ? x : 0; }

function replace(node, ...children) {
  node.replaceChildren(...children);
}

function upperFirst(s) { return s ? s[0].toUpperCase() + s.slice(1) : s; }

function isFocused(state, row, index) {
  const f = state.focus;
  return !!f && f.row === row && f.index === index;
}

function turnKey(t) { return `${str(t.who)}|${num(t.at)}|${str(t.text)}`; }

function tap(cls, label, action) {
  const b = h("button", `tap ${cls}`.trim(), label);
  b.type = "button";
  b.addEventListener("click", (e) => { e.stopPropagation(); send(action); });
  return b;
}

// The words of a suggestion as shown on screen: the display form split back into words when it lines up.
function shownWords(sugg) {
  const words = arr(sugg.words).map(str);
  const parts = str(sugg.text).split(" ").filter(Boolean);
  return parts.length === words.length ? parts : words;
}

// The same test as text.matches in the hub: a lower-case letter is the first letter of its word, any other
// token (a whole word, or a locked one-letter word such as "I") must be the word itself.
function fits(typed, words) {
  if (typed.length !== words.length) return false;
  return typed.every((t, i) => {
    const w = str(words[i]);
    return isLetter(t) ? w.charAt(0) === t : w.toLowerCase() === t.toLowerCase();
  });
}

// The hub refuses a suggestion while new ones are being written or when it no longer fits the typing
// ("suggestions are still being written"); a click then does nothing instead of earning an error.
function canPick(index) {
  const s = latest && arr(latest.suggestions)[index];
  if (!s || latest.pending) return false;
  return fits(arr(latest.typed).map(str), arr(s.words).map(str));
}

// ---------------------------------------------------------------- drawing

function drawHeader(state) {
  const listen = $("badge-listen");
  listen.textContent = state.listening ? "Listening" : "Microphone off";
  listen.className = `badge ${state.listening ? "badge-good" : ""}`;

  const off = $("badge-offline");
  const offline = state.services ? state.services.offline : undefined;
  if (offline === true) {
    off.textContent = "Local only: nothing leaves this laptop";
    off.className = "badge badge-offline";
  } else if (offline === false) {
    off.textContent = "A model server is not on this laptop";
    off.className = "badge badge-warn";
  } else {
    off.textContent = "Local only: not checked";
    off.className = "badge";
  }
}

function drawTalk(state) {
  const turns = arr(state.history);
  const first = seenTurns === null;
  const seen = new Set(seenTurns || []);
  const bubbles = turns.map((t, i) => {
    const me = t.who === "me";
    const key = turnKey(t);
    let cls = `bubble ${me ? "bubble-me" : "bubble-other"}`;
    if (i < turns.length - RECENT_TURNS) cls += " bubble-old";
    if (!first && !seen.has(key)) cls += " bubble-new";
    return h("div", cls, h("span", "bubble-who", me ? "Me" : "They said"), str(t.text));
  });
  if (!bubbles.length) {
    bubbles.push(h("p", "typed-hint", "The conversation appears here."));
  }
  replace($("talk"), ...bubbles);
}

function drawHeardNow(state) {
  const box = $("heard-now");
  const heard = state.heard && str(state.heard.text);
  if (heard) {
    box.className = "heard-now";
    const drop = h("button", "heard-drop", "\u2715");
    drop.type = "button";
    drop.title = "Drop what was heard (Delete key)";
    drop.setAttribute("aria-label", "Drop what was heard");
    drop.addEventListener("click", (e) => { e.stopPropagation(); dropHeard(); });
    replace(box, h("span", "label", "They said:"), heard, drop);
  } else {
    box.className = "heard-now empty";
    replace(box, "Nothing heard yet. The user starts the conversation.");
  }
}

function drawTyped(state) {
  const typed = arr(state.typed).map(str);
  const before = prev ? arr(prev.typed).map(str) : [];
  const grew = typed.length > before.length && before.every((t, i) => t === typed[i]);
  const chips = typed.map((t, i) => {
    let cls = isLetter(t) ? "token" : "token token-word";
    if (grew && i >= before.length) cls += " token-new";
    return h("span", cls, t);
  });
  if (!chips.length) chips.push(h("span", "typed-hint", "Waiting for the first letter"));
  replace($("typed"), ...chips);
}

const PAD_KEY = { ok: "OK", left: "\u25C0", right: "\u25B6", up: "\u25B2", down: "\u25BC" };

function drawButtons(state) {
  const b = state.buttons;
  const box = $("buttons");
  if (!b || b.kind === "open" || !arr(b.options).length) {
    box.className = "buttons";
    replace(box);
    return;
  }
  if (fiveWay(state)) {
    // The remote's direction pad: the first, most likely answer in the centre (OK), then left, right, up,
    // down. That key on the remote says it in one press.
    const options = arr(b.options);
    const pad = arr(b.pad).length === options.length ? arr(b.pad).map(str) : padSlots(options.length);
    // The answer tree (oneletter/tree.py), sent only when it is on: "open" marks a category.
    const t = state.tree && typeof state.tree === "object" ? state.tree : null;
    const kinds = t && arr(t.slots).length === options.length ? arr(t.slots).map(str) : null;
    const level2 = !!kinds && t.level === 2;
    // The tree always takes the three rows, so its layout does not jump between levels.
    box.className = "buttons pad" + (kinds || pad.includes("up") ? " has-up" : "") + (kinds || pad.includes("down") ? " has-down" : "") + (kinds ? " tree" : "");
    const items = options.map((o, i) => {
      const btn = tap(`answer pad-${pad[i]}`, upperFirst(str(o)), { type: "button", index: i });
      btn.prepend(h("span", "pad-key", PAD_KEY[pad[i]] || ""));
      if (kinds && kinds[i] !== "say") btn.classList.add(`tree-${kinds[i]}`);
      if (isFocused(state, "buttons", i)) btn.classList.add("focus");
      return btn;
    });
    if (level2) {
      const note = h("p", "pad-note", `${str(t.title)}:`);
      // Fuller yes / no answers written for this question by the untouched base model: no score covers them.
      const n = Number.isInteger(t.by_model) ? t.by_model : 0;
      const part = n < options.length ? `${n} of ${options.length} ` : "";
      if (n > 0) note.append(h("span", "pad-by", `${part}written for this question by the untouched model, not measured`));
      items.push(note);
      items.push(tap("answer pad-back", "\u2190 Back", { type: "nav", dir: "back" }));
    } else if (str(b.kind) === "scale") {
      // Kind "scale" comes from built-in rules, not from the tuned answer-buttons model.
      items.push(h("p", "pad-note", "Likely answers from built-in rules, not the model"));
    }
    replace(box, ...items);
    return;
  }
  box.className = "buttons";
  const items = arr(b.options).map((o, i) => {
    const btn = tap("answer", upperFirst(str(o)), { type: "button", index: i });
    if (isFocused(state, "buttons", i)) btn.classList.add("focus");
    return btn;
  });
  replace(box, ...items);
}

function drawSuggestions(state) {
  const suggestions = arr(state.suggestions);
  const typed = arr(state.typed).map(str);
  const alt = state.alternatives;
  $("sugg-title").className = state.pending ? "busy" : "";

  const items = [];
  for (let i = 0; i < Math.max(SLOTS, suggestions.length); i += 1) {
    const s = suggestions[i];
    if (!s) {
      let hint = "";
      if (i === 0 && state.pending) hint = "Writing the sentence...";
      else if (i === 0 && !typed.length) hint = "Suggestions appear here";
      const li = h("li", "sugg sugg-stale", h("span", "sugg-num", String(i + 1)), h("span", "sugg-words", hint));
      li.style.cursor = "default";
      items.push(li);
      continue;
    }
    const words = shownWords(s);
    const aligned = typed.length === words.length;
    const fixing = alt && alt.suggestion === i ? alt.word : -1;
    const chips = words.map((w, j) => {
      const letterTyped = aligned ? isLetter(typed[j]) : true;
      const chip = letterTyped
        ? h("span", "word", h("span", "initial", w.slice(0, 1)), w.slice(1))
        : h("span", "word", w);
      if (j === fixing) chip.classList.add("word-fixing");
      chip.addEventListener("click", (e) => {
        e.stopPropagation();
        if (canPick(i)) send({ type: "correct", suggestion: i, word: j });
      });
      return chip;
    });
    let cls = "sugg";
    if (isFocused(state, "suggestions", i)) cls += " focus";
    if (state.pending) cls += " sugg-stale";
    const li = h(
      "li",
      cls,
      h("span", "sugg-num", String(i + 1)),
      h("span", "sugg-words", ...chips),
      s.source === "phrase" ? h("span", "sugg-mark", "Said before") : null,
    );
    li.addEventListener("click", () => { if (canPick(i)) send({ type: "choose", index: i }); });
    items.push(li);
    if (fixing >= 0) items.push(drawAlternatives(state, words[fixing] || ""));
  }
  replace($("suggestions"), ...items);
}

function drawAlternatives(state, current) {
  const alt = state.alternatives;
  const letter = current.slice(0, 1).toLowerCase();
  const parts = [h("span", "alts-label", `Other words with "${letter}":`)];
  if (alt.pending) {
    parts.push(h("span", "alts-label", "finding words..."));
  } else if (!arr(alt.options).length) {
    parts.push(h("span", "alts-label", "no other words found"));
  } else {
    arr(alt.options).forEach((o, k) => {
      const b = tap("alt", str(o), { type: "alt", index: k });
      if (isFocused(state, "alternatives", k)) b.classList.add("focus");
      parts.push(b);
    });
  }
  return h("li", "alts", ...parts);
}

function drawQuick(state) {
  const items = quick.map((q, i) => {
    const b = tap("", q.label, { type: "quick", id: q.id });
    if (isFocused(state, "quick", i)) b.classList.add("focus");
    return b;
  });
  replace($("quick"), ...items);
}

const DRIVER_NAMES = {
  g1: "Even Realities G1 (stock firmware)",
  g1cfw: "Even Realities G1 (Glassly firmware)",
  sim: "simulator",
};
const GLASS_GREEN = "#39ff6a";

function sceneNum(v, fallback = 0) {
  const n = Number(v);
  return Number.isFinite(n) ? n : fallback;
}

const SCENE_W = 640;
const SCENE_H = 200;
const SCENE_PITCH = 27;          // the firmware's 20 px face: 26-row cells, 27 px line pitch
const SCENE_CELL = 26;
const SCENE_MAX_ITEMS = 200;
const SCENE_MAX_TEXT = 240;      // bytes per text record on the glasses

// Lays out the canvas backing store for the panel's width (and the screen's pixel ratio), so the mirror is
// sharp at 1920 x 1080 and on a projector. Returns true when the size changed and the scene must be redrawn.
function fitCanvas(canvas) {
  const ratio = Math.min(3, window.devicePixelRatio || 1);
  const shown = canvas.clientWidth || SCENE_W;
  const w = Math.max(SCENE_W / 2, Math.round(shown * ratio));
  const hh = Math.round((w * SCENE_H) / SCENE_W);
  if (canvas.width === w && canvas.height === hh) return false;
  canvas.width = w;
  canvas.height = hh;
  return true;
}

// Draws the 640 x 200 draw list from oneletter/glasses/scene.py: text, rounded outlines, grey fills.
function drawScene(canvas, scene) {
  const ctx = canvas.getContext && canvas.getContext("2d");
  if (!ctx) return;
  ctx.setTransform(1, 0, 0, 1, 0, 0);
  ctx.fillStyle = "#000";
  ctx.fillRect(0, 0, canvas.width, canvas.height);
  const k = canvas.width / SCENE_W;
  ctx.setTransform(k, 0, 0, k, 0, 0);
  ctx.save();
  ctx.beginPath();
  ctx.rect(0, 0, SCENE_W, SCENE_H);
  ctx.clip();
  for (const item of scene.slice(0, SCENE_MAX_ITEMS)) {
    if (!item || typeof item !== "object") continue;
    const x = sceneNum(item.x), y = sceneNum(item.y), w = sceneNum(item.w), hh = sceneNum(item.h);
    if (w <= 0 || hh <= 0) continue;
    if (item.t === "fill") {
      // The panel has 16 grey levels of green; level 0 is off (black).
      const level = Math.max(0, Math.min(15, Math.round(sceneNum(item.level))));
      ctx.fillStyle = level ? `rgba(57, 255, 106, ${level / 15})` : "#000";
      ctx.fillRect(x, y, w, hh);
    } else if (item.t === "rect") {
      const stroke = Math.max(1, Math.min(sceneNum(item.stroke, 1), w / 2, hh / 2));
      const r = Math.max(0, Math.min(sceneNum(item.r), w / 2, hh / 2));
      // The outline lies inside the box, as on the glasses: a thicker stroke grows inwards.
      const i = stroke / 2;
      ctx.strokeStyle = GLASS_GREEN;
      ctx.lineWidth = stroke;
      ctx.beginPath();
      if (ctx.roundRect) ctx.roundRect(x + i, y + i, w - stroke, hh - stroke, Math.max(0, r - i));
      else ctx.rect(x + i, y + i, w - stroke, hh - stroke);
      ctx.stroke();
    } else if (item.t === "text") {
      const text = String(item.text || "").slice(0, SCENE_MAX_TEXT);
      drawSceneText(ctx, x, y, w, hh, text, Math.max(1, Math.min(14, sceneNum(item.lines, 1))));
    }
  }
  ctx.restore();
}

// Wraps like the firmware's text engine: "\n" starts a new line, a line breaks before the word that would pass
// the right edge of the box (a word wider than the box breaks between letters), and drawing stops after
// `maxLines` lines or when the next line would pass the bottom of the box.
function wrapSceneText(ctx, text, w, maxLines) {
  const out = [];
  const push = (line) => { out.push(line); return out.length < maxLines; };
  for (const para of text.split("\n")) {
    let line = "";
    for (const word of para.split(" ")) {
      const next = line ? `${line} ${word}` : word;
      if (ctx.measureText(next).width <= w) { line = next; continue; }
      if (line && !push(line)) return out;
      line = "";
      let piece = "";
      for (const ch of word) {
        if (piece && ctx.measureText(piece + ch).width > w) {
          if (!push(piece)) return out;
          piece = "";
        }
        piece += ch;
      }
      line = piece;
    }
    if (!push(line)) return out;
  }
  return out;
}

function drawSceneText(ctx, x, y, w, hh, text, maxLines) {
  ctx.save();
  ctx.beginPath();
  ctx.rect(x, y, w, hh);
  ctx.clip();
  ctx.fillStyle = GLASS_GREEN;
  ctx.font = "20px system-ui, -apple-system, 'Segoe UI', Roboto, 'Noto Sans', sans-serif";
  ctx.textBaseline = "top";
  const fitLines = Math.max(1, Math.floor((hh - SCENE_CELL) / SCENE_PITCH) + 1);
  wrapSceneText(ctx, text, w, Math.min(maxLines, fitLines))
    .forEach((line, i) => ctx.fillText(line, x, y + 3 + i * SCENE_PITCH));
  ctx.restore();
}

let drawnScene = "";             // the scene on the canvas now, as JSON, so an unchanged scene is not redrawn

function showScene(canvas, scene, force = false) {
  const key = JSON.stringify(scene);
  const resized = fitCanvas(canvas);
  if (!force && !resized && key === drawnScene) return;
  drawnScene = key;
  drawScene(canvas, scene);
}

function setupGlassesCanvas() {
  const canvas = $("glasses-canvas");
  if (!canvas || typeof ResizeObserver !== "function") return;
  new ResizeObserver(() => {
    if (!canvas.hidden && latest) showScene(canvas, arr((latest.glasses || {}).scene));
  }).observe(canvas);
}

function drawGlasses(state) {
  const g = state.glasses || {};
  const name = DRIVER_NAMES[g.driver] || (str(g.driver) ? str(g.driver) : "simulator");
  $("glasses-status").textContent = `${name}, ${g.connected ? "connected" : "not connected"}`;
  const scene = arr(g.scene);
  const canvas = $("glasses-canvas");
  const box = $("glasses-lines");
  if (canvas && scene.length) {
    const wasHidden = canvas.hidden;
    canvas.hidden = false;
    box.hidden = true;
    showScene(canvas, scene, wasHidden);
    return;
  }
  if (canvas) { canvas.hidden = true; drawnScene = ""; }
  box.hidden = false;
  const lines = arr(g.lines).map((l) => h("div", "g-line", String(l)));
  if (!lines.length) lines.push(h("div", "g-line g-empty", "(the display is empty)"));
  replace(box, ...lines);
}

function setStat(id, value) {
  const node = $(id);
  if (node.textContent !== value) {
    node.textContent = value;
    const tile = node.parentElement;
    tile.classList.remove("stat-bump");
    void tile.offsetWidth; // restart the animation
    tile.classList.add("stat-bump");
  }
}

function drawStats(state) {
  const st = state.stats || {};
  setStat("st-presses", String(num(st.keys) + num(st.taps)));
  setStat("st-chars", String(num(st.chars_spoken)));
  setStat("st-saved", percent(typeof st.saved === "number" ? st.saved : null));
}

const TIMING_KEYS = ["suggest_ms", "alternatives_ms", "buttons_ms", "heard_ms", "speak_ms", "glasses_ms"];

// The hub's own measurements of the last round, in milliseconds; "-" when a step has not run yet.
function drawTiming(state) {
  const t = state.timing && typeof state.timing === "object" ? state.timing : {};
  for (const key of TIMING_KEYS) {
    const node = $(`tm-${key}`);
    if (!node) continue;
    const v = t[key];
    const ok = typeof v === "number" && Number.isFinite(v) && v >= 0;
    const text = ok ? String(Math.round(v)) : "-";
    if (node.textContent !== text) node.textContent = text;
    node.className = ok ? "" : "tm-none";
  }
}

function drawServices(state) {
  const sv = state.services || {};
  const rows = [
    ["Sentence model", sv.sentence_model, "not running"],
    ["Answer buttons", sv.buttons_model, "built-in rules"],
    ["Listening", sv.stt, "off"],
    ["Voice", sv.tts, "off"],
  ];
  const out = [];
  for (const [label, value, none] of rows) {
    out.push(h("dt", "", label));
    out.push(typeof value === "string" && value ? h("dd", "", value) : h("dd", "off", none));
  }
  out.push(h("dt", "", "Models"));
  if (sv.offline === true) out.push(h("dd", "yes", "all on this laptop"));
  else if (sv.offline === false) out.push(h("dd", "no", "a model server is on another machine"));
  else out.push(h("dd", "off", "not checked"));
  replace($("services"), ...out);
}

// ---------------------------------------------------------------- the spoken moment

// When the user speaks a suggestion, the letters they typed grow into the words of the sentence.
function newSpokenTurn(state) {
  if (seenTurns === null) return null;
  const seen = new Set(seenTurns);
  const fresh = arr(state.history).filter((t) => t.who === "me" && !seen.has(turnKey(t)));
  return fresh.length ? fresh[fresh.length - 1] : null;
}

function openMoment(turn) {
  const said = str(turn.text);
  const before = prev || {};
  const sugg = arr(before.suggestions).find((s) => str(s.text) === said);
  const box = $("moment");
  const parts = [h("div", "moment-label", "Speaking")];

  if (sugg) {
    const typed = arr(before.typed).map(str);
    const words = shownWords(sugg);
    const aligned = typed.length === words.length;
    if (typed.length) parts.push(h("div", "moment-letters", typed.join(" ")));
    const spans = words.map((w, j) => {
      const letter = aligned ? typed[j].length === 1 : true;
      if (!letter) return h("span", "m-word m-whole", w);
      const rest = h("span", "m-rest", w.slice(1));
      rest.style.setProperty("--delay", `${250 + j * 140}ms`);
      rest.style.setProperty("--w", `${w.length * 0.8 + 0.2}em`);
      return h("span", "m-word", h("span", "m-initial", w.slice(0, 1)), rest);
    });
    parts.push(h("div", "moment-sentence", ...spans));
  } else {
    parts.push(h("div", "moment-sentence m-plain", said));
  }

  replace(box, ...parts);
  box.classList.remove("leaving");
  box.hidden = false;
  moment.open = true;
  moment.at = Date.now();
  clearTimeout(moment.timer);
  moment.timer = setTimeout(maybeCloseMoment, MOMENT_MIN_MS);
}

function maybeCloseMoment() {
  if (!moment.open) return;
  const age = Date.now() - moment.at;
  const stillSpeaking = latest && latest.speaking;
  if (age < MOMENT_MIN_MS || (stillSpeaking && age < MOMENT_MAX_MS)) {
    clearTimeout(moment.timer);
    moment.timer = setTimeout(maybeCloseMoment, stillSpeaking ? 300 : MOMENT_MIN_MS - age);
    return;
  }
  moment.open = false;
  const box = $("moment");
  box.classList.add("leaving");
  moment.timer = setTimeout(() => { if (!moment.open) box.hidden = true; }, 500);
}

// ---------------------------------------------------------------- one state

function draw(state) {
  if (!state || typeof state !== "object") return;
  latest = state;
  const spokenTurn = newSpokenTurn(state);
  drawHeader(state);
  drawTalk(state);
  drawHeardNow(state);
  drawTyped(state);
  drawButtons(state);
  drawSuggestions(state);
  drawQuick(state);
  drawGlasses(state);
  drawStats(state);
  drawTiming(state);
  drawServices(state);
  drawStageTranslation(state);
  if (spokenTurn) openMoment(spokenTurn);
  else maybeCloseMoment();
  seenTurns = arr(state.history).map(turnKey);
  prev = state;
}

function onHello(msg) {
  if (!msg || typeof msg !== "object") return;
  const name = str(msg.app) || APP_FALLBACK;
  $("app-name").textContent = name;
  document.title = `${name}: stage`;
  const q = arr(msg.quick).filter((x) => x && typeof x.id === "string" && typeof x.label === "string");
  if (q.length) quick = q.map((x) => ({ id: x.id, label: x.label }));
  if (latest) drawQuick(latest);
}

function onState(msg) {
  // Accept either the state itself or the whole {"type": "state", "state": ...} frame.
  const state = msg && msg.type === "state" && msg.state ? msg.state : msg;
  draw(state);
}

function onStatus(status) {
  // shared.js reports the connection; accept a boolean, a word, or an object with `connected`.
  let up = false;
  let word = "";
  if (typeof status === "boolean") up = status;
  else if (typeof status === "string") { word = status; up = /^(open|connected|online|up)$/i.test(status); }
  else if (status && typeof status === "object") up = !!(status.connected ?? status.open);
  const badge = $("badge-conn");
  if (word === "unpaired") {
    badge.textContent = "Hub restarted: pair again (/stage?pair=1)";
    badge.className = "badge badge-bad";
    return;
  }
  badge.textContent = up ? "Hub connected" : word && !/closed|down|offline/i.test(word) ? `Hub: ${word}` : "Hub disconnected";
  badge.className = `badge ${up ? "badge-good" : "badge-bad"}`;
}

// ---------------------------------------------------------------- the heard field

function setupHeardForm() {
  const form = $("heard-form");
  const input = $("heard-input");
  // Keys typed into the field must not move the focus or delete letters.
  input.addEventListener("keydown", (e) => e.stopPropagation());
  if (DEMO) {
    input.disabled = true;
    input.placeholder = "Not used in demo mode";
    form.querySelector("button").disabled = true;
  }
  form.addEventListener("submit", (e) => {
    e.preventDefault();
    const text = input.value.trim().slice(0, MAX_HEARD);
    if (!text || DEMO) return;
    send({ type: "heard", text });
    input.value = "";
    input.blur(); // so the remote's keys reach bindKeys again

  });
}

function setupQr() {
  const img = $("qr-img");
  const note = $("qr-note");
  if (DEMO) {
    img.hidden = true;
    note.textContent = "The QR code for the phone appears when the hub runs.";
    return;
  }
  // The QR code carries the pairing token, and this page is projected and recorded:
  // show it only on /stage?pair=1, and present from plain /stage.
  if (new URLSearchParams(location.search).get("pair") !== "1") {
    img.hidden = true;
    note.textContent = "Open /stage?pair=1 to pair the phone";
    return;
  }
  img.addEventListener("error", () => {
    img.hidden = true;
    note.textContent = "No QR code: the hub did not serve /qr.svg.";
  });
  img.src = "/qr.svg";
}

// ---------------------------------------------------------------- demo mode

const QUESTION_WORDS = new Set([
  "what", "where", "when", "why", "who", "whom", "whose", "which", "how", "can", "could", "do", "does", "did",
  "is", "are", "was", "were", "will", "would", "shall", "should", "may", "might", "must", "have", "has", "had",
  "am", "don't", "doesn't", "didn't", "isn't", "aren't", "can't", "won't", "wouldn't", "couldn't", "shouldn't",
]);
const CAPITAL = new Set(["i", "i'm", "i'll", "i'd", "i've"]);

function displayWords(words) {
  const out = words.map((w) => (CAPITAL.has(w) ? upperFirst(w) : w));
  out[0] = upperFirst(out[0]);
  return out.join(" ") + (QUESTION_WORDS.has(words[0]) ? "?" : ".");
}

function cut(s, n) { return s.length <= n ? s : `${s.slice(0, n - 3)}...`; }

// A small copy of the glasses layout, only so the demo has something to mirror. With the hub running the
// page shows state.glasses.lines exactly as the hub sent them.
function demoGlassesLines(S, width = 38, max = 5) {
  const lines = [];
  if (S.heard) lines.push(cut(`< ${S.heard.text}`, width));
  const f = S.focus;
  if (S.alternatives) {
    const a = S.alternatives;
    const words = S.suggestions[a.suggestion].words;
    lines.push(cut(words.map((w, i) => (i === a.word ? `[${w}]` : w)).join(" "), width));
    if (a.pending) lines.push("  ...");
    else {
      let line = "";
      a.options.forEach((o, i) => {
        const item = `${f && f.row === "alternatives" && f.index === i ? ">" : " "}${o}`;
        if (line && (line + " " + item).length > width) { lines.push(line); line = item; }
        else line = line ? `${line} ${item}` : item;
      });
      if (line) lines.push(line);
    }
  } else {
    const b = S.buttons;
    if (b && b.kind !== "open" && b.options.length) {
      lines.push(cut(b.options.map((o, i) => (f && f.row === "buttons" && f.index === i ? `[${o}]` : o)).join("  "), width));
    }
    S.suggestions.slice(0, 3).forEach((s, i) => {
      const mark = f && f.row === "suggestions" && f.index === i ? "> " : "  ";
      lines.push(cut(mark + s.text, width));
    });
  }
  let out = lines.slice(0, max);
  if (S.speaking) out = [...lines.slice(0, max - 1), cut(`>> ${S.speaking}`, width)];
  return out;
}

// A small copy of oneletter/glasses/scene.py, only so the demo canvas has a scene to draw. With the hub
// running the page draws state.glasses.scene exactly as the hub sent it.
function demoScene(S) {
  const W = 640, CW = 11, P = 27, M = 8, TX = 16, PAD = 12, BH = 36, GAP = 10;
  const items = [];
  const text = (x, y, w, t, lines = 1) => items.push({ t: "text", x, y, w, h: lines * P, text: t, lines });
  const rect = (x, y, w, hh, stroke, r = 8) => items.push({ t: "rect", x, y, w, h: hh, r, stroke });
  const fill = (x, y, w, hh, level) => items.push({ t: "fill", x, y, w, h: hh, level });
  const f = S.focus;
  const at = (row) => (f && f.row === row ? f.index : -1);
  let top = 4;
  if (S.heard) {
    fill(0, 3, 4, P - 4, 8);
    text(TX, 2, W - TX - M, cut(S.heard.text, 54));
    top = 2 + P + 6;
  }
  const boxes = (labels, focus) => {
    let x = M;
    labels.forEach((l, i) => {
      const bw = Math.max(l.length * CW + 2 * PAD, 2 * PAD + 2 * CW) + ((l.length * CW) % 2);
      rect(x, top, bw, BH, i === focus ? 3 : 1);
      text(x + PAD, top + 5, bw - 2 * PAD + CW, l);
      x += bw + GAP;
    });
  };
  // As scene.py _pad_boxes: three columns of 204 px, the first answer in the centre with a second outline.
  const padBoxes = (labels, focus) => {
    const slots = padSlots(labels.length);
    const col = { left: 0, ok: 1, right: 2, up: 1, down: 1 };
    const rowsUsed = ["up", "mid", "down"].filter((r) => r === "mid" || slots.includes(r));
    const y = Object.fromEntries(rowsUsed.map((r, i) => [r, top + i * (BH + 6)]));
    labels.forEach((l, i) => {
      const slot = slots[i];
      const x = M + col[slot] * 210;
      const yy = y[slot === "up" || slot === "down" ? slot : "mid"];
      const shown = cut(l, 17);
      rect(x, yy, 204, BH, i === focus ? 3 : 1);
      if (slot === "ok") rect(x + 4, yy + 4, 196, BH - 8, 1, 5);
      const tx = Math.max(x + 8, x + Math.floor((204 - shown.length * CW) / 2));
      text(tx - (tx % 2), yy + 5, x + 200 - tx + (tx % 2), shown);
    });
  };
  const b = S.buttons;
  const labels = b && b.kind !== "open" ? b.options.map(upperFirst) : [];
  if (S.alternatives) {
    const a = S.alternatives;
    const words = S.suggestions[a.suggestion].words;
    text(TX, top, W - TX - M, words.map((w, i) => (i === a.word ? `[${w}]` : w)).join(" "));
    top += P + 6;
    if (a.pending) text(TX, top + 5, W - TX - M, "...");
    else boxes(a.options.slice(0, 6), at("alternatives"));
  } else if (f && f.row === "quick") {
    boxes(quick.slice(0, 4).map((q) => q.label), at("quick"));  // one row is enough for the demo
  } else if (labels.length && fiveWay(S)) {
    padBoxes(labels, at("buttons"));
  } else if (labels.length && (at("buttons") >= 0 || !S.suggestions.length)) {
    boxes(labels, at("buttons"));
  } else if (S.suggestions.length) {
    S.suggestions.slice(0, 3).forEach((s, i) => {
      const y = top + i * 32;
      if (at("suggestions") === i) rect(M, y, W - 2 * M, 30, 2, 6);
      text(M + PAD, y + 2, W - 2 * M - PAD, cut(s.text, 54));
    });
  } else if (S.typed.length) {
    text(TX, top, W - TX - M, S.typed.join(" ") + (S.pending ? "  ..." : ""));
  }
  if (S.speaking) {
    fill(0, 173, 4, 24, 15);
    text(TX, 172, W - TX - M, `>> ${cut(S.speaking, 50)}`);
  }
  if (!items.length) rect(W - 40, 170, 20, 20, 2, 5);
  return items;
}

function demoFresh() {
  return {
    heard: null, listening: true, buttons: null, typed: [], suggestions: [], pending: false, alternatives: null,
    focus: null, speaking: null, history: [],
    stats: { keys: 0, taps: 0, chars_spoken: 0, sentences: 0, saved: null },
    version: 0,
    glasses: { driver: "sim", connected: true, lines: [] },
    services: {
      sentence_model: "demo script (no model)", buttons_model: "demo script", stt: "demo script",
      tts: "demo script (silent)", offline: null,
    },
    // The demo measures nothing, so every delay shows "-".
    timing: {
      suggest_ms: null, alternatives_ms: null, buttons_ms: null, speak_ms: null, glasses_ms: null, heard_ms: null,
    },
  };
}

function runDemo() {
  let S = demoFresh();
  let clock = 0;
  const now = () => (clock += 1);
  const sugg = (words, source = "model") => ({ words, text: displayWords(words), source });
  const saved = () => (S.stats.chars_spoken ? 1 - (S.stats.keys + S.stats.taps) / S.stats.chars_spoken : null);

  const A = {
    reset() { S = demoFresh(); },
    heard(text) {
      S.heard = { text, at: now() };
      S.history.push({ who: "other", text, at: S.heard.at });
      S.buttons = null; S.alternatives = null; S.version += 1;
      if (S.focus && S.focus.row !== "quick") S.focus = null;
    },
    buttons(kind, options) {
      S.buttons = { kind, options };
      if (kind !== "open" && !S.typed.length) S.focus = { row: "buttons", index: 0 };
    },
    key(letter) { S.typed.push(letter); S.stats.keys += 1; S.pending = true; S.version += 1; },
    suggest(list) {
      S.suggestions = list; S.pending = false;
      S.focus = list.length ? { row: "suggestions", index: 0 } : S.focus;
    },
    focus(row, index) { S.focus = { row, index }; },
    say(text) {
      S.stats.taps += 1;
      S.history.push({ who: "me", text, at: now() });
      S.speaking = text;
      S.stats.chars_spoken += text.length; S.stats.sentences += 1;
      S.typed = []; S.suggestions = []; S.alternatives = null; S.buttons = null; S.pending = false;
      S.focus = null; S.version += 1;
    },
    done() { S.speaking = null; },
    correct(s, w) {
      S.stats.taps += 1;
      S.alternatives = { suggestion: s, word: w, options: [], pending: true };
      S.focus = { row: "alternatives", index: 0 };
    },
    alts(options) { S.alternatives.options = options; S.alternatives.pending = false; },
    alt(i) {
      const a = S.alternatives;
      const words = S.suggestions[a.suggestion].words;
      S.typed = [...words.slice(0, a.word), a.options[i], ...S.typed.slice(a.word + 1)];
      S.stats.taps += 1; S.pending = true; S.alternatives = null; S.version += 1;
      S.focus = { row: "suggestions", index: a.suggestion };
    },
  };

  const tea = ["i", "would", "like", "a", "cup", "of", "tea", "please"];
  const steps = [];
  const at = (wait, fn) => steps.push([wait, fn]);
  const typeLetters = (letters) => letters.forEach((l, i) => at(i ? 420 : 900, () => A.key(l)));

  at(0, () => A.reset());
  at(1500, () => A.heard("Hi! Do you want something to drink?"));
  at(700, () => A.buttons("yes_no", ["yes", "no"]));
  typeLetters(tea.map((w) => w[0]));
  at(800, () => A.suggest([
    sugg(tea),
    sugg(["i", "would", "love", "a", "cup", "of", "tea", "please"]),
    sugg(["i", "would", "like", "a", "can", "of", "tonic", "please"]),
  ]));
  at(1300, () => A.focus("suggestions", 1));
  at(900, () => A.focus("suggestions", 0));
  at(900, () => A.say(displayWords(tea)));
  at(2400, () => A.done());

  at(1200, () => A.heard("Sure. Milk or lemon?"));
  at(700, () => A.buttons("choice", ["milk", "lemon"]));
  at(1200, () => A.focus("buttons", 1));
  at(1000, () => A.say("Lemon"));
  at(1800, () => A.done());

  // A how-many question: the rules give five answers on the pad; one press of a remote key says one.
  at(1200, () => A.heard("How many spoons of sugar would you like?"));
  at(700, () => A.buttons("scale", ["one", "none", "two", "three", "four"]));
  at(1600, () => A.focus("buttons", 2));
  at(800, () => A.say("Two"));
  at(1800, () => A.done());

  at(1200, () => A.heard("What did you do at the weekend?"));
  at(600, () => A.buttons("open", []));
  typeLetters(["w", "w", "t", "t", "m"]);
  at(800, () => A.suggest([
    sugg(["we", "went", "to", "the", "market"]),
    sugg(["we", "walked", "to", "the", "museum"]),
    sugg(["we", "went", "to", "the", "movies"]),
  ]));
  at(1500, () => A.correct(0, 4));
  at(800, () => A.alts(["museum", "mall", "mountains", "movies", "mosque"]));
  at(800, () => A.focus("alternatives", 1));
  at(700, () => A.focus("alternatives", 2));
  at(900, () => A.alt(2));
  at(700, () => A.suggest([sugg(["we", "went", "to", "the", "mountains"])]));
  at(1200, () => A.say("We went to the mountains."));
  at(2400, () => A.done());

  at(1200, () => A.heard("Lovely. Is that seat by the window free?"));
  at(700, () => A.buttons("yes_no", ["yes", "no"]));
  at(1200, () => A.focus("quick", 3));
  at(900, () => A.say("One moment, please."));
  at(2000, () => A.done());

  at(1200, () => A.heard("Take your time. What else would you like?"));
  at(600, () => A.buttons("open", []));
  typeLetters(tea.map((w) => w[0]));
  at(700, () => A.suggest([
    sugg(tea, "phrase"),
    sugg(["i", "would", "love", "a", "cup", "of", "tea", "please"]),
    sugg(["i", "will", "leave", "a", "cup", "of", "tea", "please"]),
  ]));
  at(1500, () => A.say(displayWords(tea)));
  at(2400, () => A.done());
  at(5000, () => {});

  let i = 0;
  let timer = 0;
  let paused = false;
  const badge = $("badge-demo");
  badge.hidden = false;

  function publish() {
    S.stats.saved = saved();
    S.glasses.lines = demoGlassesLines(S);
    S.glasses.scene = demoScene(S);
    onState({ type: "state", state: JSON.parse(JSON.stringify(S)) });
  }
  function step() {
    const [, fn] = steps[i];
    fn();
    publish();
    i = (i + 1) % steps.length;
    schedule();
  }
  function schedule() {
    clearTimeout(timer);
    if (!paused) timer = setTimeout(step, steps[i][0]);
  }

  // OK (Enter or Space) pauses and resumes the demo, for the presenter.
  send = (action) => {
    if (!action || action.type !== "nav" || action.dir !== "ok") return;
    paused = !paused;
    badge.textContent = paused ? "Demo paused" : "Demo";
    schedule();
  };
  onHello({ type: "hello", app: APP_FALLBACK, quick: QUICK_FALLBACK, keyboard: "qwerty" });
  onStatus(true);
  $("badge-conn").textContent = "No hub (demo)";
  $("badge-conn").className = "badge";
  publish();
  schedule();
}

// ---------------------------------------------------------------- start

// Drop what was heard (the microphone caught chatter or misheard): the hub forgets the line, takes down its
// answer buttons and suggests again from the letters alone. It never speaks. `at` names the line on show, so
// a newer one that arrived meanwhile is kept.
function dropHeard() {
  if (!latest || !latest.heard) return;
  const action = { type: "drop_heard" };
  if (typeof latest.heard.at === "number") action.at = latest.heard.at;
  send(action);
}

// The Delete key does the same as the x next to the heard line. Keys typed into a field are left alone.
function bindDropKey() {
  window.addEventListener("keydown", (e) => {
    if (e.key !== "Delete" || e.repeat || e.defaultPrevented || e.ctrlKey || e.metaKey || e.altKey) return;
    const t = e.target;
    if (t && (t.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(t.tagName))) return;
    e.preventDefault();
    dropHeard();
  });
}

// OK on a suggestion the hub would refuse (new ones are being written) is dropped here, like a click.
function navAllowed(action) {
  if (!action || !["nav", "pad"].includes(action.type) || action.dir !== "ok" || !latest) return true;
  const f = latest.focus;
  return !(f && f.row === "suggestions") || canPick(num(f.index));
}

setupHeardForm();
setupQr();
setupGlassesCanvas();
if (DEMO) {
  runDemo();
} else {
  const conn = connect({ onHello, onState, onStatus });
  send = (action) => conn.send(action);
}
bindKeys((action) => { if (DEMO || navAllowed(action)) send(action); });
bindDropKey();

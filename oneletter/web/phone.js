// The phone page: the keyboard of one letter per word, the suggestions, the answer buttons and quick replies.
// It renders only from the state the hub sends and sends only the actions of the protocol. Nothing is
// spoken except from a "Say" button, an answer button or a quick reply.
// phone.html?demo=1 runs a built-in sample conversation locally, with no hub.

import { bindKeys, connect, el, fiveWay, isLetter, padSlots } from './shared.js';
import { drawPhoneTranslation } from './translate.js';

const APP_NAME = 'One Letter';
const SLOTS = 3;
const MAX_TOKENS = 12;
const MAX_WORD = 24;
const MAX_TEXT = 300;
const SPEAK_LOCK_MS = 800;
const KEY_ROWS = ['qwertyuiop', 'asdfghjkl', 'zxcvbnm'];
const DEFAULT_QUICK = [
  { id: 'yes', label: 'Yes' },
  { id: 'no', label: 'No' },
  { id: 'thanks', label: 'Thanks' },
  { id: 'hold', label: 'One moment' },
  { id: 'sorry', label: 'Not that' },
  { id: 'again', label: 'Say again' },
];

const $ = (id) => document.getElementById(id);
const params = new URLSearchParams(location.search);
const DEMO = params.get('demo') === '1' || location.protocol === 'file:';
const NO_MODEL = DEMO && params.get('model') === '0';

let state = null;
let quick = DEFAULT_QUICK;
let link = 'connecting'; // connecting | open | closed
let everOpen = false;
let speakLockUntil = 0;
let transport = null;
let hasState = false; // until the hub sends its state, an empty one is drawn so the layout is complete
let unpaired = false; // the hub answered 403: it was restarted with a new pairing token
// Letters sent but not yet in a state from the hub. They are drawn at once so a key press feels instant, and
// dropped one by one as the hub's state shows them (or all at once when the hub's typing went another way).
let ghost = [];
let ghostTimer = null;
const GHOST_MS = 2000; // a letter the hub never confirms is taken back after this long

// ------------------------------------------------------------------ small helpers

function buzz(ms) {
  try {
    if (navigator.vibrate) navigator.vibrate(ms);
  } catch {
    // not allowed here
  }
}

let toastTimer = null;
function toast(message) {
  const t = $('toast');
  t.textContent = message;
  t.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => {
    t.hidden = true;
  }, 2600);
}

function send(action) {
  if (transport && transport.send(action)) return true;
  buzz([30, 40, 30]);
  toast('Not connected to the laptop. Reconnecting.');
  return false;
}

// A key press shows its letter before the hub answers. The suggestions on show go stale at the same moment,
// as they will in the hub's next state, so nothing jumps when that state arrives.
function pressKey(letter) {
  if (!state || state.typed.length + ghost.length >= MAX_TOKENS) {
    send({ type: 'key', letter }); // the hub decides; nothing is drawn ahead of it
    return;
  }
  // Into `ghost` before sending: the demo answers inside send(), and its state must find the letter there.
  ghost.push(letter);
  if (!send({ type: 'key', letter })) {
    ghost.pop();
    return;
  }
  if (!ghost.length) return; // already confirmed (the demo answers at once)
  clearTimeout(ghostTimer);
  ghostTimer = setTimeout(dropGhost, GHOST_MS);
  state.pending = true;
  if (state.alternatives) state.alternatives = null; // a key closes the correction in the hub too
  renderTyped();
  renderCards();
  renderAnswer();
}

function dropGhost() {
  clearTimeout(ghostTimer);
  ghostTimer = null;
  if (!ghost.length) return;
  ghost = [];
  if (state) render();
}

// Takes the letters the hub's new state shows off the front of `ghost`. Called with the typing of the state
// drawn before and the typing of the new one.
function reconcile(before, after) {
  if (!ghost.length) return;
  const same = before.length === after.length && before.every((t, i) => t === after[i]);
  if (same) return; // a state about something else (suggestions arriving, the voice): the letters still count
  const grew = after.length > before.length && before.every((t, i) => t === after[i]);
  if (!grew) {
    ghost = [];
    return;
  }
  for (const tok of after.slice(before.length)) {
    if (ghost.length && ghost[0] === tok) ghost.shift();
    else {
      ghost = [];
      return;
    }
  }
  if (!ghost.length) {
    clearTimeout(ghostTimer);
    ghostTimer = null;
  }
}

// Actions that can make the device speak: one tap is one sentence, a second tap right after is dropped.
function sendSpeaking(action) {
  const now = performance.now();
  if (now < speakLockUntil) return;
  speakLockUntil = now + SPEAK_LOCK_MS;
  buzz(18);
  send(action);
}

const upperFirst = (s) => s.charAt(0).toUpperCase() + s.slice(1);
const arr = (x) => (Array.isArray(x) ? x : []);
const str = (x) => (typeof x === 'string' ? x : '');

// The pad key of each option comes from the hub; a hub (or the demo) that sends none gets the same rule.
function tidyButtons(b) {
  const options = arr(b.options).filter((o) => typeof o === 'string');
  const pad = arr(b.pad).filter((k) => typeof k === 'string');
  return { kind: str(b.kind), options, pad: pad.length === options.length ? pad : padSlots(options.length) };
}

// The answer tree (oneletter/tree.py), sent only when it is on: which answers open a category.
function tidyTree(t) {
  if (!t || typeof t !== 'object') return null;
  return { level: t.level === 2 ? 2 : 1, title: str(t.title), slots: arr(t.slots).map(str), byModel: Number.isInteger(t.by_model) ? t.by_model : 0 };
}

// Accept only the shape of section 5; anything missing gets a calm default instead of a broken page.
function tidy(raw) {
  const s = raw && typeof raw === 'object' ? raw : {};
  const b = s.buttons && typeof s.buttons === 'object' ? s.buttons : null;
  const a = s.alternatives && typeof s.alternatives === 'object' ? s.alternatives : null;
  const f = s.focus && typeof s.focus === 'object' ? s.focus : null;
  return {
    heard:
      s.heard && typeof s.heard.text === 'string'
        ? { text: s.heard.text, at: typeof s.heard.at === 'number' ? s.heard.at : null }
        : null,
    listening: s.listening === true,
    buttons: b ? tidyButtons(b) : null,
    typed: arr(s.typed).filter((t) => typeof t === 'string'),
    suggestions: arr(s.suggestions)
      .filter((g) => g && Array.isArray(g.words))
      .map((g) => ({ words: g.words.map(String), text: str(g.text), source: str(g.source) })),
    pending: s.pending === true,
    alternatives: a
      ? {
          suggestion: Number(a.suggestion),
          word: Number(a.word),
          options: arr(a.options).filter((o) => typeof o === 'string'),
          pending: a.pending === true,
        }
      : null,
    focus: f ? { row: str(f.row), index: Number(f.index) } : null,
    translation: s.translation && typeof s.translation === 'object' ? s.translation : null,
    speaking: typeof s.speaking === 'string' && s.speaking ? s.speaking : null,
    glasses: s.glasses && typeof s.glasses === 'object' ? s.glasses : {},
    services: s.services && typeof s.services === 'object' ? s.services : {},
    tree: tidyTree(s.tree),
  };
}

const focused = (row, index) => !!state && !!state.focus && state.focus.row === row && state.focus.index === index;

// ------------------------------------------------------------------ rendering

function render() {
  if (!state) return;
  renderStatus();
  renderHeard();
  renderAnswer();
  renderCards();
  renderTyped();
  renderQuick();
  drawPhoneTranslation(state);
}

function renderLink() {
  const dot = $('conn-dot');
  dot.className = 'dot dot-' + link;
  dot.title = link === 'open' ? 'Connected to the laptop' : 'Not connected';
  const banner = $('banner');
  if (DEMO || link === 'open') {
    banner.hidden = true;
  } else {
    $('banner-text').textContent = unpaired
      ? 'The laptop restarted. Scan the QR code again'
      : everOpen
        ? 'Connection to the laptop lost. Reconnecting'
        : 'Connecting to the laptop';
    banner.hidden = false;
  }
  document.body.classList.toggle('is-down', !DEMO && link !== 'open');
}

function renderStatus() {
  renderLink();
  const g = state.glasses;
  const glasses = $('glasses');
  glasses.textContent = 'Glasses';
  glasses.className = 'pill ' + (g.connected ? 'pill-on' : 'pill-quiet');
  glasses.title =
    (g.connected ? 'The glasses show the same options' : 'Glasses not connected') + (g.driver === 'sim' ? ' (simulated)' : '');

  const mic = $('mic');
  mic.setAttribute('aria-pressed', String(state.listening));
  mic.classList.toggle('is-on', state.listening);
  $('mic-label').textContent = state.listening ? 'Listening' : 'Mic off';

  const badge = $('badge');
  const sv = state.services;
  if (!hasState) {
    badge.hidden = true;
  } else if (DEMO) {
    badge.textContent = 'Demo';
    badge.className = 'pill pill-demo-badge';
    badge.hidden = false;
  } else if (!sv.sentence_model) {
    badge.textContent = 'No model';
    badge.className = 'pill pill-warn';
    badge.title = 'The sentence model is not running; your saved sentences still work';
    badge.hidden = false;
  } else if (sv.offline === true) {
    badge.textContent = 'Local';
    badge.className = 'pill pill-offline';
    badge.title = 'Everything runs on the laptop';
    badge.hidden = false;
  } else {
    badge.hidden = true;
  }
}

function renderHeard() {
  const box = $('heard');
  const text = $('heard-text');
  if (state.heard) {
    box.className = 'bubble';
    text.textContent = state.heard.text;
  } else {
    box.className = 'bubble bubble-empty';
    text.textContent = state.listening ? 'Listening' : 'Nothing heard yet';
  }
  box.classList.toggle('is-listening', state.listening);
  $('heard-drop').hidden = !state.heard;
}

function hint(textContent, cls = '') {
  return el('p', { class: 'hint ' + cls }, textContent);
}

function renderAnswer() {
  const box = $('answer');
  const b = state.buttons;
  const nodes = [];
  if (state.speaking) {
    nodes.push(
      el(
        'div',
        { class: 'speaking' },
        el('span', { class: 'wave', 'aria-hidden': 'true' }, el('i'), el('i'), el('i'), el('i')),
        el('span', { class: 'speaking-text' }, state.speaking),
      ),
    );
  } else if (fiveWay(state)) {
    nodes.push(renderPad(b, state.tree));
  } else if (b && b.kind !== 'open' && b.options.length) {
    const row = el('div', { class: 'answers' + (b.options.length > 3 ? ' answers-many' : '') });
    b.options.forEach((option, i) => {
      row.appendChild(
        el(
          'button',
          {
            type: 'button',
            class: 'answer-btn' + (b.kind === 'yes_no' ? ' answer-' + (i === 0 ? 'yes' : 'no') : '') + (focused('buttons', i) ? ' focus' : ''),
            onclick: () => sendSpeaking({ type: 'button', index: i }),
          },
          upperFirst(option),
        ),
      );
    });
    nodes.push(row);
  } else if (state.alternatives) {
    nodes.push(hint('Pick the word you meant. The rest of the sentence follows it.'));
  } else if (b && b.kind === 'open' && !state.typed.length) {
    nodes.push(hint('Type the first letter of each word of your answer.'));
  } else if (state.suggestions.length && !state.pending) {
    nodes.push(hint('Wrong word? Tap it to change it.'));
  } else if (!state.typed.length) {
    nodes.push(hint('One letter per word: "i w l a c o t p" is "I would like a cup of tea please".'));
  }
  box.replaceChildren(...nodes);
}

const PAD_KEY = { ok: 'OK', left: '\u25C0', right: '\u25B6', up: '\u25B2', down: '\u25BC' };

// Five large targets laid out like the remote's direction pad: the first, most likely answer in the centre
// (OK), the others left, right, up and down. A tap, or that key on the remote, says it.
function renderPad(b, tree) {
  const slots = b.pad.length === b.options.length ? b.pad : padSlots(b.options.length);
  // With the answer tree, what each answer does: "say", "open" (a category), "count" or "step".
  const kinds = tree && tree.slots.length === b.options.length ? tree.slots : null;
  const level2 = !!kinds && tree.level === 2;
  const pad = el('div', {
    // The tree always takes the three rows, so its layout does not jump between levels.
    class: 'pad' + (kinds || slots.includes('up') ? ' has-up' : '') + (kinds || slots.includes('down') ? ' has-down' : '') + (b.kind === 'scale' ? ' has-note' : '') + (kinds ? ' tree' : '') + (level2 ? ' level2' : ''),
    role: 'group',
    'aria-label': 'Answers: OK, left, right, up, down on the remote',
  });
  b.options.forEach((option, i) => {
    const slot = slots[i];
    const kind = kinds ? kinds[i] : 'say';
    const yesNo = b.kind === 'yes_no' && kind === 'say' && (!kinds || i === 0 || slot === 'right');
    pad.appendChild(
      el(
        'button',
        {
          type: 'button',
          class: 'answer-btn pad-' + slot + (yesNo ? ' answer-' + (i === 0 ? 'yes' : 'no') : '') + (kind !== 'say' ? ' tree-' + kind : '') + (focused('buttons', i) ? ' focus' : ''),
          // Opening a category or stepping the counter says nothing, so the next tap is not held back.
          onclick: () => (kind === 'open' || kind === 'step' ? send : sendSpeaking)({ type: 'button', index: i }),
        },
        el('span', { class: 'pad-key', 'aria-hidden': 'true' }, PAD_KEY[slot] || ''),
        upperFirst(option),
      ),
    );
  });
  if (level2) {
    // Fuller yes / no answers written for this question by the untouched base model: no score covers them.
    const n = tree.byModel;
    const by = n > 0 ? el('span', { class: 'pad-by' }, (n < b.options.length ? `${n} of ${b.options.length} ` : '') + 'written by the untouched model, not measured') : '';
    pad.appendChild(el('p', { class: 'pad-note' }, tree.title + ':', by));
    pad.appendChild(el('button', { type: 'button', class: 'answer-btn pad-back', onclick: () => send({ type: 'nav', dir: 'back' }) }, '\u2190 Back'));
  } else if (b.kind === 'scale') {
    // These come from built-in rules, not from the tuned answer-buttons model: say so.
    pad.appendChild(el('p', { class: 'pad-note' }, 'Likely answers from built-in rules'));
  }
  return pad;
}

function wordLabels(s) {
  const shown = s.text.split(' ');
  return shown.length === s.words.length ? shown : s.words;
}

function card(s, i, alt) {
  const stale = state.pending;
  const labels = wordLabels(s);
  const chips = s.words.map((w, j) => {
    const target = alt && alt.word === j;
    return el(
      'button',
      {
        type: 'button',
        class: 'chip' + (target ? ' chip-target' : ''),
        disabled: stale,
        'aria-label': target ? 'Keep "' + w + '"' : 'Change the word "' + w + '"',
        onclick: () => {
          buzz(8);
          if (target) send({ type: 'nav', dir: 'back' });
          else send({ type: 'correct', suggestion: i, word: j });
        },
      },
      labels[j],
    );
  });

  const head = el(
    'div',
    { class: 'card-main' },
    el('div', { class: 'words' }, chips),
    el(
      'button',
      {
        type: 'button',
        class: 'say',
        disabled: stale,
        'aria-label': 'Say: ' + s.text,
        onclick: () => sendSpeaking({ type: 'choose', index: i }),
      },
      el('span', { class: 'say-icon', 'aria-hidden': 'true' }),
      'Say',
    ),
  );

  const node = el(
    'article',
    {
      class:
        'card' +
        (s.source === 'phrase' ? ' card-mine' : '') +
        (stale ? ' card-stale' : '') +
        (alt ? ' card-open' : '') +
        (focused('suggestions', i) ? ' focus' : ''),
    },
    s.source === 'phrase' ? el('span', { class: 'mine', title: 'You said this before' }, 'said before') : null,
    head,
  );
  if (alt) node.appendChild(alternativesPanel(s, alt));
  return node;
}

function alternativesPanel(s, alt) {
  let body;
  if (alt.pending) {
    body = [0, 1, 2, 3].map(() => el('span', { class: 'chip chip-ghost', 'aria-hidden': 'true' }));
  } else if (alt.options.length) {
    body = alt.options.map((o, k) =>
      el(
        'button',
        {
          type: 'button',
          class: 'chip chip-alt' + (focused('alternatives', k) ? ' focus' : ''),
          onclick: () => {
            buzz(10);
            send({ type: 'alt', index: k });
          },
        },
        o,
      ),
    );
  } else {
    body = [el('span', { class: 'muted' }, 'No other words found. Type the word with the word key.')];
  }
  const current = s.words[alt.word] || '';
  return el(
    'div',
    { class: 'alts' },
    el(
      'div',
      { class: 'alts-head' },
      el('span', {}, alt.pending ? 'Finding other words with "' + current.charAt(0) + '"' : 'Instead of "' + current + '"'),
      el('button', { type: 'button', class: 'alts-keep', onclick: () => send({ type: 'nav', dir: 'back' }) }, 'Keep'),
    ),
    el('div', { class: 'alts-row' + (alt.pending ? ' is-pending' : '') }, body),
  );
}

function emptySlot(i) {
  const typing = state.typed.length > 0;
  if (state.pending && typing) {
    return el(
      'article',
      { class: 'card card-ghost', 'aria-hidden': 'true' },
      el('div', { class: 'card-main' }, el('div', { class: 'ghost-lines' }, el('i'), el('i'), el('i')), el('span', { class: 'say say-ghost' })),
    );
  }
  // Only the first empty place explains why it is empty.
  let message = null;
  const first = i === state.suggestions.length;
  if (first && typing && !state.services.sentence_model) {
    message = 'The sentence model is not running. Sentences you said before still appear here.';
  } else if (first && typing && i === 0) {
    message = 'No sentence fits these letters yet. A whole word (the word key) helps.';
  } else if (first && i === 0) {
    message = 'Suggestions appear here.';
  }
  return el('article', { class: 'card card-empty' }, message ? el('p', { class: 'empty-text' }, message) : null);
}

function renderCards() {
  const box = $('cards');
  const alt = state.alternatives;
  const open = alt && state.suggestions[alt.suggestion] ? alt : null;
  box.classList.toggle('is-correcting', !!open);
  box.classList.toggle('is-busy', state.pending);
  const slots = [];
  for (let i = 0; i < SLOTS; i++) {
    const s = state.suggestions[i];
    slots.push(s ? card(s, i, open && open.suggestion === i ? open : null) : emptySlot(i));
  }
  box.replaceChildren(...slots);
}

// A lower-case letter is the first letter of a word and is shown as a capital key cap; anything else is a
// whole word, including a locked one-letter word ("I", "A"), which is shown as typed.
function tokenNode(tok) {
  return isLetter(tok) ? el('span', { class: 'token' }, tok.toUpperCase()) : el('span', { class: 'token token-word' }, tok);
}

function renderTyped() {
  const box = $('tokens');
  const t = state.typed.concat(ghost);
  if (!t.length) {
    box.replaceChildren(el('span', { class: 'tokens-empty' }, 'Type the first letter of each word'));
  } else {
    box.replaceChildren(...t.map(tokenNode));
    box.scrollLeft = box.scrollWidth;
  }
  $('backspace').disabled = !t.length;
  $('clear').disabled = !t.length && !state.suggestions.length;
  document.body.classList.toggle('is-full', t.length >= MAX_TOKENS);
}

function renderQuick() {
  const box = $('quick');
  box.replaceChildren(
    ...quick.map((q, i) =>
      el(
        'button',
        {
          type: 'button',
          class: 'quick-btn quick-' + q.id + (focused('quick', i) ? ' focus' : ''),
          onclick: () => sendSpeaking({ type: 'quick', id: q.id }),
        },
        q.label,
      ),
    ),
  );
}

// ------------------------------------------------------------------ the parts built once

function buildKeyboard() {
  const box = $('keyboard');
  KEY_ROWS.forEach((letters, r) => {
    const row = el('div', { class: 'key-row' });
    for (const letter of letters) {
      row.appendChild(el('button', { type: 'button', class: 'key', dataset: { letter } }, letter.toUpperCase()));
    }
    if (r === KEY_ROWS.length - 1) {
      row.appendChild(el('button', { type: 'button', class: 'key key-word', id: 'key-word' }, 'word'));
    }
    box.appendChild(row);
  });
  // pointerdown, not click: each press goes out at once, with no wait for the finger to lift.
  box.addEventListener('pointerdown', (e) => {
    const key = e.target.closest('.key');
    if (!key || key.disabled) return;
    e.preventDefault();
    key.classList.remove('is-hit');
    void key.offsetWidth; // restart the press animation
    key.classList.add('is-hit');
    if (key.id === 'key-word') {
      openSheet();
      return;
    }
    buzz(8);
    pressKey(key.dataset.letter);
  });
  box.addEventListener('animationend', (e) => e.target.classList.remove('is-hit'));
  box.addEventListener('contextmenu', (e) => e.preventDefault());
}

function buildTools() {
  $('backspace').addEventListener('pointerdown', (e) => {
    e.preventDefault();
    if ($('backspace').disabled) return;
    buzz(8);
    send({ type: 'backspace' });
  });
  $('clear').addEventListener('click', () => {
    buzz(12);
    send({ type: 'clear' });
  });
  $('mic').addEventListener('click', () => {
    if (!state) return;
    send({ type: 'listen', on: !state.listening });
  });
  // Drop a misheard line: the hub forgets it, takes down its answer buttons and re-suggests from the letters
  // alone. It never speaks. `at` names the line on show, so a newer one that just arrived is kept.
  $('heard-drop').addEventListener('click', () => {
    if (!state || !state.heard) return;
    buzz(12);
    const action = { type: 'drop_heard' };
    if (state.heard.at !== null) action.at = state.heard.at;
    send(action);
  });
}

// The whole-word sheet: one word, or a sentence typed in full and said as it is.
function openSheet() {
  $('sheet').hidden = false;
  $('word-hint').textContent = '';
  const input = $('word-input');
  input.value = '';
  setTimeout(() => input.focus(), 30);
}

function closeSheet() {
  $('sheet').hidden = true;
  $('word-input').blur();
}

function buildSheet() {
  const input = $('word-input');
  const hintBox = $('word-hint');
  $('word-form').addEventListener('submit', (e) => {
    e.preventDefault();
    const raw = input.value.trim();
    if (!raw) {
      closeSheet();
      return;
    }
    const word = raw.toLowerCase().replace(/[‘’]/g, "'").replace(/[^a-z']/g, '').replace(/^'+|'+$/g, '');
    if (/\s/.test(raw) || raw.includes('-')) {
      hintBox.textContent = 'One word only. Use "Say as typed" for a whole sentence.';
      return;
    }
    if (!word || word.length > MAX_WORD) {
      hintBox.textContent = 'Use letters only, up to ' + MAX_WORD + '.';
      return;
    }
    if (state && state.typed.length >= MAX_TOKENS) {
      hintBox.textContent = 'The line is full (' + MAX_TOKENS + ' words). Say it or delete a word first.';
      return;
    }
    buzz(10);
    if (send({ type: 'word', text: raw.slice(0, 100) })) closeSheet();
  });
  $('word-say').addEventListener('click', () => {
    const raw = input.value.trim();
    if (!raw) {
      hintBox.textContent = 'Type what you want to say first.';
      return;
    }
    if (raw.length > MAX_TEXT) {
      hintBox.textContent = 'At most ' + MAX_TEXT + ' characters.';
      return;
    }
    sendSpeaking({ type: 'speak', text: raw });
    closeSheet();
  });
  $('word-cancel').addEventListener('click', closeSheet);
  $('sheet').addEventListener('pointerdown', (e) => {
    if (e.target === $('sheet')) closeSheet();
  });
  input.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') {
      e.preventDefault();
      closeSheet();
    }
  });
}

// Letters from a hardware keyboard type like the on-screen keys; arrows, Enter and Backspace go to bindKeys.
function bindLetters() {
  window.addEventListener('keydown', (e) => {
    if (e.ctrlKey || e.metaKey || e.altKey || e.isComposing || e.repeat) return;
    const t = e.target;
    if (t && (t.isContentEditable || ['INPUT', 'TEXTAREA', 'SELECT'].includes(t.tagName))) return;
    if (!$('sheet').hidden) return;
    if (/^[a-zA-Z]$/.test(e.key)) {
      e.preventDefault();
      pressKey(e.key.toLowerCase());
    }
  });
}

// Keep the screen on while the page is in front, where the browser allows it (it needs a secure context).
let wakeLock = null;
async function keepAwake() {
  if (!('wakeLock' in navigator) || document.visibilityState !== 'visible' || wakeLock) return;
  try {
    wakeLock = await navigator.wakeLock.request('screen');
    wakeLock.addEventListener('release', () => {
      wakeLock = null;
    });
  } catch {
    wakeLock = null;
  }
}

// ------------------------------------------------------------------ demo: a local stand-in for the hub

const QUESTION_STARTS = new Set(
  ("what what's where where's when who who's whom whose why which how how's can could do does did is are was were " +
    "will would shall should may might must have has had am can't couldn't don't doesn't didn't isn't aren't " +
    "wasn't weren't won't wouldn't shouldn't haven't hasn't hadn't").split(' '),
);
const CAPS = { i: 'I', "i'm": "I'm", "i'll": "I'll", "i'd": "I'd", "i've": "I've" };

function display(words) {
  if (!words.length) return '';
  const shown = words.map((w) => CAPS[w] || w);
  shown[0] = upperFirst(shown[0]);
  return shown.join(' ') + (QUESTION_STARTS.has(words[0]) ? '?' : '.');
}

function matches(tokens, words) {
  if (tokens.length !== words.length) return false;
  return tokens.every((t, i) => (isLetter(t) ? words[i].charAt(0) === t : words[i] === t.toLowerCase()));
}

const DEMO_SCRIPT = [
  { heard: 'Would you like something to drink? Tea or coffee?', buttons: { kind: 'choice', options: ['tea', 'coffee'] } },
  { heard: 'Do you want milk in it?', buttons: { kind: 'yes_no', options: ['yes', 'no'] } },
  { heard: 'How many spoons of sugar would you like?', buttons: { kind: 'scale', options: ['one', 'none', 'two', 'three', 'four'] } },
  { heard: 'How are you feeling today?', buttons: { kind: 'scale', options: ['good', 'okay', 'great', 'tired', 'not great'] } },
  { heard: 'Shall I open the window?', buttons: { kind: 'yes_no', options: ['yes', 'no'] } },
  { heard: 'What would you like for dinner?', buttons: { kind: 'open', options: [] } },
];

const DEMO_SENTENCES = [
  'i would like a cup of tea please',
  'i would love a cup of tea please',
  'i would like a coffee please',
  'i would like some water please',
  'yes please with a little milk',
  'just a little milk please',
  'i am feeling much better today',
  'i am fine thank you',
  'i am a bit tired today',
  'i feel good thanks',
  'i need to rest for a bit',
  'can you help me please',
  'could you say that again please',
  'not right now thank you',
  'pick me up at five please',
  'at ten would be great',
  'how was your day',
  'where are my glasses',
  'what time is it',
  'see you tomorrow',
].map((s) => s.split(' '));

const DEMO_WORDS = {
  a: ['a', 'and', 'are', 'at', 'all', 'after'], b: ['be', 'but', 'bit', 'better', 'back', 'bed'],
  c: ['cup', 'can', 'coffee', 'could', 'come', 'cold'], d: ['do', 'day', 'drink', "don't", 'down'],
  e: ['else', 'eat', 'even', 'evening'], f: ['for', 'fine', 'feel', 'five', 'from'],
  g: ['good', 'go', 'get', 'glass', 'great'], h: ['have', 'how', 'help', 'here', 'home'],
  i: ['i', 'it', 'is', 'in', "i'm"], j: ['just', 'juice'], k: ['know', 'kind'],
  l: ['like', 'love', 'little', 'later', 'lot'], m: ['me', 'my', 'milk', 'more', 'much', 'maybe'],
  n: ['not', 'no', 'now', 'need', 'nice'], o: ['of', 'on', 'one', 'okay', 'out'],
  p: ['please', 'pick', 'put', 'pain'], q: ['quite', 'quick'], r: ['right', 'rest', 'really', 'room'],
  s: ['some', 'so', 'sure', 'sugar', 'soon'], t: ['tea', 'the', 'to', 'thank', 'that', 'today', 'tired'],
  u: ['up', 'us'], v: ['very'], w: ['would', 'with', 'want', 'water', 'window', 'we'], x: ['x'],
  y: ['you', 'yes', 'your'], z: ['zero'],
};

function demoTransport(onHello, onState, onStatus) {
  const phrases = [
    { words: 'could you open the window please'.split(' '), count: 3 },
    { words: 'i need to rest for a bit'.split(' '), count: 2 },
    { words: 'thank you so much'.split(' '), count: 2 },
  ];
  let line = 0;
  const st = {
    heard: { text: DEMO_SCRIPT[0].heard, at: 0 },
    listening: false,
    buttons: { ...DEMO_SCRIPT[0].buttons },
    typed: [],
    suggestions: [],
    pending: false,
    alternatives: null,
    focus: { row: 'buttons', index: 0 },
    speaking: null,
    history: [],
    stats: { keys: 0, taps: 0, chars_spoken: 0, sentences: 0, saved: null },
    version: 1,
    glasses: { driver: 'sim', connected: true, lines: [] },
    // ?demo=1&model=0 shows the page as it is when the sentence model is not running.
    services: { sentence_model: NO_MODEL ? null : 'demo', buttons_model: null, stt: null, tts: 'demo', offline: false },
  };
  const QUICK_SAID = { yes: 'Yes.', no: 'No.', thanks: 'Thank you.', hold: 'One moment, please.', sorry: 'Sorry, that is not what I meant.', again: 'Could you say that again, please?' };

  const push = () => onState(JSON.parse(JSON.stringify(st)));

  const rows = () => {
    if (st.alternatives) return ['alternatives'];
    const out = [];
    if (st.buttons && st.buttons.kind !== 'open' && st.buttons.options.length) out.push('buttons');
    if (st.suggestions.length) out.push('suggestions');
    out.push('quick');
    return out;
  };
  const size = (row) =>
    row === 'alternatives' ? st.alternatives.options.length : row === 'buttons' ? st.buttons.options.length : row === 'suggestions' ? st.suggestions.length : 6;
  const fixFocus = () => {
    const f = st.focus;
    if (!f) return;
    if (!rows().includes(f.row)) st.focus = null;
    else f.index = Math.max(0, Math.min(f.index, size(f.row) - 1));
  };
  const closeAlt = () => {
    const a = st.alternatives;
    if (!a) return;
    st.alternatives = null;
    if (st.focus && st.focus.row === 'alternatives') st.focus = { row: 'suggestions', index: a.suggestion };
    fixFocus();
  };

  function suggestFor(tokens) {
    const out = [];
    const seen = new Set();
    const add = (words, source) => {
      const key = words.join(' ');
      if (out.length >= SLOTS || seen.has(key) || !matches(tokens, words)) return;
      seen.add(key);
      out.push({ words, text: display(words), source });
    };
    const mine = phrases.filter((p) => matches(tokens, p.words)).sort((a, b) => b.count - a.count);
    if (mine.length) add(mine[0].words, 'phrase');
    if (NO_MODEL) return out;
    for (const s of DEMO_SENTENCES) {
      if (s.length >= tokens.length) add(s.slice(0, tokens.length), 'model');
    }
    // Fill with words that fit the letters, the way a guess would.
    for (let v = 0; v < 4 && out.length < SLOTS; v++) {
      add(
        tokens.map((t, j) => {
          if (!isLetter(t)) return t.toLowerCase();
          const list = DEMO_WORDS[t] || [t];
          return list[(j === tokens.length - 1 ? v : 0) % list.length];
        }),
        'model',
      );
    }
    return out;
  }

  function later(ms, version, fn) {
    setTimeout(() => {
      if (st.version !== version) return;
      fn();
      push();
    }, ms);
  }

  function run(effects) {
    for (const e of effects) {
      if (e[0] === 'suggest') {
        const v = st.version;
        const tokens = st.typed.slice();
        later(260 + Math.random() * 220, v, () => {
          st.suggestions = suggestFor(tokens);
          st.pending = false;
          st.alternatives = null;
          if (st.suggestions.length) st.focus = { row: 'suggestions', index: 0 };
          fixFocus();
        });
      } else if (e[0] === 'alternatives') {
        const v = st.version;
        const [, si, wi] = e;
        later(320, v, () => {
          if (!st.alternatives) return;
          const words = st.suggestions[si].words;
          const current = words[wi];
          const pool = [...(DEMO_WORDS[current.charAt(0)] || [])];
          for (const s of DEMO_SENTENCES) if (s[wi] && s[wi].charAt(0) === current.charAt(0)) pool.unshift(s[wi]);
          st.alternatives.options = [...new Set(pool)].filter((w) => w !== current).slice(0, 6);
          st.alternatives.pending = false;
          st.focus = { row: 'alternatives', index: 0 };
          fixFocus();
        });
      } else if (e[0] === 'speak') {
        const [, said, words] = e;
        const w = words || said.toLowerCase().replace(/[^a-z' ]/g, ' ').split(/\s+/).filter(Boolean);
        const known = phrases.find((p) => p.words.join(' ') === w.join(' '));
        if (known) known.count += 1;
        else if (w.length > 1) phrases.push({ words: w, count: 1 });
        st.history.push({ who: 'me', text: said, at: Date.now() / 1000 });
        st.speaking = said;
        st.stats.chars_spoken += said.length;
        st.stats.sentences += 1;
        st.typed = [];
        st.suggestions = [];
        st.alternatives = null;
        st.buttons = null;
        st.pending = false;
        st.focus = null;
        st.version += 1;
        sayAloud(said, () => {
          st.speaking = null;
          push();
        });
      }
    }
  }

  function append(token) {
    if (st.typed.length >= MAX_TOKENS) return [];
    st.typed.push(token);
    st.stats.keys += token.length;
    st.pending = true;
    st.version += 1;
    closeAlt();
    return [['suggest']];
  }

  function backspace() {
    if (!st.typed.length) return [];
    st.typed.pop();
    st.version += 1;
    closeAlt();
    if (st.typed.length) {
      st.pending = true;
      return [['suggest']];
    }
    st.suggestions = [];
    st.pending = false;
    fixFocus();
    return [];
  }

  function nav(dir) {
    if (dir === 'back') {
      if (st.alternatives) {
        closeAlt();
        return [];
      }
      return backspace();
    }
    const present = rows();
    const f = st.focus;
    if (!f || !present.includes(f.row)) {
      st.focus = { row: present[0], index: 0 };
      fixFocus();
      return [];
    }
    const n = size(f.row);
    if (dir === 'left' || dir === 'right') {
      if (n) f.index = (f.index + (dir === 'left' ? -1 : 1) + n) % n;
      return [];
    }
    if (dir === 'up' || dir === 'down') {
      let at = present.indexOf(f.row);
      at = dir === 'up' ? Math.max(0, at - 1) : Math.min(present.length - 1, at + 1);
      st.focus = { row: present[at], index: f.index };
      fixFocus();
      return [];
    }
    if (!n) return [];
    if (f.row === 'alternatives') return reduce({ type: 'alt', index: f.index });
    if (f.row === 'buttons') return reduce({ type: 'button', index: f.index });
    if (f.row === 'suggestions') return reduce({ type: 'choose', index: f.index });
    return reduce({ type: 'quick', id: quick[f.index].id });
  }

  function reduce(a) {
    switch (a.type) {
      case 'key':
        return append(a.letter);
      case 'word': {
        const w = a.text.toLowerCase().replace(/[^a-z']/g, '').replace(/^'+|'+$/g, '');
        if (!w || w.length > MAX_WORD) throw new Error('word must be one word');
        // A one-letter word ("I", "a") is stored in upper case, so it stays that word (as the hub does).
        const token = w.length === 1 ? w.toUpperCase() : w;
        const alt = st.alternatives;
        if (alt && st.suggestions[alt.suggestion]) {
          // A word typed while correcting replaces the word being corrected, as the hub does.
          const words = st.suggestions[alt.suggestion].words;
          st.typed = [...words.slice(0, alt.word), token, ...st.typed.slice(alt.word + 1)].slice(0, MAX_TOKENS);
          st.stats.keys += w.length;
          st.pending = true;
          st.alternatives = null;
          st.focus = null;
          st.version += 1;
          return [['suggest']];
        }
        return append(token);
      }
      case 'backspace':
        return backspace();
      case 'clear':
        st.typed = [];
        st.suggestions = [];
        st.pending = false;
        st.version += 1;
        closeAlt();
        fixFocus();
        return [];
      case 'choose': {
        const s = st.suggestions[a.index];
        if (!s) throw new Error('no suggestion ' + a.index);
        st.stats.taps += 1;
        return [['speak', s.text, s.words.slice()]];
      }
      case 'button': {
        const o = st.buttons && st.buttons.options[a.index];
        if (!o) throw new Error('no button ' + a.index);
        st.stats.taps += 1;
        return [['speak', upperFirst(o), null]];
      }
      case 'quick':
        st.stats.taps += 1;
        return [['speak', QUICK_SAID[a.id], null]];
      case 'correct':
        st.alternatives = { suggestion: a.suggestion, word: a.word, options: [], pending: true };
        st.focus = { row: 'alternatives', index: 0 };
        st.stats.taps += 1;
        return [['alternatives', a.suggestion, a.word]];
      case 'alt': {
        const alt = st.alternatives;
        if (!alt || !alt.options[a.index]) throw new Error('no alternative');
        const words = st.suggestions[alt.suggestion].words;
        const pick = alt.options[a.index];
        st.typed = [...words.slice(0, alt.word), pick.length === 1 ? pick.toUpperCase() : pick, ...st.typed.slice(alt.word + 1)].slice(0, MAX_TOKENS);
        st.stats.taps += 1;
        st.pending = true;
        st.alternatives = null;
        st.focus = { row: 'suggestions', index: alt.suggestion };
        st.version += 1;
        fixFocus();
        return [['suggest']];
      }
      case 'nav':
        return nav(a.dir);
      case 'pad': {
        // As the hub does: on the five-way answers the key says the option in that position (an empty
        // position does nothing); anywhere else it is nav.
        if (!fiveWay(st)) return nav(a.dir);
        let at = padSlots(st.buttons.options.length).indexOf(a.dir);
        if (at < 0) return [];
        if (a.dir === 'ok' && st.focus && st.focus.row === 'buttons') at = st.focus.index;  // OK says the focused one
        st.focus = { row: 'buttons', index: at };
        return reduce({ type: 'button', index: at });
      }
      case 'listen':
        st.listening = a.on === true;
        return [];
      case 'drop_heard': {
        // As the hub does: forget the line and its buttons; letters typed are suggested again. Never speaks.
        if (!st.heard) return [];
        const gone = st.heard;
        st.heard = null;
        st.buttons = null;
        const i = st.history.findLastIndex((t) => t.who === 'other' && t.text === gone.text);
        if (i >= 0) st.history.splice(i, 1);
        st.version += 1;
        closeAlt();
        fixFocus();
        if (st.typed.length) {
          st.pending = true;
          return [['suggest']];
        }
        return [];
      }
      case 'speak':
        st.stats.keys += a.text.length;
        return [['speak', a.text, null]];
      default:
        throw new Error('unknown action type');
    }
  }

  function nextLine() {
    line = (line + 1) % DEMO_SCRIPT.length;
    const item = DEMO_SCRIPT[line];
    st.heard = { text: item.heard, at: Date.now() / 1000 };
    st.history.push({ who: 'other', text: item.heard, at: st.heard.at });
    st.buttons = null;
    st.version += 1;
    closeAlt();
    fixFocus();
    const v = st.version;
    later(300, v, () => {
      st.buttons = { ...item.buttons, options: item.buttons.options.slice() };
      if (rows().includes('buttons') && !st.typed.length) st.focus = { row: 'buttons', index: 0 };
      fixFocus();
    });
    if (st.typed.length) {
      st.pending = true;
      run([['suggest']]);
    }
    push();
  }

  const btn = $('demo-next');
  btn.hidden = false;
  btn.addEventListener('click', nextLine);

  setTimeout(() => {
    onHello({ type: 'hello', app: APP_NAME, quick: DEFAULT_QUICK, keyboard: 'qwerty' });
    onStatus('open');
    st.history.push({ who: 'other', text: st.heard.text, at: Date.now() / 1000 });
    push();
  }, 0);

  return {
    send(action) {
      try {
        run(reduce(action));
      } catch (err) {
        toast(err.message);
      }
      push();
      return true;
    },
  };
}

// In the demo the page speaks with a voice that is on the device, if there is one; otherwise it only shows it.
function sayAloud(text, done) {
  const ms = 600 + text.length * 55;
  const synth = window.speechSynthesis;
  const voices = synth ? synth.getVoices().filter((v) => v.localService && /^en/i.test(v.lang)) : [];
  if (!voices.length) {
    setTimeout(done, ms);
    return;
  }
  const u = new SpeechSynthesisUtterance(text);
  u.voice = voices[0];
  let finished = false;
  const end = () => {
    if (!finished) {
      finished = true;
      done();
    }
  };
  u.onend = end;
  u.onerror = end;
  setTimeout(end, ms * 3); // never stay "speaking" if the voice goes quiet without an end event
  synth.speak(u);
}

// ------------------------------------------------------------------ start

function onHello(msg) {
  if (typeof msg.app === 'string' && msg.app) {
    $('app-name').textContent = msg.app;
    document.title = msg.app;
  }
  const q = arr(msg.quick).filter((x) => x && typeof x.id === 'string' && typeof x.label === 'string');
  if (q.length) quick = q;
  if (state) renderQuick();
}

function onState(raw) {
  hasState = true;
  const before = state ? state.typed : [];
  const next = tidy(raw);
  reconcile(before, next.typed);
  // While letters are still on their way, the suggestions on show are about older typing.
  if (ghost.length) next.pending = true;
  state = next;
  render();
}

function onStatus(s) {
  if (s === 'unpaired') unpaired = true;
  else link = s;
  if (s === 'open') {
    everOpen = true;
    unpaired = false;
  }
  if (s !== 'open') {
    speakLockUntil = 0;
    if (ghost.length) dropGhost();
  }
  renderLink();
}

function start() {
  if (window.__oneLetterPhone) return; // the page lists this module under two paths; run it once
  window.__oneLetterPhone = true;
  document.body.classList.add('is-ready');
  document.title = APP_NAME;
  buildKeyboard();
  buildTools();
  buildSheet();
  bindLetters();
  bindKeys((action) => {
    if (!$('sheet').hidden) return;
    // OK on a suggestion while new ones are being written: the hub would refuse it ("still being written").
    const f = state && state.focus;
    if (!DEMO && action.dir === 'ok' && f && f.row === 'suggestions' && state.pending) return;
    send(action);
  });
  if (DEMO) {
    document.body.classList.add('is-demo');
    transport = demoTransport(onHello, onState, onStatus);
  } else {
    state = tidy({});
    render();
    transport = connect({
      onHello,
      onState,
      onStatus,
      onError: (m) => {
        dropGhost(); // the hub refused something; draw only what it holds
        toast(m);
      },
    });
  }
  keepAwake();
  document.addEventListener('visibilitychange', keepAwake);
  window.addEventListener('pointerdown', keepAwake, { once: true });
}

start();

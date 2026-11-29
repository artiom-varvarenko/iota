// Helpers shared by the phone page and the stage page. No framework, no build step, no network beyond /ws.

const RETRY_FIRST_MS = 300;
const RETRY_MAX_MS = 5000;
// The hub answers every action with a state or an error frame. A link that drops without a close (the venue
// Wi-Fi does this) keeps the socket OPEN; no answer within ACK_MS means the link is dead, so the socket is
// dropped, which also discards the frames the browser still holds, so they never arrive late in a burst.
const ACK_MS = 2500;

// Opens the hub's WebSocket on the same origin and keeps it open. The venue network drops for minutes at a
// time, so it retries with back-off and jitter, and retries at once when the page or the network comes back.
// onStatus gets "connecting", "open", "closed", or "unpaired" (the hub answered 403: it was restarted with a new
// pairing token, so this device must scan the QR code again). send(action) returns false when there is no
// connection; actions are not queued, because a late key press or a late "Say" is worse than a lost one.
export function connect({ onHello, onState, onStatus, onError } = {}) {
  const url = (location.protocol === 'https:' ? 'wss://' : 'ws://') + location.host + '/ws';
  let ws = null;
  let delay = RETRY_FIRST_MS;
  let timer = null;
  let ackTimer = null;

  const status = (s) => {
    if (typeof onStatus === 'function') onStatus(s);
  };

  function handle(raw) {
    if (typeof raw !== 'string' || raw.length > 1_000_000) return;
    let msg;
    try {
      msg = JSON.parse(raw);
    } catch {
      return;
    }
    if (!msg || typeof msg !== 'object') return;
    if (msg.type === 'hello' && typeof onHello === 'function') onHello(msg);
    else if (msg.type === 'state' && msg.state && typeof msg.state === 'object' && typeof onState === 'function') {
      onState(msg.state);
    } else if (msg.type === 'error' && typeof onError === 'function') {
      onError(typeof msg.message === 'string' ? msg.message : 'Something went wrong');
    }
  }

  // A browser never shows the status of a refused WebSocket upgrade, so a socket that closed before it opened
  // asks /api/health, which passes the same pairing check.
  function checkPairing() {
    if (typeof fetch !== 'function') return;
    fetch('/api/health', { cache: 'no-store', credentials: 'same-origin', redirect: 'manual' })
      .then((r) => {
        if (r.status === 403) status('unpaired');
      })
      .catch(() => {
        // the laptop is out of reach: "closed" already says so
      });
  }

  function retry() {
    clearTimeout(timer);
    const wait = delay * (0.75 + Math.random() * 0.5);
    delay = Math.min(delay * 2, RETRY_MAX_MS);
    timer = setTimeout(open, wait);
  }

  function drop(sock) {
    if (ws !== sock) return;
    clearTimeout(ackTimer);
    ackTimer = null;
    ws = null;
    status('closed');
    try {
      sock.close();
    } catch {
      // already closing
    }
    retry();
  }

  function open() {
    clearTimeout(timer);
    status('connecting');
    let sock;
    try {
      sock = new WebSocket(url);
    } catch {
      retry();
      return;
    }
    ws = sock;
    let opened = false;
    sock.addEventListener('open', () => {
      opened = true;
      delay = RETRY_FIRST_MS;
      status('open');
    });
    sock.addEventListener('message', (ev) => {
      if (ws === sock) {
        clearTimeout(ackTimer);
        ackTimer = null;
      }
      handle(ev.data);
    });
    sock.addEventListener('close', () => {
      if (ws !== sock) return;
      clearTimeout(ackTimer);
      ackTimer = null;
      ws = null;
      status('closed');
      if (!opened) checkPairing();
      retry();
    });
    sock.addEventListener('error', () => {
      try {
        sock.close();
      } catch {
        // already closing
      }
    });
  }

  function now() {
    if (ws) return;
    delay = RETRY_FIRST_MS;
    open();
  }

  window.addEventListener('online', now);
  window.addEventListener('offline', () => {
    if (ws) drop(ws);
  });
  document.addEventListener('visibilitychange', () => {
    if (document.visibilityState === 'visible') now();
  });
  open();

  return {
    send(action) {
      if (!ws || ws.readyState !== WebSocket.OPEN) return false;
      ws.send(JSON.stringify(action));
      // Armed once per silence, so repeated taps do not keep pushing the deadline back.
      if (!ackTimer) {
        const sock = ws;
        ackTimer = setTimeout(() => {
          ackTimer = null;
          drop(sock);
        }, ACK_MS);
      }
      return true;
    },
  };
}

const NO_PROPS = new Set(['innerHTML', 'outerHTML', 'insertAdjacentHTML', 'srcdoc']);

// Builds a DOM node. Strings and numbers become text nodes, so text from the hub is never parsed as HTML.
// props: class, dataset {...}, style {...}, on<event> functions, DOM properties (disabled, value, type...),
// anything else as an attribute. null, undefined and false are skipped, in props and in children.
export function el(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(props || {})) {
    if (value === null || value === undefined || value === false) continue;
    if (NO_PROPS.has(key)) throw new Error('el: ' + key + ' is not allowed');
    if (key === 'class' || key === 'className') node.className = String(value);
    else if (key === 'dataset') Object.assign(node.dataset, value);
    else if (key === 'style' && typeof value === 'object') Object.assign(node.style, value);
    else if (key.startsWith('on') && typeof value === 'function') node.addEventListener(key.slice(2).toLowerCase(), value);
    else if (key in node && !key.includes('-')) node[key] = value;
    else node.setAttribute(key, value === true ? '' : String(value));
  }
  const add = (child) => {
    if (child === null || child === undefined || child === false) return;
    if (Array.isArray(child)) child.forEach(add);
    else if (child instanceof Node) node.appendChild(child);
    else node.appendChild(document.createTextNode(String(child)));
  };
  children.forEach(add);
  return node;
}

const NAV_KEYS = {
  ArrowLeft: 'left',
  ArrowRight: 'right',
  ArrowUp: 'up',
  ArrowDown: 'down',
  Enter: 'ok',
  ' ': 'ok',
  Spacebar: 'ok',
  Backspace: 'back',
  Escape: 'back',
};

// The five keys of a direction pad, in the order answer options take them (oneletter/state.py PAD): the
// first, most likely option in the centre (OK), then left, right, up, down. Two options take the centre and
// the right, so they still read in order. More than five do not fit: [] (the pages show a plain row).
export const PAD = ['ok', 'left', 'right', 'up', 'down'];
export function padSlots(n) {
  if (!(n > 0 && n <= PAD.length)) return [];
  return n === 2 ? ['ok', 'right'] : PAD.slice(0, n);
}

// As state.five_way: the answers are on screen as a pad and a pad key picks one directly.
export function fiveWay(s) {
  const b = s && s.buttons;
  if (!b || b.kind === 'open' || !Array.isArray(b.options) || !padSlots(b.options.length).length) return false;
  if ((s.typed && s.typed.length) || s.alternatives) return false;
  return !s.focus || s.focus.row === 'buttons';
}

// Hardware keys (a Bluetooth remote such as the Flipper Zero shows up as a keyboard) become actions: the
// arrows and OK are `pad` (on the five-way answers the hub says the option in that position at once,
// anywhere else it is the same as `nav`), Backspace and Escape are `nav` back. A key held down repeats as
// `nav` only, so holding a key never answers. Keys typed into a text field are left alone. send also gets
// the key event, so a page can tell Space from Enter. Returns a function that removes the listener.
export function bindKeys(send) {
  // A Flipper Zero Back press sends Backspace (already a nav back) and then the consumer key AC Back, which
  // the browser treats as history back and would leave the page. Swallow it, and keep one history entry
  // in hand so a system Back gesture stays on the page too.
  try {
    history.pushState({ oneLetter: true }, '');
    window.addEventListener('popstate', () => history.pushState({ oneLetter: true }, ''));
  } catch (_) { /* history not available (file://, sandbox): nothing to guard */ }
  const onKey = (e) => {
    if (e.key === 'BrowserBack' || e.key === 'GoBack') { e.preventDefault(); return; }
    if (e.defaultPrevented || e.isComposing || e.ctrlKey || e.metaKey || e.altKey) return;
    const t = e.target;
    if (t && (t.isContentEditable || ['INPUT', 'TEXTAREA', 'SELECT'].includes(t.tagName))) return;
    const dir = NAV_KEYS[e.key];
    if (!dir) return;
    e.preventDefault();
    // Holding OK or back must not repeat: one press is one choice.
    if (e.repeat && (dir === 'ok' || dir === 'back')) return;
    send(dir === 'back' || e.repeat ? { type: 'nav', dir } : { type: 'pad', dir }, e);
  };
  window.addEventListener('keydown', onKey);
  return () => window.removeEventListener('keydown', onKey);
}

// One token of `typed`: a lower-case single letter is the first letter of a word; anything else, including an
// upper-case single letter (a locked one-letter word such as "I" or "A"), is a whole word.
export function isLetter(token) {
  return typeof token === 'string' && token.length === 1 && token !== token.toUpperCase();
}

// 0.734 -> "73%", null -> "-"
export function percent(x) {
  if (x === null || x === undefined || typeof x !== 'number' || !Number.isFinite(x)) return '-';
  return Math.round(x * 100) + '%';
}

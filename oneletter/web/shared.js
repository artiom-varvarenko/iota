// Helpers shared by the phone page and the stage page. No framework, no build step, no network beyond /ws.

const RETRY_FIRST_MS = 300;
const RETRY_MAX_MS = 5000;

// Opens the hub's WebSocket on the same origin and keeps it open. The venue network drops for minutes at a
// time, so it retries with back-off and jitter, and retries at once when the page or the network comes back.
// onStatus gets "connecting", "open" or "closed". send(action) returns false when there is no connection;
// actions are not queued, because a late key press or a late "Say" is worse than a lost one.
export function connect({ onHello, onState, onStatus, onError } = {}) {
  const url = (location.protocol === 'https:' ? 'wss://' : 'ws://') + location.host + '/ws';
  let ws = null;
  let delay = RETRY_FIRST_MS;
  let timer = null;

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

  function retry() {
    clearTimeout(timer);
    const wait = delay * (0.75 + Math.random() * 0.5);
    delay = Math.min(delay * 2, RETRY_MAX_MS);
    timer = setTimeout(open, wait);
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
    sock.addEventListener('open', () => {
      delay = RETRY_FIRST_MS;
      status('open');
    });
    sock.addEventListener('message', (ev) => handle(ev.data));
    sock.addEventListener('close', () => {
      if (ws !== sock) return;
      ws = null;
      status('closed');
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
  document.addEventListener('visibilitychange', () => {
    if (document.visibilityState === 'visible') now();
  });
  open();

  return {
    send(action) {
      if (!ws || ws.readyState !== WebSocket.OPEN) return false;
      ws.send(JSON.stringify(action));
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

// Hardware keys (a Bluetooth remote such as the Flipper Zero shows up as a keyboard) become nav actions.
// Keys typed into a text field are left alone. Returns a function that removes the listener.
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
    send({ type: 'nav', dir });
  };
  window.addEventListener('keydown', onKey);
  return () => window.removeEventListener('keydown', onKey);
}

// 0.734 -> "73%", null -> "-"
export function percent(x) {
  if (x === null || x === undefined || typeof x !== 'number' || !Number.isFinite(x)) return '-';
  return Math.round(x * 100) + '%';
}

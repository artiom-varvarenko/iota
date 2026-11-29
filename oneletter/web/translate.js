// Live translation on the pages (docs/translation.md). Only state.translation is read; it is absent when
// translation is off, and then these functions draw nothing and remove what they drew before.
// The stage shows both languages; the phone shows only the label (it stays in the user's language).

function obj(x) { return x && typeof x === "object" ? x : null; }
function str(x) { return typeof x === "string" ? x : ""; }

export function translationLabel(state) {
  const t = obj(state && state.translation);
  const name = t ? str(t.name) || str(t.lang) : "";
  return name ? `translation on: ${name}` : "";
}

// What the other language has for an English line: t.heard for the other person, t.said for the user.
// null: nothing (translation off, or not known yet); "" never comes back.
export function otherText(state, who, english) {
  const t = obj(state && state.translation);
  if (!t) return null;
  const table = obj(who === "me" ? t.said : t.heard);
  const v = table ? table[english] : undefined;
  return typeof v === "string" && v ? v : null;
}

function line(doc, cls, label, text) {
  const div = doc.createElement("div");
  div.className = cls;
  const tag = doc.createElement("span");
  tag.className = "tr-lang";
  tag.textContent = label;
  div.append(tag, doc.createTextNode(text));
  return div;
}

function badge(doc, parent, cls, before) {
  let b = parent.querySelector(":scope > .tr-badge");
  if (!b) {
    b = doc.createElement("span");
    b.className = cls;
    if (before) parent.insertBefore(b, before);
    else parent.append(b);
  }
  return b;
}

// After stage.js has drawn: the label in the header, the other person's own words under "They said", and
// under each bubble of the conversation the other language (theirs: what they said; mine: what was spoken).
export function drawStageTranslation(state, doc = document) {
  const label = translationLabel(state);
  const badges = doc.querySelector(".badges");
  if (badges) {
    const b = badge(doc, badges, "badge badge-demo tr-badge", badges.firstChild);
    b.textContent = label;
    b.hidden = !label;
  }
  for (const old of doc.querySelectorAll(".tr-line")) old.remove();
  if (!label) return;
  const t = obj(state.translation);
  const lang = str(t.lang).toUpperCase();
  const heard = state.heard && str(state.heard.text);
  const box = doc.getElementById("heard-now");
  const own = heard ? otherText(state, "other", heard) : null;
  if (box && own) box.append(line(doc, "tr-line tr-heard", lang, own));
  const talk = doc.getElementById("talk");
  const turns = Array.isArray(state.history) ? state.history : [];
  const bubbles = talk ? talk.querySelectorAll(".bubble") : [];
  if (bubbles.length !== turns.length) return; // drawn differently: leave it rather than mislabel
  turns.forEach((turn, i) => {
    const other = otherText(state, turn.who, str(turn.text));
    if (other) bubbles[i].append(line(doc, "tr-line", lang, other));
    else if (turn.who === "me" && t.said && Object.hasOwn(t.said, str(turn.text))) {
      bubbles[i].append(line(doc, "tr-line tr-failed", lang, "(said in English)"));
    }
  });
}

// The phone: one small pill beside "They said" (the status bar has no room left on a narrow phone).
export function drawPhoneTranslation(state, doc = document) {
  const label = translationLabel(state);
  const head = doc.querySelector("#heard .bubble-head");
  if (!head) return;
  const label0 = head.querySelector(".bubble-label");
  const b = badge(doc, head, "pill pill-quiet tr-badge", label0 ? label0.nextSibling : head.firstChild);
  b.textContent = label;
  b.hidden = !label;
}

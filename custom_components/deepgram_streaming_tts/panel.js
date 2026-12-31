/* The page of Deepgram Streaming TTS. One file, no build step.
   The texts of the commands are not trusted: they only go through textContent. */

const DOMAIN = "deepgram_streaming_tts";
const LOW_WORD = 0.7;
const LOW_TURN = 0.8;

const EN = {
  menu: "Open the sidebar",
  refresh: "Refresh",
  month: "This month",
  commands: "Commands",
  audio: "Audio",
  cost: "Cost",
  failures: "Failed",
  wait: "Median wait",
  balance: "Balance",
  estimate: "estimate",
  real: "real",
  partly: (n, all) => `real for ${n} of ${all}`,
  project: "Whole Deepgram project, this month",
  projectNote: "Includes text-to-speech and every other use of the project.",
  spent: "Spent",
  requests: "Requests",
  spoken: "Text-to-speech characters",
  missing: (scopes) => `For the real figures the API key lacks these permissions: ${scopes}.`,
  settings: "Settings",
  changeKey: "Change the API key",
  loading: "Loading…",
  save: "Save",
  saveAndDelete: "Save and delete",
  saved: "Saved.",
  historyWarning: "Turning off the history deletes the commands, the totals and the saved audio. It cannot be undone.",
  audioWarning: "Turning off the audio deletes the recordings saved so far. It cannot be undone.",
  accountFailed: "Could not read the figures of the account.",
  model: "Model",
  use: "Use this model",
  modelSaved: "In use from the next command.",
  modelWarning: (names) =>
    `This model does not have the language of: ${names}. These assistants would lose this speech-to-text engine.`,
  history: "Commands",
  problems: "Only problems",
  clear: "Clear",
  clearTitle: "Clear the history?",
  clearText: "This deletes the commands, the monthly totals and the saved audio. It cannot be undone.",
  cancel: "Cancel",
  empty: "No commands yet. What you say to Assist will appear here.",
  noProblems: "No problems.",
  off: "The history is off. Turn it on in the options of the integration.",
  noText: "(no text)",
  confidence: "Confidence",
  length: "Length",
  waited: "Wait",
  sent: "Sent",
  received: "Received",
  language: "Language",
  options: "Options",
  smart_format: "smart formatting",
  punctuate: "punctuation",
  numerals: "numbers as digits",
  none: "none",
  liveSeconds: "Live audio",
  recordedSeconds: "Recording",
  listen: "Listen",
  noAudio: "The recording is no longer there.",
  pieces: "Pieces",
  notFinal: "not confirmed",
  path: "Path",
  streaming: "live",
  fallback: "recording, after the live connection failed",
  liveError: "Live connection",
  error: "Error",
  connect: "Connection opened in",
  finish: "Text after the end of the audio",
  requestLive: "Request id, live",
  requestRecorded: "Request id, recording",
  remove: "Delete this command",
  failed: "failed",
  resent: "resent",
  low: "low confidence",
  loadError: "Could not read the history.",
  actionError: "It did not work. Try again.",
};

const IT = {
  menu: "Apri la barra laterale",
  refresh: "Aggiorna",
  month: "Questo mese",
  commands: "Comandi",
  audio: "Audio",
  cost: "Costo",
  failures: "Falliti",
  wait: "Attesa mediana",
  balance: "Credito",
  estimate: "stima",
  real: "reale",
  partly: (n, all) => `reale per ${n} su ${all}`,
  project: "Tutto il progetto Deepgram, questo mese",
  projectNote: "Comprende la sintesi vocale e ogni altro uso del progetto.",
  spent: "Speso",
  requests: "Richieste",
  spoken: "Caratteri di sintesi vocale",
  missing: (scopes) => `Per i dati reali alla chiave API mancano questi permessi: ${scopes}.`,
  settings: "Impostazioni",
  changeKey: "Cambia la chiave API",
  loading: "Caricamento…",
  save: "Salva",
  saveAndDelete: "Salva e cancella",
  saved: "Salvato.",
  historyWarning: "Se disattivi la cronologia, i comandi, i totali e l'audio salvato vengono cancellati. Non si può annullare.",
  audioWarning: "Se disattivi l'audio, le registrazioni salvate finora vengono cancellate. Non si può annullare.",
  accountFailed: "Impossibile leggere i dati dell'account.",
  model: "Modello",
  use: "Usa questo modello",
  modelSaved: "In uso dal prossimo comando.",
  modelWarning: (names) =>
    `Questo modello non ha la lingua di: ${names}. Questi assistenti perderebbero questo motore di riconoscimento vocale.`,
  history: "Comandi",
  problems: "Solo problemi",
  clear: "Cancella",
  clearTitle: "Cancellare la cronologia?",
  clearText: "Cancella i comandi, i totali mensili e l'audio salvato. Non si può annullare.",
  cancel: "Annulla",
  empty: "Ancora nessun comando. Quello che dici ad Assist apparirà qui.",
  noProblems: "Nessun problema.",
  off: "La cronologia è disattivata. Attivala nelle opzioni dell'integrazione.",
  noText: "(nessun testo)",
  confidence: "Sicurezza",
  length: "Durata",
  waited: "Attesa",
  sent: "Inviato",
  received: "Ricevuto",
  language: "Lingua",
  options: "Opzioni",
  smart_format: "formattazione intelligente",
  punctuate: "punteggiatura",
  numerals: "numeri in cifre",
  none: "nessuna",
  liveSeconds: "Audio dal vivo",
  recordedSeconds: "Registrazione",
  listen: "Ascolta",
  noAudio: "La registrazione non c'è più.",
  pieces: "Pezzi",
  notFinal: "non confermato",
  path: "Percorso",
  streaming: "dal vivo",
  fallback: "registrazione, dopo l'errore del collegamento dal vivo",
  liveError: "Collegamento dal vivo",
  error: "Errore",
  connect: "Collegamento aperto in",
  finish: "Testo dopo la fine dell'audio",
  requestLive: "Id richiesta, dal vivo",
  requestRecorded: "Id richiesta, registrazione",
  remove: "Cancella questo comando",
  failed: "fallito",
  resent: "reinviato",
  low: "poco sicuro",
  loadError: "Impossibile leggere la cronologia.",
  actionError: "Non ha funzionato. Riprova.",
};

// Home Assistant's own dialogs cannot be opened from here: they need its internal
// modules. These are the same flows, with the same texts, drawn by this page.
const FLOWS = {
  options: { path: "config/config_entries/options/flow", start: (entry) => ({ handler: entry }) },
  config: {
    path: "config/config_entries/flow",
    start: (entry) => ({ handler: DOMAIN, entry_id: entry }), // reconfigure
  },
};

const SETTINGS_ICON =
  "M12,8A4,4 0 0,1 16,12A4,4 0 0,1 12,16A4,4 0 0,1 8,12A4,4 0 0,1 12,8M12,10A2,2 0 0,0 10,12A2,2 0 0,0 12,14A2,2 0 0,0 14,12A2,2 0 0,0 12,10M10,22C9.75,22 9.54,21.82 9.5,21.58L9.13,18.93C8.5,18.68 7.96,18.34 7.44,17.94L4.95,18.95C4.73,19.03 4.46,18.95 4.34,18.73L2.34,15.27C2.21,15.05 2.27,14.78 2.46,14.63L4.57,12.97L4.5,12L4.57,11L2.46,9.37C2.27,9.22 2.21,8.95 2.34,8.73L4.34,5.27C4.46,5.05 4.73,4.96 4.95,5.05L7.44,6.05C7.96,5.66 8.5,5.32 9.13,5.07L9.5,2.42C9.54,2.18 9.75,2 10,2H14C14.25,2 14.46,2.18 14.5,2.42L14.87,5.07C15.5,5.32 16.04,5.66 16.56,6.05L19.05,5.05C19.27,4.96 19.54,5.05 19.66,5.27L21.66,8.73C21.79,8.95 21.73,9.22 21.54,9.37L19.43,11L19.5,12L19.43,13L21.54,14.63C21.73,14.78 21.79,15.05 21.66,15.27L19.66,18.73C19.54,18.95 19.27,19.04 19.05,18.95L16.56,17.95C16.04,18.34 15.5,18.68 14.87,18.93L14.5,21.58C14.46,21.82 14.25,22 14,22H10M11.25,4L10.88,6.61C9.68,6.86 8.62,7.5 7.85,8.39L5.44,7.35L4.69,8.65L6.8,10.2C6.4,11.37 6.4,12.64 6.8,13.8L4.68,15.36L5.43,16.66L7.86,15.62C8.63,16.5 9.68,17.14 10.87,17.38L11.24,20H12.76L13.13,17.39C14.32,17.14 15.37,16.5 16.14,15.62L18.57,16.66L19.32,15.36L17.2,13.81C17.6,12.64 17.6,11.37 17.2,10.2L19.31,8.65L18.56,7.35L16.15,8.39C15.38,7.5 14.32,6.86 13.12,6.62L12.75,4H11.25Z";
const MENU_ICON = "M3,6H21V8H3V6M3,11H21V13H3V11M3,16H21V18H3V16Z";
const REFRESH_ICON =
  "M17.65,6.35C16.2,4.9 14.21,4 12,4A8,8 0 0,0 4,12A8,8 0 0,0 12,20C15.73,20 18.84,17.45 19.73,14H17.65C16.83,16.33 14.61,18 12,18A6,6 0 0,1 6,12A6,6 0 0,1 12,6C13.66,6 15.14,6.69 16.22,7.78L13,11H20V4L17.65,6.35Z";

const STYLE = `
:host { display: block; min-height: 100vh; background: var(--primary-background-color, #fafafa);
  color: var(--primary-text-color, #212121); font-size: 14px; line-height: 1.45;
  font-family: var(--ha-font-family-body, var(--paper-font-body1_-_font-family, Roboto, sans-serif)); }
* { box-sizing: border-box; }
[hidden] { display: none !important; }
header { position: sticky; top: 0; z-index: 2; display: flex; align-items: center; gap: 8px;
  height: calc(var(--header-height, 56px) + var(--safe-area-inset-top, env(safe-area-inset-top, 0px)));
  padding: var(--safe-area-inset-top, env(safe-area-inset-top, 0px)) 12px 0;
  background: var(--app-header-background-color, #03a9f4); color: var(--app-header-text-color, #fff);
  border-bottom: var(--app-header-border-bottom, none); }
h1 { flex: 1; margin: 0 4px; font-size: 20px; font-weight: 400; }
main { max-width: 1040px; margin: 0 auto; padding: 16px 16px 32px; display: grid; gap: 16px; }
h2 { margin: 0; font-size: 16px; font-weight: 500; }
h3 { margin: 0 0 6px; font-size: 14px; font-weight: 500; }
.card { min-width: 0; background: var(--ha-card-background, var(--card-background-color, #fff));
  border: 1px solid var(--ha-card-border-color, var(--divider-color, #e0e0e0));
  border-radius: var(--ha-card-border-radius, 12px); padding: 16px; }
.head { display: flex; flex-wrap: wrap; align-items: center; gap: 8px 16px; }
.head h2 { flex: 1; }
.soft { color: var(--secondary-text-color, #727272); }
.small { font-size: 12px; }
.tiles { display: grid; grid-template-columns: repeat(auto-fit, minmax(120px, 1fr)); gap: 16px; margin: 12px 0 0; }
.tiles dt { color: var(--secondary-text-color, #727272); font-size: 12px; }
.tiles dd { margin: 0; font-size: 20px; font-variant-numeric: tabular-nums; }
.tiles dd small { display: block; font-size: 12px; color: var(--secondary-text-color, #727272); }
.project { margin-top: 16px; padding-top: 16px; border-top: 1px solid var(--divider-color, #e0e0e0); }
.project .tiles dd { font-size: 16px; }
p { margin: 12px 0 0; }
button, select { font: inherit; color: inherit; min-height: 40px; border-radius: 8px; }
button { cursor: pointer; background: none; border: 1px solid var(--divider-color, #e0e0e0); padding: 0 14px; }
button:disabled { cursor: default; opacity: .5; }
button.main { background: var(--primary-color, #03a9f4); border-color: transparent; color: var(--text-primary-color, #fff); }
button.danger { color: var(--error-color, #db4437); }
button.icon { width: 40px; padding: 0; border: 0; display: grid; place-items: center; border-radius: 50%; }
button.icon svg { width: 24px; height: 24px; fill: currentColor; }
:focus-visible { outline: 2px solid var(--primary-color, #03a9f4); outline-offset: 2px; }
header :focus-visible { outline-color: currentColor; }
select { padding: 0 8px; border: 1px solid var(--divider-color, #e0e0e0); min-width: 0; flex: 0 1 260px;
  background: var(--card-background-color, #fff); }
.row { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; margin-top: 12px; }
.warning { padding: 8px 12px; border-left: 4px solid var(--warning-color, #ffa600); border-radius: 4px;
  background: color-mix(in srgb, var(--warning-color, #ffa600) 12%, transparent); }
label.check { display: flex; align-items: center; gap: 8px; min-height: 40px; cursor: pointer; }
input[type=checkbox] { width: 18px; height: 18px; margin: 0; accent-color: var(--primary-color, #03a9f4); }
.list { padding: 16px 0 0; overflow: hidden; }
.list > .head { padding: 0 16px 12px; }
.empty { margin: 0; padding: 32px 16px; text-align: center; border-top: 1px solid var(--divider-color, #e0e0e0); }
.columns, summary { display: grid; grid-template-columns: 132px minmax(0, 1fr) 84px 72px 72px 84px; gap: 4px 12px; padding: 10px 16px; }
.columns { padding-top: 4px; font-size: 12px; color: var(--secondary-text-color, #727272); }
.columns :nth-child(n+3), .fact { text-align: right; }
.fact { position: relative; }
.fact, .time { font-variant-numeric: tabular-nums; color: var(--secondary-text-color, #727272); }
.fact span { position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%); }
details { border-top: 1px solid var(--divider-color, #e0e0e0); }
summary { cursor: pointer; list-style: none; align-items: baseline; }
summary::-webkit-details-marker { display: none; }
summary:hover, details[open] > summary { background: var(--secondary-background-color, #e5e5e5); }
summary:focus-visible { outline-offset: -2px; }
.text { overflow-wrap: anywhere; }
.tag { display: inline-block; margin-left: 8px; padding: 0 6px; border-radius: 4px; font-size: 12px; white-space: nowrap;
  color: var(--primary-text-color, #212121); background: color-mix(in srgb, var(--warning-color, #ffa600) 25%, transparent); }
.tag.bad { background: color-mix(in srgb, var(--error-color, #db4437) 25%, transparent); }
.more { display: grid; grid-template-columns: 1fr 1fr; gap: 20px 32px; padding: 12px 16px 16px; }
.more section { min-width: 0; }
.more dl { display: grid; grid-template-columns: minmax(96px, auto) minmax(0, 1fr); gap: 4px 12px; margin: 0; }
.more dt { color: var(--secondary-text-color, #727272); }
.more dd { margin: 0; overflow-wrap: anywhere; }
.more .foot { grid-column: 1 / -1; display: flex; flex-wrap: wrap; gap: 8px; align-items: center; }
.foot .danger { margin-left: auto; }
.piece + .piece { margin-top: 4px; }
mark { color: inherit; border-radius: 3px; padding: 0 2px;
  background: color-mix(in srgb, var(--warning-color, #ffa600) 30%, transparent); }
mark small { margin-left: 3px; }
audio { width: 100%; max-width: 360px; height: 40px; }
dialog { max-width: min(400px, calc(100vw - 32px)); padding: 20px; border: 0; border-radius: 16px;
  color: var(--primary-text-color, #212121); background: var(--card-background-color, #fff); }
dialog::backdrop { background: rgba(0, 0, 0, .5); }
dialog .row { justify-content: flex-end; margin-top: 20px; }
dialog.flow { width: min(560px, calc(100vw - 32px)); max-width: none; max-height: calc(100dvh - 32px);
  padding: 0; overflow: hidden; }
.flow form { display: flex; flex-direction: column; max-height: inherit; }
.flow h2 { padding: 20px 20px 12px; font-size: 20px; }
.flow .body { flex: 1; min-height: 0; overflow-y: auto; padding: 0 20px 16px; display: grid; gap: 16px; }
.flow .body > p { margin: 0; }
.flow .row { margin: 0; padding: 12px 20px calc(12px + env(safe-area-inset-bottom, 0px));
  border-top: 1px solid var(--divider-color, #e0e0e0); }
.field { display: grid; gap: 4px; }
.field.switch { grid-template-columns: minmax(0, 1fr) auto; gap: 4px 16px; align-items: center; }
.field.switch input { grid-column: 2; grid-row: 1; }
.field.switch .soft, .field .error { grid-column: 1 / -1; }
.field label { cursor: pointer; }
.field select, .field input:not([type=checkbox]) { width: 100%; min-height: 44px; padding: 0 12px; font: inherit;
  color: inherit; background: var(--secondary-background-color, #e5e5e5); border-radius: 8px;
  border: 1px solid var(--divider-color, #e0e0e0); }
.field input[type=checkbox] { appearance: none; width: 40px; height: 24px; border-radius: 12px; cursor: pointer;
  background: var(--secondary-text-color, #727272); transition: background .15s; }
.field input[type=checkbox]::before { content: ""; display: block; width: 18px; height: 18px; margin: 3px;
  border-radius: 50%; background: #fff; transition: transform .15s; }
.field input[type=checkbox]:checked { background: var(--primary-color, #03a9f4); }
.field input[type=checkbox]:checked::before { transform: translateX(16px); }
.error { color: var(--error-color, #db4437); }
button.main.danger { color: #fff; background: var(--error-color, #db4437); }
@media (max-width: 700px) {
  dialog.flow { width: 100vw; height: 100dvh; max-height: none; border-radius: 0; }
  .flow form { height: 100%; }
  .flow h2 { padding-top: calc(20px + env(safe-area-inset-top, 0px)); }
  main { padding: 8px 8px 24px; gap: 8px; }
  .tiles { grid-template-columns: 1fr 1fr; gap: 12px; }
  .columns { display: none; }
  summary { display: flex; flex-wrap: wrap; gap: 2px 14px; padding: 12px 16px; }
  .time { order: 1; }
  .text { flex: 1 0 100%; font-size: 16px; }
  .fact { order: 2; text-align: left; }
  .time, .fact { font-size: 12px; }
  .fact span { position: static; clip-path: none; }
  .fact.none { display: none; }
  .more { grid-template-columns: minmax(0, 1fr); }
  .more dl { grid-template-columns: 34% minmax(0, 1fr); }
  select { flex: 1 1 100%; }
}
`;

/** Make an element; strings become text, never markup. */
function el(tag, attributes = {}, ...children) {
  const node = document.createElement(tag);
  for (const [name, value] of Object.entries(attributes)) {
    if (name.startsWith("on")) node.addEventListener(name.slice(2), value);
    else if (value === true) node.setAttribute(name, "");
    else if (value !== false && value != null) node.setAttribute(name, value);
  }
  node.append(...children.filter((child) => child != null));
  return node;
}

function icon(path) {
  const space = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(space, "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("aria-hidden", "true");
  const shape = document.createElementNS(space, "path");
  shape.setAttribute("d", path);
  svg.append(shape);
  return svg;
}

const isLow = (turn) => turn.confidence != null && turn.confidence < LOW_TURN;
const isProblem = (turn) =>
  Boolean(turn.error) || !turn.text || turn.path === "fallback" || isLow(turn);

class DeepgramStreamingTtsPanel extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._turns = [];
    this._totals = {};
    this._rows = new Map();
    this._urls = [];
    this._reload = () => this._load();
    this._flows = new Set(); // what closes the dialogs that are open
  }

  set hass(hass) {
    const before = this._hass;
    this._hass = hass;
    if (!before || before.language !== hass.language) this._build();
    else if (before.dockedSidebar !== hass.dockedSidebar) this._showMenu();
    if (this.isConnected) this._start();
  }

  set narrow(narrow) {
    this._narrow = narrow;
    this._showMenu();
  }

  connectedCallback() {
    if (this._hass) this._start();
  }

  disconnectedCallback() {
    this._closeFlows();
    this._subscription?.then((stop) => stop()).catch(() => {});
    this._subscription = undefined;
    this._hass?.connection.removeEventListener("ready", this._reload);
    this._urls.splice(0).forEach((url) => URL.revokeObjectURL(url));
    this._rows.clear();
    this._list?.replaceChildren();
  }

  _start() {
    if (this._subscription) return;
    this._subscription = this._hass.connection.subscribeMessage((event) => this._event(event), {
      type: `${DOMAIN}/subscribe`,
    });
    this._subscription.catch(() => this._showError(this._t.loadError));
    // After a lost connection some turns may have been missed
    this._hass.connection.addEventListener("ready", this._reload);
    this._load();
    this._loadModels();
    this._loadAccount(false);
  }

  _call(command, data = {}) {
    return this._hass.callWS({ type: `${DOMAIN}/${command}`, ...data });
  }

  /** Run what a button asks for, and say so if it fails. */
  async _act(button, work) {
    button.disabled = true;
    try {
      this._showError("");
      await work();
    } catch (err) {
      this._showError(this._t.actionError);
    }
    button.disabled = false;
  }

  _event(event) {
    if (!event.turn) {
      this._load();
      this._loadAccount(false); // the key may be another one
      return;
    }
    this._totals = event.totals;
    const at = this._turns.findIndex((turn) => turn.id === event.turn.id);
    if (at < 0) this._turns.push(event.turn);
    else this._turns[at] = event.turn;
    this._turns = this._turns.slice(-200);
    this._drawSummary();
    this._drawList();
  }

  async _load() {
    try {
      const data = await this._call("list");
      this._entryId = data.entry_id;
      this._turns = data.turns;
      this._totals = data.totals;
      const changed = this._settings?.model !== data.settings.model;
      this._settings = data.settings;
      this._showError("");
      this._drawSummary();
      this._drawList();
      if (changed) this._drawModels();
    } catch (err) {
      this._showError(this._t.loadError);
    }
  }

  async _loadModels() {
    try {
      this._models = await this._call("models");
    } catch (err) {
      this._models = undefined;
    }
    this._drawModels();
  }

  async _loadAccount(refresh) {
    try {
      this._account = await this._call("account", { refresh });
    } catch (err) {
      this._account = { failed: true, missing: [] };
    }
    this._drawAccount();
  }

  // Numbers

  _number(value, digits = 0, least = digits) {
    return new Intl.NumberFormat(this._language, {
      maximumFractionDigits: digits,
      minimumFractionDigits: least,
    }).format(value);
  }

  _money(value) {
    return new Intl.NumberFormat(this._language, {
      style: "currency",
      currency: "USD",
      currencyDisplay: "narrowSymbol",
      minimumFractionDigits: 2,
      maximumFractionDigits: value < 0.1 ? 4 : 2,
    }).format(value);
  }

  _seconds(value) {
    return `${this._number(value, 1)} s`;
  }

  _wait(ms) {
    return ms == null ? "–" : ms < 1000 ? `${ms} ms` : `${this._number(ms / 1000, 1)} s`;
  }

  _percent(value) {
    return value == null ? "–" : `${Math.round(value * 100)}%`;
  }

  _time(turn) {
    const at = new Date(turn.at * 1000);
    const today = at.toDateString() === new Date().toDateString();
    const zone =
      this._hass.locale?.time_zone === "server" ? this._hass.config?.time_zone : undefined;
    return new Intl.DateTimeFormat(this._language, {
      hour: "2-digit",
      minute: "2-digit",
      timeZone: zone,
      ...(today ? {} : { day: "numeric", month: "short" }),
    }).format(at);
  }

  // Drawing

  _build() {
    this._language = this._hass.language || "en";
    this._t = this._language.startsWith("it") ? IT : EN;
    const t = this._t;
    const root = this.shadowRoot;
    this._closeFlows();
    root.replaceChildren();
    this._rows.clear();

    this._menu = el("button", { class: "icon", "aria-label": t.menu, title: t.menu }, icon(MENU_ICON));
    this._menu.addEventListener("click", () =>
      this.dispatchEvent(new Event("hass-toggle-menu", { bubbles: true, composed: true })),
    );
    const refresh = el(
      "button",
      { class: "icon", "aria-label": t.refresh, title: t.refresh },
      icon(REFRESH_ICON),
    );
    refresh.addEventListener("click", () =>
      this._act(refresh, () =>
        Promise.all([this._load(), this._loadModels(), this._loadAccount(true)]),
      ),
    );

    this._settingsButton = el(
      "button",
      {
        class: "icon",
        "aria-label": t.settings,
        title: t.settings,
        "aria-haspopup": "dialog",
        onclick: () => this._openFlow("options"),
      },
      icon(SETTINGS_ICON),
    );

    this._error = el("p", { class: "warning", role: "alert", style: "margin:0", hidden: true });
    this._summary = el("dl", { class: "tiles" });
    this._balance = el("div", { style: "display:contents" });
    this._project = el("div");
    this._select = el("select", { id: "model", onchange: () => this._drawModelNote() });
    this._use = el("button", { class: "main", onclick: () => this._useModel() }, t.use);
    this._modelNote = el("p", { "aria-live": "polite", hidden: true });
    this._filter = el("input", { type: "checkbox", onchange: () => this._drawList() });
    this._clear = el("button", { onclick: () => this._dialog.showModal() }, t.clear);
    this._columns = el(
      "div",
      { class: "columns", "aria-hidden": "true" },
      ...["", "", t.confidence, t.length, t.waited, t.cost].map((name) => el("span", {}, name)),
    );
    this._list = el("div");
    this._empty = el("p", { class: "empty soft" });

    const confirm = el("button", { class: "danger" }, t.clear);
    confirm.addEventListener("click", () =>
      this._act(confirm, async () => {
        this._dialog.close();
        await this._call("clear");
      }),
    );
    this._dialog = el(
      "dialog",
      { "aria-labelledby": "clear-title" },
      el("h2", { id: "clear-title" }, t.clearTitle),
      el("p", {}, t.clearText),
      el(
        "div",
        { class: "row" },
        el("button", { autofocus: true, onclick: () => this._dialog.close() }, t.cancel),
        confirm,
      ),
    );

    root.append(
      el("style", {}, STYLE),
      el("header", {}, this._menu, el("h1", {}, "Deepgram"), refresh, this._settingsButton),
      el(
        "main",
        {},
        this._error,
        el("section", { class: "card" }, el("h2", {}, t.month), this._summary, this._project),
        el(
          "section",
          { class: "card" },
          el("h2", {}, el("label", { for: "model" }, t.model)),
          el("div", { class: "row" }, this._select, this._use),
          this._modelNote,
        ),
        el(
          "section",
          { class: "card list" },
          el(
            "div",
            { class: "head" },
            el("h2", {}, t.history),
            el("label", { class: "check" }, this._filter, t.problems),
            this._clear,
          ),
          this._columns,
          this._list,
          this._empty,
        ),
      ),
      this._dialog,
    );
    this._showMenu();
    this._drawSummary();
    this._drawModels();
    this._drawList();
    this._drawAccount();
  }

  _showMenu() {
    if (!this._menu) return;
    this._menu.hidden = !this._narrow && this._hass.dockedSidebar !== "always_hidden";
  }

  _showError(text) {
    this._error.textContent = text;
    this._error.hidden = !text;
  }

  _tile(name, value, note) {
    return el("div", {}, el("dt", {}, name), el("dd", {}, value, note ? el("small", {}, note) : null));
  }

  _drawSummary() {
    if (!this._settings) return;
    const t = this._t;
    // The month of Home Assistant, which can differ from the one of this device
    const zone = this._hass.config?.time_zone;
    const month = new Intl.DateTimeFormat("sv", { year: "numeric", month: "2-digit", timeZone: zone })
      .format(new Date())
      .slice(0, 7);
    const total = this._totals[month] ?? {
      turns: 0, failures: 0, audio_s: 0, estimate: 0, billed: 0, real_turns: 0, real: 0, real_estimate: 0,
    };
    const waits = this._turns
      .filter((turn) => turn.month === month && !turn.error && turn.finish_ms != null)
      .map((turn) => turn.finish_ms)
      .sort((a, b) => a - b);
    const middle = waits.length >> 1;
    const median = waits.length % 2 ? waits[middle] : Math.round((waits[middle - 1] + waits[middle]) / 2);
    const cost = total.real + Math.max(0, total.estimate - total.real_estimate);
    let note = t.estimate;
    if (!total.billed) note = "";
    else if (total.real_turns >= total.billed) note = t.real;
    else if (total.real_turns) note = t.partly(total.real_turns, total.billed);
    const balances = (this._account?.balances ?? []).map(({ amount, units }) =>
      units.toLowerCase() === "usd" ? this._money(amount) : `${this._number(amount, 2, 0)} ${units}`,
    );
    this._summary.replaceChildren(
      this._tile(t.commands, this._number(total.turns)),
      this._tile(t.audio, `${this._number(total.audio_s / 60, 1)} min`),
      this._tile(t.cost, this._money(cost), note),
      this._tile(t.failures, this._number(total.failures)),
      this._tile(t.wait, waits.length ? this._wait(median) : "–"),
      ...(balances.length ? [this._tile(t.balance, balances.join(" + "))] : []),
    );
  }

  _drawAccount() {
    this._drawSummary();
    const t = this._t;
    const account = this._account;
    if (!account) return;
    const tiles = [];
    if (account.usd != null) tiles.push(this._tile(t.spent, this._money(account.usd)));
    if (account.usage) {
      tiles.push(
        this._tile(t.audio, `${this._number(account.usage.hours * 60, 1)} min`),
        this._tile(t.requests, this._number(account.usage.requests)),
        this._tile(t.spoken, this._number(account.usage.tts_characters)),
      );
    }
    const focused = this._project.contains(this.shadowRoot.activeElement);
    this._project.replaceChildren();
    if (tiles.length) {
      this._project.append(
        el(
          "div",
          { class: "project" },
          el("h3", {}, t.project),
          el("div", { class: "soft small" }, t.projectNote),
          el("dl", { class: "tiles" }, ...tiles),
        ),
      );
    }
    if (account.missing.length) {
      this._project.append(
        el("p", { class: "soft" }, t.missing(account.missing.join(", "))),
        el(
          "button",
          { style: "margin-top:12px", "aria-haspopup": "dialog", onclick: () => this._openFlow("config") },
          t.changeKey,
        ),
      );
    }
    if (account.failed) this._project.append(el("p", { class: "soft" }, t.accountFailed));
    if (focused) (this._project.querySelector("button") ?? this._settingsButton).focus();
  }

  // Settings: the flows of Home Assistant, in a dialog of this page

  _closeFlows() {
    for (const close of [...this._flows]) close();
  }

  async _openFlow(kind) {
    if (!this._entryId) return;
    const t = this._t;
    const { path, start } = FLOWS[kind];
    const hass = this._hass;
    let flowId;
    let closed = false;
    let form = {};
    let confirmed = false;

    const title = el("h2", { id: `${kind}-title` }, kind === "options" ? t.settings : t.changeKey);
    const body = el("div", { class: "body" }, el("p", { class: "soft" }, t.loading));
    const warning = el("p", { class: "warning", role: "alert", hidden: true });
    const error = el("p", { class: "error", role: "alert", hidden: true });
    const save = el("button", { class: "main", disabled: true }, t.save);
    const cancel = el("button", { type: "button", onclick: () => dialog.close() }, t.cancel);
    const dialog = el(
      "dialog",
      { class: "flow", "aria-labelledby": `${kind}-title` },
      el(
        "form",
        { onsubmit: (event) => submit(event) },
        title,
        body,
        el("div", { class: "row" }, cancel, save),
      ),
    );

    const stop = () => {
      if (closed) return;
      closed = true;
      this._flows.delete(stop);
      dialog.close(); // gives the focus back
      dialog.remove();
      if (flowId) hass.callApi("DELETE", `${path}/${flowId}`).catch(() => {});
    };
    this._flows.add(stop);
    dialog.addEventListener("close", stop);

    const show = (node, text) => {
      if (text === node.textContent) return;
      node.textContent = text;
      node.hidden = !text;
      if (text) node.scrollIntoView({ block: "nearest" });
    };
    const askAgain = () => {
      confirmed = false;
      show(warning, this._modelWarning(form.model?.value()));
      save.textContent = t.save;
      save.classList.remove("danger");
    };

    let localize;
    const text = (key, values) =>
      localize(`component.${DOMAIN}.${kind}.${key}`, values) || "";

    /** Show a step, or finish. */
    const take = (step) => {
      if (step.type === "form") {
        flowId = step.flow_id;
        form = this._form(step, text);
        title.textContent = text(`step.${step.step_id}.title`) || title.textContent;
        // Without the link to this same page
        const about = text(`step.${step.step_id}.description`, { page: "" })
          .replace(/\s*\[[^\]]*\]\([^)]*\)\.?/g, "");
        body.replaceChildren(
          ...(about ? [el("p", { class: "soft" }, about)] : []),
          ...Object.values(form).map(({ node }) => node),
          warning,
          error,
        );
        if (kind === "options") {
          body.append(
            el(
              "button",
              { type: "button", style: "justify-self:start", onclick: () => this._openFlow("config") },
              t.changeKey,
            ),
          );
        }
        askAgain();
        const errors = step.errors ?? {};
        showErrors(errors, (key) => text(`error.${key}`) || key);
        save.disabled = false;
        const [first] = Object.keys(errors).filter((name) => form[name]);
        (form[first] ?? Object.values(form)[0])?.input.focus();
        return;
      }
      flowId = undefined; // it has ended by itself
      if (step.type === "abort" && !step.reason.endsWith("_successful")) {
        body.replaceChildren(error);
        show(error, text(`abort.${step.reason}`) || step.reason);
        save.disabled = true;
        return;
      }
      stop();
      const message = step.type === "abort" ? text(`abort.${step.reason}`) : t.saved;
      this.dispatchEvent(
        new CustomEvent("hass-notification", { detail: { message }, bubbles: true, composed: true }),
      );
    };

    const showErrors = (errors, name = (message) => message) => {
      const others = [];
      for (const { error: place } of Object.values(form)) show(place, "");
      for (const [field, message] of Object.entries(errors)) {
        if (form[field]) show(form[field].error, name(message));
        else others.push(name(message));
      }
      show(error, others.join(" "));
    };

    const submit = async (event) => {
      event.preventDefault();
      if (save.disabled) return;
      const answers = Object.fromEntries(
        Object.entries(form).map(([name, { value }]) => [name, value()]),
      );
      const lost = this._lost(form, answers);
      if (lost && !confirmed) {
        confirmed = true;
        show(warning, `${this._modelWarning(form.model?.value())} ${lost}`.trim());
        save.textContent = t.saveAndDelete;
        save.classList.add("danger");
        return;
      }
      save.disabled = true;
      const sent = hass.callApi("POST", `${path}/${flowId}`, answers);
      // The key must not stay in the page
      for (const { input } of Object.values(form)) if (input.type === "password") input.value = "";
      try {
        const step = await sent;
        if (!closed) take(step);
      } catch (err) {
        if (closed) return;
        save.disabled = false;
        const errors = err?.body?.errors;
        showErrors(errors && typeof errors === "object" ? errors : { base: t.actionError });
      }
    };
    body.addEventListener("change", askAgain);

    this.shadowRoot.append(dialog);
    dialog.showModal();
    try {
      let step;
      [localize, step] = await Promise.all([
        hass.loadBackendTranslation(kind, DOMAIN),
        hass.callApi("POST", path, start(this._entryId)),
      ]);
      flowId = step.flow_id;
      if (closed) hass.callApi("DELETE", `${path}/${flowId}`).catch(() => {});
      else take(step);
    } catch (err) {
      body.replaceChildren(error);
      show(error, t.actionError);
    }
  }

  /** What is deleted by saving these answers. */
  _lost(form, answers) {
    const goesOff = (name) => form[name]?.before === true && !answers[name];
    if (goesOff("history")) return this._t.historyWarning;
    return goesOff("save_audio") && form.history?.before ? this._t.audioWarning : "";
  }

  /** Make the fields of a step from its schema. */
  _form(step, text) {
    const fields = {};
    for (const { name, required, default: before, selector = {} } of step.data_schema) {
      const id = `field-${step.step_id}-${name}`;
      const base = `step.${step.step_id}`;
      const [[type, config] = ["text"]] = Object.entries(selector);
      const about = text(`${base}.data_description.${name}`);
      const attributes = { id, required, "aria-describedby": `${id}-about ${id}-error` };
      let input;
      let value = () => input.value;
      if (type === "boolean") {
        input = el("input", { ...attributes, required: false, type: "checkbox", role: "switch" });
        input.checked = Boolean(before);
        value = () => input.checked;
      } else if (type === "select") {
        const options = config.options.map((option) =>
          typeof option === "string" ? { value: option, label: option } : option,
        );
        input = el(
          "select",
          attributes,
          ...options.map((option) => el("option", { value: option.value }, option.label)),
        );
        input.value = before;
      } else if (type === "number") {
        const { min, max, step: by } = config;
        input = el("input", { ...attributes, type: "number", inputmode: "decimal", min, max, step: by });
        input.value = before ?? "";
        value = () => input.valueAsNumber;
      } else {
        const secret = config?.type === "password";
        input = el("input", {
          ...attributes,
          type: secret ? "password" : "text",
          autocomplete: secret ? "new-password" : "off",
        });
        input.value = before ?? "";
      }
      const unit = config?.unit_of_measurement;
      const label = text(`${base}.data.${name}`) || name;
      const error = el("div", { id: `${id}-error`, class: "error small", role: "alert", hidden: true });
      const node = el(
        "div",
        { class: type === "boolean" ? "field switch" : "field" },
        el("label", { for: id }, unit ? `${label} (${unit})` : label),
        input,
        about ? el("div", { id: `${id}-about`, class: "soft small" }, about) : null,
        error,
      );
      fields[name] = { node, input, value, before, error };
    }
    return fields;
  }

  _drawModels() {
    const current = this._settings?.model;
    if (!current) return;
    const names = (this._models ?? [{ model: current }]).map(({ model }) => model);
    if (!names.includes(current)) names.push(current);
    this._select.replaceChildren(
      ...names.map((name) =>
        el("option", { value: name }, name.charAt(0).toUpperCase() + name.slice(1)),
      ),
    );
    this._select.value = current;
    this._drawModelNote();
  }

  _modelWarning(name) {
    const lost = this._models?.find(({ model }) => model === name)?.lost ?? [];
    return lost.length ? this._t.modelWarning(lost.join(", ")) : "";
  }

  _drawModelNote(text = "") {
    const { value } = this._select;
    const warning = this._modelWarning(value);
    this._use.disabled = value === this._settings?.model;
    this._modelNote.className = warning ? "warning" : "soft";
    this._modelNote.textContent = warning || text;
    this._modelNote.hidden = !this._modelNote.textContent;
  }

  async _useModel() {
    const model = this._select.value;
    await this._act(this._use, async () => {
      await this._call("set_model", { model });
      this._settings.model = model;
    });
    this._drawModelNote(this._settings.model === model ? this._t.modelSaved : "");
  }

  _drawList() {
    if (!this._settings) return;
    const t = this._t;
    const shown = this._turns.filter((turn) => !this._filter.checked || isProblem(turn)).reverse();
    const rows = new Map();
    for (const turn of shown) {
      // Only what has changed is drawn again: a recording may be playing
      const facts = JSON.stringify(turn);
      let row = this._rows.get(turn.id);
      if (row?.facts !== facts) {
        const open = row?.node.open ?? false;
        row = { facts, node: this._row(turn) };
        row.node.open = open;
      }
      rows.set(turn.id, row);
    }
    this._rows = rows;
    let before = this._list.firstChild;
    for (const { node } of rows.values()) {
      if (node === before) before = before.nextSibling;
      else this._list.insertBefore(node, before);
    }
    while (before) {
      const next = before.nextSibling;
      before.remove();
      before = next;
    }
    this._columns.hidden = !shown.length;
    this._empty.hidden = Boolean(shown.length);
    this._empty.textContent = !this._settings.history
      ? t.off
      : this._turns.length
        ? t.noProblems
        : t.empty;
    this._clear.disabled = !this._turns.length && !Object.keys(this._totals).length;
  }

  _row(turn) {
    const t = this._t;
    const tags = [];
    if (turn.error) tags.push(el("span", { class: "tag bad" }, t.failed));
    else if (turn.path === "fallback") tags.push(el("span", { class: "tag" }, t.resent));
    if (isLow(turn)) tags.push(el("span", { class: "tag" }, t.low));
    const fact = (name, value) =>
      el("div", { class: value === "–" ? "fact none" : "fact" }, el("span", {}, `${name}: `), value);
    const cost = this._money(turn.usd ?? turn.estimate);
    const estimated = turn.usd == null && turn.estimate > 0;
    const row = el(
      "details",
      {},
      el(
        "summary",
        {},
        el("div", { class: "time" }, this._time(turn)),
        el("div", { class: turn.text ? "text" : "text soft" }, turn.text || t.noText, ...tags),
        fact(t.confidence, this._percent(turn.confidence)),
        fact(t.length, this._seconds(turn.audio_s)),
        fact(t.waited, this._wait(turn.finish_ms)),
        fact(t.cost, estimated ? `~${cost}` : cost),
      ),
    );
    // The rest is made when it is looked at
    row.addEventListener("toggle", () => {
      if (row.open && row.childElementCount === 1) row.append(this._more(turn));
    });
    return row;
  }

  _facts(facts) {
    return el(
      "dl",
      {},
      ...facts
        .filter(([, value]) => value != null)
        .flatMap(([name, value]) => [el("dt", {}, name), el("dd", {}, value)]),
    );
  }

  _more(turn) {
    const t = this._t;
    const options = ["smart_format", "punctuate", "numerals"].filter((name) => turn[name]);
    const cost = this._money(turn.usd ?? turn.estimate);
    const remove = el("button", { class: "danger" }, t.remove);
    remove.addEventListener("click", () =>
      this._act(remove, () => this._call("delete", { turn_id: turn.id })),
    );
    return el(
      "div",
      { class: "more" },
      el(
        "section",
        {},
        el("h3", {}, t.sent),
        this._facts([
          [t.language, turn.language],
          [t.model, turn.model],
          [t.options, options.map((name) => t[name]).join(", ") || t.none],
          [t.liveSeconds, this._seconds(turn.live_s)],
          [t.recordedSeconds, turn.recorded_s ? this._seconds(turn.recorded_s) : null],
          [t.cost, turn.usd == null && !turn.estimate ? cost : `${cost} (${turn.usd == null ? t.estimate : t.real})`],
        ]),
      ),
      el(
        "section",
        {},
        el("h3", {}, t.received),
        this._facts([
          [t.pieces, turn.pieces.length ? this._pieces(turn.pieces) : null],
          [t.path, t[turn.path]],
          [t.liveError, turn.live_error],
          [t.error, turn.error],
          [t.connect, turn.connect_ms == null ? null : this._wait(turn.connect_ms)],
          [t.finish, turn.finish_ms == null ? null : this._wait(turn.finish_ms)],
          [t.requestLive, turn.live_request_id],
          [t.requestRecorded, turn.recorded_request_id],
        ]),
      ),
      el("div", { class: "foot" }, turn.audio ? this._player(turn) : null, remove),
    );
  }

  _pieces(pieces) {
    const t = this._t;
    return el(
      "div",
      {},
      ...pieces.map((piece) => {
        const words = piece.words.length
          ? piece.words.flatMap(([word, confidence]) => [
              confidence < LOW_WORD
                ? el("mark", {}, word, el("small", {}, this._percent(confidence)))
                : word,
              " ",
            ])
          : [`${piece.text} `];
        const notes = [
          piece.confidence == null ? "" : this._percent(piece.confidence),
          piece.final ? "" : t.notFinal,
        ].filter(Boolean);
        return el(
          "div",
          { class: "piece" },
          ...words,
          notes.length ? el("span", { class: "soft small" }, `(${notes.join(", ")})`) : null,
        );
      }),
    );
  }

  _player(turn) {
    const place = el("div", { style: "flex:1 1 120px" });
    const button = el("button", {}, this._t.listen);
    button.addEventListener("click", async () => {
      button.disabled = true;
      try {
        const { wav } = await this._call("audio", { turn_id: turn.id });
        const bytes = Uint8Array.from(atob(wav), (char) => char.charCodeAt(0));
        const url = URL.createObjectURL(new Blob([bytes], { type: "audio/wav" }));
        this._urls.push(url);
        const player = el("audio", { controls: true, src: url });
        place.replaceChildren(player);
        player.play().catch(() => {});
      } catch (err) {
        place.replaceChildren(el("span", { class: "soft" }, this._t.noAudio));
      }
    });
    place.append(button);
    return place;
  }
}

if (!customElements.get("deepgram-streaming-tts-panel")) {
  customElements.define("deepgram-streaming-tts-panel", DeepgramStreamingTtsPanel);
}

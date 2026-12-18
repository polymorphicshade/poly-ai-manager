// AI Manager web UI: app status and memory, and an explorer for every app's API.
// Requests to the apps go through the hub, under /apps/<app>/.
"use strict";

const STORAGE_KEY = "ai-manager.v1";
const FILE_MARK = "<image>"; // stands for the chosen file, as base64, in the webui's JSON bodies
const JOB_RUNNING = ["queued", "running"];
const LONG_TEXT = /^(text|prompt|negative_prompt|description|voice_description|performer_description|instruct|ref_text)$/;

const state = {
  apps: [],          // GET /api/apps
  status: null,      // GET /api/status
  auth: false,
  catalogs: {},      // app id -> Promise of {live, groups}
  suggestions: {},   // "app path" -> Promise of the app's answer
  app: null,         // app id shown in the explorer
  op: null,          // operation shown in the explorer
  forms: {},         // "app key" -> {example, values, files, body}
  freeGpu: true,
  pending: 0,
};

// ------------------------------------------------------------------ utilities

const $ = (sel, root = document) => root.querySelector(sel);
const appOf = (id) => state.apps.find((a) => a.id === id);
const statusOf = (id) => state.status?.apps.find((a) => a.id === id);
const opKey = (op) => `${op.method} ${op.path} ${op.title}`;
const gb = (n) => `${n.toFixed(1)} GB`;
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

// Builds an element. Text is always set as text, so nothing an app returns is parsed as HTML.
function el(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(props)) {
    if (value === undefined || value === null || value === false) continue;
    if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else if (key in node && typeof value !== "string") node[key] = value;
    else node.setAttribute(key === "className" ? "class" : key, value);
  }
  node.append(...children.flat().filter((c) => c !== null && c !== undefined && c !== false));
  return node;
}

async function errorText(res) {
  try {
    const { detail } = await res.json();
    if (typeof detail === "string") return detail;
    if (Array.isArray(detail)) return detail.map((d) => `${(d.loc || []).slice(1).join(".")}: ${d.msg}`).join("\n");
    if (detail) return JSON.stringify(detail, null, 2);
  } catch { /* not JSON */ }
  return `${res.status} ${res.statusText}`;
}

async function api(path, options) {
  const res = await fetch(path, options);
  if (!res.ok) throw Object.assign(new Error(await errorText(res)), { status: res.status });
  return res.json();
}

function savePrefs() {
  try { localStorage.setItem(STORAGE_KEY, JSON.stringify({ app: state.app, freeGpu: state.freeGpu })); } catch { /* not remembered */ }
}
function loadPrefs() {
  try { return JSON.parse(localStorage.getItem(STORAGE_KEY)) || {}; } catch { return {}; }
}

// ------------------------------------------------------------------ status

let statusTimer = null;

async function refreshStatus() {
  clearTimeout(statusTimer);
  try {
    if (!document.hidden) {
      state.status = await api("/api/status");
      renderStatus();
    }
  } catch {
    const pill = $("#status");
    pill.textContent = "The hub is not answering";
    pill.className = "status err";
  }
  clearTimeout(statusTimer);
  statusTimer = setTimeout(refreshStatus, state.pending ? 2000 : 5000);
}

function renderStatus() {
  const { gpus, apps } = state.status;
  const pill = $("#status");
  pill.className = "status ok";
  const online = apps.filter((a) => a.state === "online").length;
  pill.textContent = gpus.length
    ? gpus.map((g) => `${gb(g.used_gb)} of ${gb(g.total_gb)} VRAM used`).join(" · ")
    : `${online} of ${apps.length} apps running`;

  $("#gpus").replaceChildren(...gpus.map((g) => {
    const percent = Math.min(100, (100 * g.used_gb) / g.total_gb);
    return el("div", { className: "gpu panel" },
      el("div", { className: "gpu-head" }, el("span", {}, g.name), el("span", {}, `${gb(g.used_gb)} of ${gb(g.total_gb)} used`)),
      el("div", { className: `meter${percent > 90 ? " full" : ""}`, role: "meter", "aria-label": `${g.name} memory`,
                  "aria-valuemin": "0", "aria-valuemax": String(g.total_gb), "aria-valuenow": String(g.used_gb) },
        el("div", { style: `width:${percent}%` })),
      el("p", { className: "help" }, "Every program on the machine counts here. A running app keeps a few hundred MB even after its memory is cleared."));
  }));
  if (!gpus.length) $("#gpus").replaceChildren(el("p", { className: "empty" }, "GPU memory can't be read: the hub has no access to nvidia-smi."));
  apps.forEach(updateCard);
}

// ------------------------------------------------------------------ apps and memory

const cards = {}; // app id -> its elements, kept so a refresh doesn't disturb focus or messages

function appUrl(app) {
  const secure = location.protocol === "https:" && app.https_port;
  return `${secure ? "https" : "http"}://${location.hostname}:${secure ? app.https_port : app.port}/`;
}

function buildCards() {
  $("#apps").replaceChildren(...state.apps.map((app) => {
    const c = (cards[app.id] = {
      pill: el("span", { className: "pill" }, "checking…"),
      memory: el("p", { className: "memory" }),
      message: el("div", { className: "message", role: "status" }),
      clear: el("button", { type: "button", className: "btn", title: `Free ${app.name}'s models and their VRAM. They load again when next used.`,
                            onclick: () => clearMemory(app) }, "Clear memory"),
      others: el("button", { type: "button", className: "btn", title: `Free every other app, to make room for ${app.name}`,
                             onclick: () => clearOthers(app) }, "Clear the others"),
    });
    return el("article", { className: "card panel" },
      el("div", { className: "card-head" }, el("h2", {}, app.name), c.pill),
      el("p", { className: "desc" }, app.description),
      c.memory, c.message,
      el("div", { className: "buttons" }, c.clear, c.others,
        el("a", { className: "btn", href: appUrl(app), target: "_blank", rel: "noopener" }, "Open app"),
        el("a", { className: "btn", href: `#/api/${app.id}` }, "Test API")));
  }));
}

function updateCard(row) {
  const c = cards[row.id];
  if (!c) return;
  c.pill.className = `pill ${row.state}`;
  c.pill.textContent = { online: "Running", offline: "Not running", error: "Problem" }[row.state];
  let memory = row.error || "";
  if (row.state === "online") {
    const vram = row.vram_gb >= 0.1 ? `${gb(row.vram_gb)} of VRAM` : "";
    if (row.loaded?.length) memory = `In memory: ${row.loaded.join(", ")}${vram && ` (${vram})`}`;
    else memory = vram ? `Holding ${vram}` : "Nothing loaded";
    if (row.running) memory += `. Working on ${row.running} request${row.running > 1 ? "s" : ""} from the hub`;
    if (row.waiting) memory += `. ${row.waiting} waiting for the GPU`;
  }
  c.memory.textContent = memory;
  c.clear.disabled = row.state === "offline" || !!c.busy;
}

const freedText = (names) => (names.length ? `Freed: ${names.join(", ")}` : "Nothing was loaded.");
const whenFinished = (app) => el("button", { type: "button", className: "link", onclick: () => clearMemory(app, true) }, "Clear when it finishes");

async function clearMemory(app, wait = false) {
  const c = cards[app.id];
  c.busy = c.clear.disabled = true;
  c.message.replaceChildren(el("span", { className: "spinner" }), wait ? " Waiting for its jobs to finish…" : " Clearing…");
  try {
    const { unloaded } = await api(`/api/apps/${app.id}/unload?wait=${wait}`, { method: "POST" });
    c.message.replaceChildren(freedText(unloaded));
  } catch (e) {
    c.message.replaceChildren(el("span", { className: "error" }, e.message));
    if (e.status === 409) c.message.append(" ", whenFinished(app));
  }
  c.busy = false;
  c.clear.disabled = false;
  refreshStatus();
}

async function clearOthers(app) {
  const url = app ? `/api/unload?keep=${app.id}` : "/api/unload";
  const buttons = [$("#unload-all"), ...Object.values(cards).map((c) => c.others)];
  buttons.forEach((b) => { b.disabled = true; });
  if (!app) location.hash = "#/apps"; // where the outcome shows
  try {
    for (const row of (await api(url, { method: "POST" })).apps) {
      const { message } = cards[row.id];
      if (row.skipped) message.replaceChildren();
      else if (!row.error) message.replaceChildren(freedText(row.unloaded));
      else {
        message.replaceChildren(el("span", { className: "error" }, row.error));
        if (row.busy) message.append(" ", whenFinished(appOf(row.id)));
      }
    }
  } catch (e) {
    $("#status").textContent = e.message;
    $("#status").className = "status err";
  }
  buttons.forEach((b) => { b.disabled = false; });
  refreshStatus();
}

// ------------------------------------------------------------------ explorer: picking an endpoint

function renderPicker() {
  $("#app-picker").replaceChildren(...state.apps.map((app) => el("button", {
    type: "button", className: "mode", role: "radio", "aria-checked": String(app.id === state.app),
    onclick: () => { location.hash = `#/api/${app.id}`; },
  }, app.name)));
}

async function showExplorer(appId, key) {
  const changed = state.app !== appId;
  state.app = appId;
  savePrefs();
  renderPicker();
  // Read again each time an app is picked: one that has started since then has the current document.
  if (changed) delete state.catalogs[appId];
  if (!state.catalogs[appId]) {
    $("#endpoint-list").replaceChildren(el("p", { className: "empty" }, "Loading…"));
    $("#request").replaceChildren();
    state.op = null;
  }
  const catalog = await (state.catalogs[appId] ??= api(`/api/apps/${appId}/catalog`)).catch((e) => {
    delete state.catalogs[appId];
    if (state.app === appId) $("#endpoint-list").replaceChildren(el("p", { className: "error" }, e.message));
  });
  if (!catalog || state.app !== appId) return;
  const app = appOf(appId);
  $("#app-hint").textContent = `${app.description}. ` + (appId === "webui"
    ? "These are examples for the endpoints used most; its own docs list the rest."
    : catalog.live ? "" : "The app isn't running, so this is the list of endpoints shipped with the hub.");
  $("#app-hint").append(" ", el("a", { href: appUrl(app) + app.docs_path.slice(1), target: "_blank", rel: "noopener" }, "App's own API docs"));
  const ops = catalog.groups.flatMap((g) => g.operations);
  state.op = ops.find((op) => opKey(op) === key) || ops[0];
  renderEndpoints(catalog);
  renderRequest();
}

function renderEndpoints(catalog) {
  const words = $("#filter").value.trim().toLowerCase().split(/\s+/);
  const matches = (op) => words.every((w) => `${op.method} ${op.path} ${op.title}`.toLowerCase().includes(w));
  const groups = catalog.groups.map((g) => ({ name: g.name, ops: g.operations.filter(matches) })).filter((g) => g.ops.length);
  $("#endpoint-list").replaceChildren(...groups.flatMap((g) => [
    el("h3", {}, g.name),
    ...g.ops.map((op) => el("button", {
      type: "button", className: "endpoint", title: `${op.method} ${op.path}`, "aria-current": String(op === state.op),
      onclick: () => { location.hash = `#/api/${state.app}/${encodeURIComponent(opKey(op))}`; },
    }, el("span", { className: `verb ${op.method}` }, op.method === "DELETE" ? "DEL" : op.method), el("span", {}, op.title))),
  ]));
  if (!groups.length) $("#endpoint-list").replaceChildren(el("p", { className: "empty" }, "No endpoint matches."));
}

// ------------------------------------------------------------------ explorer: the request form

const isFile = (f) => f.kind === "file" || f.kind === "files";
// With a JSON body, its fields are edited together as text, and only path and query get controls.
const hasControl = (op, f) => f.in !== "body" || op.body !== "json";
const asText = (v) => (v === null || v === undefined ? "" : typeof v === "object" ? JSON.stringify(v) : String(v));
const placeholder = (f) => (f.default !== undefined ? `default: ${asText(f.default)}` : undefined);

function formFor(op) {
  return (state.forms[`${state.app} ${opKey(op)}`] ??= { files: {}, ...fromExample(op, 0) });
}

function fromExample(op, index) {
  const example = op.examples[index];
  if (op.body === "raw") return { example: index, values: {}, body: JSON.stringify(example.body, null, 2) };
  const values = {}, body = {};
  for (const [name, value] of Object.entries(example.values)) {
    const field = op.fields.find((f) => f.name === name);
    // A name the document doesn't list belongs to a free-form JSON body.
    if (!field || !hasControl(op, field)) { if (value !== null) body[name] = value; } else values[name] = asText(value);
  }
  if (op.body === "json" && !Object.keys(body).length) {
    for (const f of op.fields) if (f.in === "body" && f.required) body[f.name] = f.kind === "json" ? {} : f.default ?? "";
  }
  return { example: index, values, body: JSON.stringify(body, null, 2) };
}

function renderRequest() {
  const op = state.op, form = formFor(op);
  const shown = op.examples[form.example].values || {};
  const controls = op.fields.filter((f) => hasControl(op, f));
  const main = controls.filter((f) => f.required || f.name in shown);
  const more = controls.filter((f) => !main.includes(f));
  const hasBody = op.body === "raw" || op.body === "json";
  const named = op.examples.length > 1 || op.examples[0].name !== "Defaults";
  const moreHasValues = more.some((f) => form.values[f.name] || form.files[f.name]?.length);

  $("#request").replaceChildren(...[
    el("h2", {}, op.title),
    el("div", { className: "route" }, el("span", { className: `verb ${op.method}` }, op.method), el("code", {}, op.path)),
    op.description && op.description !== op.title && el("p", { className: "op-desc" }, op.description),
    named && el("div", { className: "chips" },
      el("span", { className: "label" }, op.examples.length > 1 ? "Examples" : "Example"),
      ...op.examples.map((example, i) => el("button", {
        type: "button", className: "chip", "aria-pressed": String(i === form.example),
        onclick: () => { Object.assign(form, fromExample(op, i)); renderRequest(); },
      }, example.name))),
    ...(op.inputs || []).map((input) => bodyInput(form, input)),
    ...main.map((f) => fieldRow(form, f)),
    hasBody && bodyEditor(op, form),
    more.length > 0 && el("details", { open: moreHasValues },
      el("summary", {}, `${main.length ? "More parameters" : "Optional parameters"} (${more.length})`),
      ...more.map((f) => fieldRow(form, f))),
    el("div", { className: "field actions" },
      el("button", { type: "submit", className: "primary" }, "Send"),
      op.gpu && el("label", { className: "checkbox", title: "Waits for the other apps to finish, then unloads their models, so this one has the whole GPU" },
        el("input", { type: "checkbox", checked: state.freeGpu, onchange: (e) => { state.freeGpu = e.target.checked; savePrefs(); updateCurl(); } }),
        "Free the other apps' memory first"),
      el("span", { className: "kbd" }, "Ctrl+Enter")),
    el("div", { id: "request-error", className: "error", role: "alert" }),
    el("details", { id: "curl", ontoggle: updateCurl }, el("summary", {}, "As a curl command"), el("pre", {}),
      el("button", { type: "button", className: "btn small", onclick: copyCurl }, "Copy")),
  ].filter(Boolean));
}

const accepts = (name) => (/audio/.test(name) ? "audio/*,video/*" : /video/.test(name) ? "video/*" : "image/*");

function filePicker(form, key, { multiple = false, accept, id }) {
  const input = el("input", { type: "file", id, multiple, accept, onchange: () => { form.files[key] = [...input.files]; updateCurl(); } });
  if (form.files[key]?.length) { // keep the choice when the form is drawn again
    const chosen = new DataTransfer();
    form.files[key].forEach((f) => chosen.items.add(f));
    input.files = chosen.files;
  }
  return input;
}

function fieldRow(form, f) {
  const id = `f-${f.in}-${f.name}`;
  const value = form.values[f.name] ?? "";
  const set = (v) => { form.values[f.name] = v; updateCurl(); };
  const oninput = (e) => set(e.target.value);
  let control;
  if (isFile(f)) control = filePicker(form, f.name, { id, multiple: f.kind === "files", accept: accepts(f.name) });
  else if (f.kind === "boolean" || f.enum) {
    control = choice(id, value, [["", placeholder(f) || "(not set)"], ...(f.enum || [true, false]).map((c) => [String(c), String(c)])], set);
  } else if (f.kind === "json" || /\bJSON\b/.test(f.description)) {
    control = el("textarea", { id, className: "code", spellcheck: "false", rows: 3, oninput });
    control.value = value;
  } else if (LONG_TEXT.test(f.name)) {
    control = el("textarea", { id, rows: 3, oninput });
    control.value = value;
  } else {
    const number = f.kind === "number" || f.kind === "integer";
    control = el("input", { id, type: number ? "number" : "text", step: number ? (f.kind === "integer" ? "1" : "any") : undefined,
                            value, placeholder: placeholder(f), oninput });
  }
  if (f.suggest) {
    suggest(f.suggest).then((options) => {
      if (!options.length || !control.isConnected) return;
      control.replaceWith(choice(id, form.values[f.name] ?? "", [["", placeholder(f) || "(not set)"], ...options], set));
    });
  }
  return el("div", { className: "field" },
    el("label", { for: id }, f.name, f.required && el("span", { className: "req", title: "Required" }, " *"),
      el("span", { className: "type" }, { files: "one or more files", json: "JSON" }[f.kind] || f.kind)),
    control, f.description && f.description !== f.name && el("div", { className: "help" }, f.description));
}

function choice(id, value, options, set) {
  const known = options.some(([v]) => v === value);
  const select = el("select", { id, onchange: () => set(select.value) },
    ...options.map(([v, label]) => el("option", { value: v }, label)),
    !known && el("option", { value }, `${value} (not found)`));
  select.value = value;
  return select;
}

// The choices a running app offers for a field, as [value, label]; empty when it can't say.
async function suggest({ path, at, value, label }) {
  const key = `${state.app} ${path}`;
  if (!state.suggestions[key]) {
    state.suggestions[key] = api(`/apps/${state.app}${path}`).catch(() => null);
    setTimeout(() => delete state.suggestions[key], 15000); // voices, jobs and models change
  }
  let items = await state.suggestions[key];
  if (at) items = items?.[at];
  if (!items || typeof items !== "object") return [];
  if (!Array.isArray(items)) return Object.entries(items).map(([k, v]) => [k, typeof v === "string" ? `${v} (${k})` : k]);
  return items.map((item) => {
    if (typeof item !== "object") return [String(item), String(item)];
    const v = String(item[value]), name = label && item[label];
    return [v, name && name !== v ? `${name} (${v})` : v];
  });
}

// -- JSON bodies

function bodyEditor(op, form) {
  const area = el("textarea", { id: "body", className: "code body", spellcheck: "false", oninput: () => {
    form.body = area.value;
    area.classList.toggle("bad", parseJson(area.value) === undefined);
    updateCurl();
  } });
  area.value = form.body;
  const fields = op.fields.filter((f) => f.in === "body");
  return el("div", {},
    el("div", { className: "field" }, el("label", { for: "body" }, "Body", el("span", { className: "type" }, "JSON")), area,
      form.body.includes(FILE_MARK) && el("div", { className: "help" }, `${FILE_MARK} is replaced by the file chosen above, as base64.`)),
    fields.length > 0 && el("details", {}, el("summary", {}, `What the body can contain (${fields.length})`), paramTable(fields)));
}

function paramTable(fields) {
  const rows = (list, prefix) => list.flatMap((f) => [
    el("tr", {},
      el("td", {}, el("code", {}, prefix + f.name), f.required && el("span", { className: "error", title: "Required" }, " *")),
      el("td", {}, f.kind === "json" ? "object" : f.kind),
      el("td", {}, [f.description, f.enum && `One of ${f.enum.join(", ")}.`, f.min !== undefined && f.max !== undefined && `${f.min} to ${f.max}.`,
        f.default !== undefined && `Default: ${asText(f.default)}.`].filter(Boolean).join(" "))),
    ...(f.fields ? rows(f.fields, `${prefix}${f.name}.`) : []),
  ]);
  return el("table", { className: "param-table" }, el("tbody", {}, ...rows(fields, "")));
}

function parseJson(text) {
  try { return JSON.parse(text); } catch { return undefined; }
}
const getPath = (obj, path) => path.reduce((o, k) => o?.[k], obj);
function setPath(obj, path, value) {
  path.slice(0, -1).reduce((o, k, i) => (o[k] ??= typeof path[i + 1] === "number" ? [] : {}), obj)[path.at(-1)] = value;
}
function deletePath(obj, path) { // and the objects it leaves empty
  const parent = getPath(obj, path.slice(0, -1));
  if (!parent) return;
  delete parent[path.at(-1)];
  if (path.length > 1 && !Object.keys(parent).length) deletePath(obj, path.slice(0, -1));
}

// A control that edits one value inside the JSON body.
function bodyInput(form, input) {
  const id = `i-${input.path.join("-")}`;
  const help = input.help && el("div", { className: "help" }, input.help);
  const label = el("label", { for: id }, input.label);
  if (input.kind === "image") {
    return el("div", { className: "field" }, label, filePicker(form, input.path.join("."), { id, accept: "image/*" }), help);
  }

  const current = () => getPath(parseJson(form.body), input.path) ?? "";
  const set = (value) => {
    const body = parseJson(form.body);
    if (!body) return;
    if (value === "" && input.optional) deletePath(body, input.path);
    else setPath(body, input.path, value);
    form.body = $("#body").value = JSON.stringify(body, null, 2);
    updateCurl();
  };
  const control = el("input", { id, type: "text", value: current(), onchange: (e) => set(e.target.value) });
  suggest(input.suggest).then((options) => {
    if (!options.length || !control.isConnected) return;
    // Hashes differ between copies of a model: take the installed one with the same name.
    const name = (v) => v.split(" [")[0];
    const value = current();
    const same = options.find(([v]) => v === value) || options.find(([v]) => value && name(v) === name(value));
    if (same && same[0] !== value) set(same[0]);
    control.replaceWith(choice(id, current(), input.optional ? [["", "(the one selected in the webui)"], ...options] : options, set));
  });
  return el("div", { className: "field" }, label, control, help);
}

// ------------------------------------------------------------------ explorer: building the request

class FormError extends Error {}

// The URL and the parts of a form body, for sending (strict) and for the curl command.
function describeRequest(op, form, strict) {
  let path = op.path;
  const query = new URLSearchParams(), parts = [];
  for (const f of op.fields) {
    if (!hasControl(op, f)) continue;
    const value = isFile(f) ? form.files[f.name] || [] : (form.values[f.name] ?? "");
    if (!value.length) {
      if (f.required && strict) throw new FormError(`${isFile(f) ? "Choose a file for" : "Fill in"} ${f.name}.`);
      if (f.required && isFile(f)) parts.push([f.name, null]);
    } else if (f.in === "path") path = path.replace(`{${f.name}}`, () => encodeURIComponent(value));
    else if (f.in === "query") query.append(f.name, value);
    else if (isFile(f)) value.forEach((file) => parts.push([f.name, file]));
    else parts.push([f.name, value]);
  }
  const search = query.toString();
  return { url: `/apps/${state.app}${path}${search ? `?${search}` : ""}`, parts };
}

const readBase64 = (file) => new Promise((resolve, reject) => {
  const reader = new FileReader();
  reader.onload = () => resolve(reader.result.split(",")[1]);
  reader.onerror = () => reject(new FormError(`Could not read ${file.name}.`));
  reader.readAsDataURL(file);
});

async function buildRequest(op, form) {
  const { url, parts } = describeRequest(op, form, true);
  const headers = op.gpu ? { "X-Free-GPU": state.freeGpu ? "1" : "0" } : {};
  const options = { method: op.method, headers };
  if (op.body === "multipart") {
    options.body = new FormData();
    parts.forEach(([name, value]) => options.body.append(name, value));
  } else if (op.body === "form") options.body = new URLSearchParams(parts);
  else if (op.body === "json" || op.body === "raw") {
    let body;
    try { body = JSON.parse(form.body); } catch (e) { throw new FormError(`The body is not valid JSON: ${e.message}`); }
    for (const input of (op.inputs || []).filter((i) => i.kind === "image")) {
      const [file] = form.files[input.path.join(".")] || [];
      if (file) setPath(body, input.path, await readBase64(file));
      else if (getPath(body, input.path) === FILE_MARK) throw new FormError(`Choose a file for ${input.label}.`);
    }
    headers["Content-Type"] = "application/json";
    options.body = JSON.stringify(body);
  }
  return { url, options };
}

const quote = (s) => `'${String(s).replaceAll("'", "'\\''")}'`;

function curlCommand(op, form) {
  const { url, parts } = describeRequest(op, form, false);
  const lines = [`curl ${op.method === "GET" ? "" : `-X ${op.method} `}${quote(location.origin + url)}`];
  if (state.auth) lines.push("-u 'user:password'");
  if (op.gpu && !state.freeGpu) lines.push("-H 'X-Free-GPU: 0'");
  for (const [name, value] of parts) {
    if (value === null || value instanceof File) lines.push(`-F ${quote(`${name}=@${value?.name || "FILE"}`)}`);
    else lines.push(`${op.body === "form" ? "--data-urlencode" : "--form-string"} ${quote(`${name}=${value}`)}`);
  }
  if (op.body === "json" || op.body === "raw") {
    const body = parseJson(form.body);
    lines.push("-H 'Content-Type: application/json'", `-d ${quote(body ? JSON.stringify(body) : form.body)}`);
  }
  const text = lines.join(" \\\n  ");
  return form.body.includes(FILE_MARK) ? `# Replace ${FILE_MARK} with the image file as base64\n${text}` : text;
}

function updateCurl() {
  const box = $("#curl");
  if (box?.open) $("pre", box).textContent = curlCommand(state.op, formFor(state.op));
}

async function copyCurl(e) {
  const button = e.target, pre = $("#curl pre");
  try {
    await navigator.clipboard.writeText(pre.textContent);
    button.textContent = "Copied";
  } catch { // only allowed on HTTPS and localhost
    getSelection().selectAllChildren(pre);
    button.textContent = "Selected: press Ctrl+C";
  }
  setTimeout(() => { button.textContent = "Copy"; }, 2000);
}

// ------------------------------------------------------------------ explorer: sending and showing answers

async function send() {
  const op = state.op, appId = state.app, error = $("#request-error");
  if (!op) return;
  error.textContent = "";
  let request;
  try {
    request = await buildRequest(op, formFor(op));
  } catch (e) {
    error.textContent = e.message;
    if (!(e instanceof FormError)) throw e;
    return;
  }

  const abort = new AbortController(), started = performance.now();
  const meta = el("div", { className: "meta" });
  const cancel = el("button", { type: "button", className: "link", onclick: () => abort.abort() }, "cancel");
  const card = el("div", { className: "result" },
    el("div", { className: "title" }, el("span", {}, `${appOf(appId).name}: ${op.title}`), cancel), meta);
  $("#results .empty")?.remove();
  $("#results").prepend(card);

  const seconds = () => `${((performance.now() - started) / 1000).toFixed(1)} s`;
  const tick = () => {
    const waiting = op.gpu && state.freeGpu && statusOf(appId)?.waiting;
    meta.replaceChildren(el("span", { className: "spinner" }), waiting ? "Waiting for the other apps to finish" : "Working", el("span", {}, seconds()));
  };
  tick();
  const timer = setInterval(tick, 500);
  state.pending += 1;
  refreshStatus();
  try {
    const res = await fetch(request.url, { ...request.options, signal: abort.signal });
    const blob = await res.blob();
    clearInterval(timer);
    meta.replaceChildren(el("span", { className: res.ok ? "" : "code-bad" }, `${res.status} ${res.statusText}`.trim()),
      el("span", {}, seconds()), el("span", {}, size(blob.size)));
    const freed = res.headers.get("x-gpu-freed"), warning = res.headers.get("x-gpu-warning");
    if (freed) meta.append(el("span", {}, `Freed first: ${freed}`));
    if (warning) card.append(el("div", { className: "warn" }, warning));
    cancel.remove();
    await showAnswer(card, appId, op, res, blob);
  } catch (e) {
    const cancelled = e.name === "AbortError";
    meta.replaceChildren(cancelled ? `Cancelled after ${seconds()}` : seconds());
    if (!cancelled) card.append(el("div", { className: "error" }, `No answer: ${e.message}`));
  } finally {
    clearInterval(timer);
    cancel.remove();
    state.pending -= 1;
    refreshStatus();
  }
}

const size = (n) => (n < 1024 ? `${n} B` : n < 1024 ** 2 ? `${(n / 1024).toFixed(1)} KB` : `${(n / 1024 ** 2).toFixed(1)} MB`);

async function showAnswer(card, appId, op, res, blob) {
  const type = (res.headers.get("content-type") || "").split(";")[0];
  const jobs = [];
  if (type === "application/json") {
    const body = parseJson(await blob.text());
    if (!res.ok) card.append(el("div", { className: "error" }, await errorText(new Response(blob, { status: res.status, statusText: res.statusText }))));
    // The webui answers with base64 images; the job-based apps with one job or a list of them.
    else if (op.body === "raw") (body.images || []).forEach((data, i) => card.append(media("image", `data:image/png;base64,${data}`, `${i + 1}.png`)));
    else if (isJob(body)) jobs.push(body);
    else if (Array.isArray(body?.jobs)) jobs.push(...body.jobs.filter(isJob));
    const boxes = jobs.map(() => card.appendChild(el("div", {})));
    card.append(jsonDetails("JSON", body, res.ok && op.body !== "raw" && !jobs.length));
    showHeaders(card, res);
    await Promise.all(jobs.map((job, i) => followJob(boxes[i], appId, job)));
    return;
  }
  if (blob.size) {
    const kind = type.split("/")[0];
    const named = /filename="?([^";]+)/.exec(res.headers.get("content-disposition") || "")?.[1];
    const name = named || `${op.path.split("/").filter((p) => !p.startsWith("{")).at(-1)}.${type.split("/")[1]?.replace("x-", "") || "bin"}`;
    if (kind === "text") card.append(el("pre", {}, (await blob.text()).slice(0, 20000)));
    else card.append(media(kind, URL.createObjectURL(blob), name));
  }
  showHeaders(card, res);
}

function showHeaders(card, res) {
  const extra = {};
  for (const [name, value] of res.headers) if (name.startsWith("x-") && !name.startsWith("x-gpu-") && !name.startsWith("x-content-")) extra[name] = headerValue(value);
  if (Object.keys(extra).length) card.append(jsonDetails("Response headers", extra));
}

// The speech apps put a URL-encoded JSON object in X-TTS-Metadata.
function headerValue(value) {
  if (!value.startsWith("%7B") && !value.startsWith("{")) return value;
  try { return JSON.parse(decodeURIComponent(value)); } catch { return value; }
}

function jsonDetails(title, value, open = false) {
  const short = (_, v) => (typeof v === "string" && v.length > 2000 ? `${v.slice(0, 80)}… (${v.length} characters)` : v);
  return el("details", { open }, el("summary", {}, title), el("pre", {}, JSON.stringify(value, short, 2)));
}

function media(kind, url, name) {
  const view = kind === "image" ? el("img", { src: url, alt: name })
    : kind === "audio" ? el("audio", { src: url, controls: true })
    : kind === "video" ? el("video", { src: url, controls: true, loop: true }) : null;
  return el("div", { className: "media" }, view, el("a", { href: url, download: name }, `Download ${name}`));
}

const isJob = (body) => !!body && typeof body === "object" && typeof body.id === "string" && "status" in body && "progress" in body;

async function followJob(box, appId, job) {
  const base = `/apps/${appId}`, url = `${base}/api/jobs/${encodeURIComponent(job.id)}`;
  const line = el("div", { className: "meta" }), view = el("div", { className: "media" });
  box.append(line, view);
  let cancelling = false, misses = 0;
  const cancel = el("button", { type: "button", className: "link", onclick: async () => {
    cancelling = true;
    try { await api(url, { method: "DELETE" }); } catch { cancelling = false; }
  } }, "cancel job");

  while (JOB_RUNNING.includes(job.status)) {
    const { step, total } = job.progress || {};
    const text = [job.status === "queued" ? "Queued" : "Running", total ? `step ${step} of ${total}` : "", job.message || ""];
    line.replaceChildren(el("span", { className: "spinner" }), el("span", {}, text.filter(Boolean).join(", ")), cancelling ? "cancelling…" : cancel);
    if (job.preview) view.replaceChildren(el("img", { src: `${base}${job.preview}?t=${Date.now()}`, alt: "Live preview" }));
    await sleep(1000);
    if (!box.isConnected) return; // cleared from the page; the job itself goes on
    try {
      job = await api(url);
      misses = 0;
    } catch (e) {
      if (++misses < 5) continue;
      line.replaceChildren(el("span", { className: "error" }, `Lost track of job ${job.id}: ${e.message}`));
      return;
    }
  }
  line.replaceChildren(`Job ${job.id}: ${job.status}`);
  view.replaceChildren();
  if (job.error) view.append(el("div", { className: "error" }, job.error));
  (job.images || []).forEach((u, i) => view.append(media("image", base + u, `${job.kind}-${job.id}-${i}.png`)));
  (job.videos || []).forEach((v, i) => view.append(media(v.format === "gif" ? "image" : "video", base + v.url, `${job.kind}-${job.id}-${i}.${v.format || "mp4"}`)));
  Object.entries(job.extras || {}).forEach(([name, u]) => view.append(media("image", base + u, `${name}.png`)));
}

// ------------------------------------------------------------------ pages

function route() {
  const [, page, appId, key] = location.hash.split("/");
  const explorer = page === "api";
  $("#page-apps").hidden = explorer;
  $("#page-api").hidden = !explorer;
  document.querySelectorAll(".tab").forEach((t) => t.setAttribute("aria-selected", String((t.dataset.page === "api") === explorer)));
  if (explorer) showExplorer(appOf(appId)?.id || state.app || state.apps[0].id, key && decodeURIComponent(key));
}

async function start() {
  const prefs = loadPrefs();
  const info = await api("/api/apps");
  Object.assign(state, { apps: info.apps, auth: info.auth, freeGpu: prefs.freeGpu ?? info.free_gpu });
  if (appOf(prefs.app)) state.app = prefs.app;
  buildCards();
  $("#unload-all").addEventListener("click", () => clearOthers(null));
  $("#filter").addEventListener("input", async () => {
    const catalog = await state.catalogs[state.app];
    if (catalog) renderEndpoints(catalog);
  });
  $("#clear-results").addEventListener("click", () => $("#results").replaceChildren(el("p", { className: "empty" }, "Responses appear here.")));
  $("#request").addEventListener("submit", (e) => { e.preventDefault(); send(); });
  $("#request").addEventListener("keydown", (e) => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) { e.preventDefault(); send(); } });
  window.addEventListener("hashchange", route);
  document.addEventListener("visibilitychange", () => { if (!document.hidden) refreshStatus(); });
  route();
  refreshStatus();
}

start().catch((e) => {
  $("#status").textContent = e.message;
  $("#status").className = "status err";
});

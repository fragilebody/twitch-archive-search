"use strict";
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
let state = null;
let channel = localStorage.getItem("channel") || "";
let chatOffset = 0, chatPoll = null, chatQuery = null, clipOffset = 0, clipQuery = null;

function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}
function highlight(text, words) {
  let html = esc(text);
  if (!words) return html;
  const needle = esc(words).replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  try { return html.replace(new RegExp(needle, "gi"), m => `<mark>${m}</mark>`); } catch { return html; }
}
function fmtBytes(n) {
  if (!n) return "0 MB";
  const u = ["B", "KB", "MB", "GB", "TB"]; let i = 0;
  while (n >= 1024 && i < u.length - 1) { n /= 1024; i++; }
  return `${n.toFixed(i >= 3 ? 2 : 0)} ${u[i]}`;
}
function fmtDuration(sec) {
  if (sec == null) return "";
  sec = Math.round(sec);
  const h = Math.floor(sec / 3600), m = Math.floor((sec % 3600) / 60);
  if (h > 48) return `about ${Math.round(h / 24)} days`;
  if (h) return `about ${h} h ${m} min`;
  if (m) return `about ${m} min`;
  return "under a minute";
}
function fmtNum(n) { return Number(n || 0).toLocaleString(); }
function fmtDate(iso) { return iso ? new Date(iso).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" }) : ""; }
function safeUrl(u) { return /^https:\/\/[^\s"'<>]+$/.test(u || "") ? u : ""; }

function toast(msg, isError = false) {
  const t = $("#toast");
  t.textContent = msg; t.className = isError ? "error" : ""; t.hidden = false;
  clearTimeout(toast._t); toast._t = setTimeout(() => (t.hidden = true), isError ? 9000 : 3500);
}

async function api(path, body) {
  const opts = body === undefined ? {} : {
    method: "POST", headers: { "Content-Type": "application/json", "X-TAS": "1" }, body: JSON.stringify(body),
  };
  let res;
  try { res = await fetch(path, opts); }
  catch { throw new Error("The app isn't running anymore. Start Twitch Archive Search again, then reload this page."); }
  const j = await res.json().catch(() => ({ ok: false, error: "Unexpected answer from the app." }));
  if (!j.ok) throw new Error(j.error || "Something went wrong.");
  return j.data;
}
const qs = o => new URLSearchParams(Object.entries(o).filter(([, v]) => v !== "" && v != null && v !== false)).toString();

// ---------- tabs and channel
$$("nav button").forEach(b => b.addEventListener("click", () => showTab(b.dataset.tab)));
function showTab(name) {
  $$("nav button").forEach(b => b.classList.toggle("active", b.dataset.tab === name));
  $$(".tab").forEach(s => (s.hidden = s.id !== `tab-${name}`));
  location.hash = name;
}
$("#channel").addEventListener("change", e => {
  channel = e.target.value; localStorage.setItem("channel", channel);
  $("#chat-results").innerHTML = ""; $("#chat-status").textContent = ""; $("#chat-more").hidden = true;
  $("#clips-results").innerHTML = ""; $("#clips-status").textContent = ""; $("#clips-more").hidden = true;
  render();
});

async function refresh() {
  try { state = await api("/api/state"); render(); }
  catch (e) { toast(e.message, true); }
}
function cur() { return state?.channels.find(c => c.name === channel); }

function render() {
  if (!state) return;
  const names = state.settings.channels;
  if (!names.includes(channel)) channel = names[0];
  const sel = $("#channel");
  sel.innerHTML = names.map(n => `<option ${n === channel ? "selected" : ""}>${esc(n)}</option>`).join("");
  const c = cur();
  if (!c) return;
  // coverage notes
  $("#chat-coverage").textContent = c.chat.days
    ? `${fmtNum(c.chat.days)} days of ${c.name}'s chat downloaded (${c.chat.first} to ${c.chat.last}). Searches only look at downloaded days.`
    : `No chat downloaded for ${c.name} yet. Start it on the Download tab, or search one user on logs.ivr.fi below.`;
  $("#clips-coverage").textContent = c.clips.clips
    ? `${fmtNum(c.clips.clips)} clips of ${c.name} saved.`
    : `No clips saved for ${c.name} yet. Start it on the Download tab.`;
  renderCard("#card-chat", "chat-sync", c.chat.days ? [
    ["Days saved", fmtNum(c.chat.days)], ["From", c.chat.first], ["To", c.chat.last], ["Size on disk", fmtBytes(c.chat.bytes)],
  ] : [["Days saved", "none yet"]], c.jobs["chat-sync"], "/api/chat/sync");
  renderCard("#card-clips", "clip-sync", [
    ["Clips saved", fmtNum(c.clips.clips)], ["VODs listed", fmtNum(c.clips.videos)],
    ...(c.clips.first ? [["Oldest clip", fmtDate(c.clips.first)]] : []),
  ], c.jobs["clip-sync"], "/api/clips/sync", !(state.settings.twitch_client_id && state.settings.has_secret));
  renderSettings();
  const active = Object.values(c.jobs).some(j => j && (j.state === "running" || j.state === "paused"));
  clearTimeout(refresh._t);
  refresh._t = setTimeout(refresh, active ? 1500 : 8000);
}

function renderCard(sel, kind, facts, job, path, needsKeys = false) {
  const card = $(sel);
  $(".facts", card).innerHTML = facts.map(([k, v]) => `<dt>${esc(k)}</dt><dd>${esc(v)}</dd>`).join("");
  const pct = job && job.total ? Math.min(100, (job.done / job.total) * 100) : (job?.state === "done" ? 100 : 0);
  $(".bar", card).style.width = `${pct}%`;
  let msg = job ? job.message : (needsKeys ? "Add your Twitch app keys in Settings to download clips." : "Not started.");
  if (job?.state === "running" && job.eta_seconds) msg += ` · ${fmtDuration(job.eta_seconds)} left`;
  if (job?.state === "running" && kind === "chat-sync" && job.total) msg += ` · ${fmtNum(job.done)} of ${fmtNum(job.total)} days`;
  $(".job-msg", card).textContent = msg;
  $(".errors", card).innerHTML = (job?.errors || []).slice(-5).map(e => `<li>${esc(e)}</li>`).join("");
  const btns = [];
  const st = job?.state;
  if (st === "running") btns.push(["Pause", "pause"], ["Stop", "stop"]);
  else if (st === "paused") btns.push(["Resume", "resume"], ["Stop", "stop"]);
  else btns.push([job ? "Download again / update" : "Start download", "start", true]);
  $(".buttons", card).innerHTML = btns.map(([label, act, primary]) =>
    `<button data-act="${act}" class="${primary ? "primary" : ""}" ${needsKeys && act === "start" ? "disabled" : ""}>${label}</button>`).join("");
  $$(".buttons button", card).forEach(b => b.addEventListener("click", async () => {
    b.disabled = true;
    try { await api(path, { channel, action: b.dataset.act }); await refresh(); }
    catch (e) { toast(e.message, true); b.disabled = false; }
  }));
}

// ---------- chat search
function chatRow(h, words, withActs = true) {
  const vod = h.vod ? `<a href="${esc(safeUrl(h.vod.url))}" target="_blank" rel="noopener" title="${esc(h.vod.title)}">VOD</a>` : "";
  const acts = withActs ? `<div class="acts">${h.line != null ? `<button data-day="${esc(h.day)}" data-line="${h.line}">Chat around this</button>` : ""}${vod}</div>` : "";
  return `<li class="${h.match ? "match" : ""}"><span class="when">${esc(withActs ? h.time : h.time.slice(11))} UTC</span>` +
    `<span class="who">${esc(h.user)}</span><span class="msg">${highlight(h.message, words)}</span>${acts}</li>`;
}

$("#chat-form").addEventListener("submit", async e => {
  e.preventDefault();
  const f = e.target;
  chatQuery = {
    channel, text: f.elements.text.value.trim(), user: f.elements.user.value.trim(), date_from: f.elements.date_from.value, date_to: f.elements.date_to.value,
    order: f.elements.order.value, whole_word: f.elements.whole_word.checked, regex: f.elements.regex.checked,
  };
  chatOffset = 0;
  $("#chat-results").innerHTML = ""; $("#chat-more").hidden = true;
  setChatStatus("Starting search…");
  try { await api("/api/chat/search", chatQuery); pollChat(); }
  catch (err) { setChatStatus(err.message, true); }
});

function setChatStatus(text, isError = false) {
  const s = $("#chat-status"); s.textContent = text; s.className = "status" + (isError ? " error" : "");
}

async function pollChat() {
  clearTimeout(chatPoll);
  try {
    const r = await api("/api/chat/search?" + qs({ channel, offset: 0, limit: 200 }));
    if (!r) return;
    const running = r.state === "running" || r.state === "paused";
    $("#chat-stop").hidden = !running;
    if (r.state === "failed") setChatStatus(r.message, true); else setChatStatus(r.message);
    if (chatOffset <= 200) {
      $("#chat-results").innerHTML = r.hits.map(h => chatRow(h, chatQuery?.regex ? "" : chatQuery?.text)).join("");
      chatOffset = r.hits.length;
    }
    $("#chat-more").hidden = running || r.total_hits <= chatOffset;
    if (running) chatPoll = setTimeout(pollChat, 700);
  } catch (e) { setChatStatus(e.message, true); }
}
$("#chat-stop").addEventListener("click", () => api("/api/chat/search/stop", { channel }).catch(e => toast(e.message, true)));
$("#chat-more").addEventListener("click", async () => {
  try {
    const r = await api("/api/chat/search?" + qs({ channel, offset: chatOffset, limit: 500 }));
    $("#chat-results").insertAdjacentHTML("beforeend", r.hits.map(h => chatRow(h, chatQuery?.regex ? "" : chatQuery?.text)).join(""));
    chatOffset += r.hits.length;
    $("#chat-more").hidden = r.total_hits <= chatOffset;
  } catch (e) { toast(e.message, true); }
});
$("#chat-online").addEventListener("click", async () => {
  const f = $("#chat-form");
  const user = f.elements.user.value.trim(), text = f.elements.text.value.trim();
  if (!user || !text) { setChatStatus("Type a username and some words first. logs.ivr.fi can only search one user at a time.", true); return; }
  $("#chat-results").innerHTML = ""; $("#chat-more").hidden = true;
  setChatStatus(`Searching all of ${user}'s messages on logs.ivr.fi. This can take up to a minute…`);
  try {
    const r = await api("/api/chat/usersearch?" + qs({ channel, user, text }));
    setChatStatus(r.total_hits ? `logs.ivr.fi found ${fmtNum(r.total_hits)} message${r.total_hits === 1 ? "" : "s"} from ${user}.` : `logs.ivr.fi found no messages from ${user} with those words.`);
    $("#chat-results").innerHTML = r.hits.map(h => chatRow(h, text)).join("");
  } catch (e) { setChatStatus(e.message, true); }
});
$("#chat-results").addEventListener("click", async e => {
  const b = e.target.closest("button[data-line]");
  if (!b) return;
  try {
    const lines = await api("/api/chat/context?" + qs({ channel, day: b.dataset.day, line: b.dataset.line }));
    $("#context-title").textContent = `${channel} chat on ${b.dataset.day}`;
    $("#context-lines").innerHTML = lines.map(h => chatRow(h, "", false)).join("");
    $("#context").showModal();
    $("#context-lines li.match")?.scrollIntoView({ block: "center" });
  } catch (err) { toast(err.message, true); }
});
$("#context-close").addEventListener("click", () => $("#context").close());

// ---------- clips search
$("#clips-form").addEventListener("submit", async e => {
  e.preventDefault();
  const f = e.target;
  clipQuery = { channel, text: f.elements.text.value.trim(), creator: f.elements.creator.value.trim(), date_from: f.elements.date_from.value, date_to: f.elements.date_to.value, sort: f.elements.sort.value };
  clipOffset = 0; $("#clips-results").innerHTML = "";
  await loadClips();
});
async function loadClips() {
  const s = $("#clips-status");
  try {
    const r = await api("/api/clips/search?" + qs({ ...clipQuery, offset: clipOffset }));
    s.className = "status";
    s.textContent = r.total ? `${fmtNum(r.total)} clip${r.total === 1 ? "" : "s"} found.` : "No clips match. Try fewer words.";
    $("#clips-results").insertAdjacentHTML("beforeend", r.clips.map(clipCard).join(""));
    clipOffset += r.clips.length;
    $("#clips-more").hidden = clipOffset >= r.total;
  } catch (e) { s.className = "status error"; s.textContent = e.message; }
}
$("#clips-more").addEventListener("click", loadClips);
function clipCard(c) {
  const vodLink = c.video_id ? `<a href="https://www.twitch.tv/videos/${encodeURIComponent(c.video_id)}${c.vod_offset != null ? `?t=${Math.max(0, c.vod_offset)}s` : ""}" target="_blank" rel="noopener">VOD</a>` : "";
  const thumb = safeUrl(c.thumbnail_url);
  return `<div class="clip">${thumb ? `<img loading="lazy" src="${esc(thumb)}" alt="">` : ""}
    <div class="body"><div class="title">${highlight(c.title, clipQuery?.text?.replace(/"/g, ""))}</div>
    <div class="meta">${esc(fmtDate(c.created_at))} · ${fmtNum(c.view_count)} views · ${Math.round(c.duration || 0)}s</div>
    <div class="meta">Clipped by ${esc(c.creator_name)}${c.game ? ` · ${esc(c.game)}` : ""}</div>
    <div class="links">${safeUrl(c.url) ? `<a href="${esc(c.url)}" target="_blank" rel="noopener">Watch clip</a>` : ""}${vodLink}
    <a href="#" data-copy="${esc(c.url)}">Copy link</a></div></div></div>`;
}
$("#clips-results").addEventListener("click", e => {
  const a = e.target.closest("[data-copy]");
  if (!a) return;
  e.preventDefault();
  navigator.clipboard.writeText(a.dataset.copy).then(() => toast("Link copied"), () => toast("Couldn't copy the link", true));
});

// ---------- settings
let editChannels = [];
function renderSettings() {
  const f = $("#settings-form");
  if (document.activeElement && f.contains(document.activeElement)) return; // don't overwrite while typing
  if (!renderSettings.loaded) {
    editChannels = [...state.settings.channels];
    f.elements.twitch_client_id.value = state.settings.twitch_client_id;
    f.elements.chat_start_date.value = state.settings.chat_start_date;
    f.elements.download_workers.value = String(state.settings.download_workers);
    renderSettings.loaded = true;
  }
  $("#secret-note").textContent = state.settings.has_secret ? "A secret is saved. Leave the box empty to keep it." : "";
  $("#channel-list").innerHTML = editChannels.map(c => `<li>${esc(c)}<button type="button" data-remove="${esc(c)}" aria-label="Remove ${esc(c)}">×</button></li>`).join("");
  $("#data-dir").textContent = state.data_dir;
  $(".version").textContent = `${state.app} ${state.version}`;
}
$("#channel-list").addEventListener("click", e => {
  const b = e.target.closest("[data-remove]");
  if (!b) return;
  editChannels = editChannels.filter(c => c !== b.dataset.remove);
  renderSettings();
});
function addChannel() {
  const inp = $("#new-channel");
  let v = inp.value.trim().toLowerCase();
  const m = v.match(/twitch\.tv\/([a-z0-9_]+)/); if (m) v = m[1];
  v = v.replace(/^[#@]/, "");
  if (!/^[a-z0-9_]{1,25}$/.test(v)) { toast("That doesn't look like a Twitch channel name.", true); return; }
  if (!editChannels.includes(v)) editChannels.push(v);
  inp.value = ""; renderSettings();
  toast(`Added ${v}. Press Save settings to keep it.`);
}
$("#add-channel").addEventListener("click", addChannel);
$("#new-channel").addEventListener("keydown", e => { if (e.key === "Enter") { e.preventDefault(); addChannel(); } });
$("#settings-form").addEventListener("submit", async e => {
  e.preventDefault();
  const f = e.target;
  try {
    state = await api("/api/settings", {
      channels: editChannels, twitch_client_id: f.elements.twitch_client_id.value.trim(),
      twitch_client_secret: f.elements.twitch_client_secret.value.trim(), chat_start_date: f.elements.chat_start_date.value,
      download_workers: Number(f.elements.download_workers.value),
    });
    f.elements.twitch_client_secret.value = "";
    document.activeElement?.blur();
    render(); toast("Settings saved");
  } catch (err) { toast(err.message, true); }
});
$("#open-folder").addEventListener("click", () => api("/api/open-folder", {}).catch(e => toast(e.message, true)));
$("#quit").addEventListener("click", async () => {
  if (!confirm("Quit Twitch Archive Search? Downloads stop and carry on next time you press Start.")) return;
  await api("/api/quit", {}).catch(() => {});
  document.body.innerHTML = "<main><h2>Twitch Archive Search has closed.</h2><p class='hint'>Open the app again to keep searching. You can close this tab.</p></main>";
});

// ---------- start
showTab(["chat", "clips", "download", "settings"].includes(location.hash.slice(1)) ? location.hash.slice(1) : "chat");
refresh();

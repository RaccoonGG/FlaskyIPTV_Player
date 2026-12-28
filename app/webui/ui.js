/* Window UI: Home, Live, History, Settings (tabs drawn from schema.js), About. Plain JavaScript, no libraries, no network.
   Everything that touches the program goes through `bridge` (bridge.js). Texts: the page's own (i18n.js) first, then
   the program's (classic.js, generated from app/i18n.py). */
(function (root) {
  "use strict";
  const SCHEMA = root.SCHEMA || { tabs: ["general"], layout: [], settings: [], languages: [], voiceLanguages: [] };
  const PAGES = ["home", "live", "history", "settings", "about"];
  const TABS = SCHEMA.tabs;
  const SPEC = {}; SCHEMA.settings.forEach((s) => { SPEC[s.key] = s; });
  const ICONS = {
    home: '<path d="M4 11l8-6 8 6v8h-5v-5H9v5H4z"/>',
    live: '<path d="M4 5h16v10H10l-5 4v-4H4z"/>',
    history: '<circle cx="12" cy="12" r="8"/><path d="M12 8v4l3 2"/>',
    settings: '<path d="M4 7h10M18 7h2M4 17h2M10 17h10"/><circle cx="16" cy="7" r="2"/><circle cx="8" cy="17" r="2"/>',
    about: '<circle cx="12" cy="12" r="8"/><path d="M12 11v5M12 8h.01"/>',
  };
  const ACCENTS = [["dota", "#c31b39"], ["ti2", "#f4794a"], ["ti3", "#d3dcda"], ["ti4", "#c9ccf7"], ["ti5", "#fdf6e6"], ["ti8", "#c2f55c"], ["ti9", "#e8985f"], ["ti10", "#f4ba38"], ["ti11", "#ffb22c"], ["ti12", "#83ecf5"], ["ti13", "#d9a05a"], ["ti14", "#ff85d6"], ["ti15", "#efd139"]];   // two-coloured in the CSS; ti*: The International of that year
  const themeName = (n) => t(`theme_${ACCENTS.some(([id]) => id === n) ? n : "dota"}`);
  const DENSITIES = ["compact", "comfortable"];
  const PENDING_FEED = 200;
  const HISTORY_LIMIT = 2000, HISTORY_CAP = 3000;   // loaded at once / kept while new lines arrive (the 1.x window's numbers)
  const LONG_LIST = 100;   // above this the list is drawn the cheap way (style .feed.long)
  const KEY_MASK = "\u2022".repeat(8);              // what stands for a saved key (uischema.MASK)

  const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  function parseHash(hash) {
    const [page, tab] = String(hash || "").replace(/^#/, "").split("/");
    return { page: PAGES.includes(page) ? page : "home", tab: TABS.includes(tab) ? tab : TABS[0] };
  }
  const fillPercent = (value, min, max) => (max > min ? Math.max(0, Math.min(100, ((value - min) * 100) / (max - min))) : 0);
  const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));
  const langName = (code) => root.I18N.NAMES[code] || code.toUpperCase();

  const S = { cfg: {}, status: { art: {}, voice: {}, ai: {}, conn: {}, ld: {}, hotkeys: {}, stats: {} }, meta: { engines: [], ai: {} }, page: "home", tab: TABS[0],
    feed: [], reveal: false, shown: null, keySaving: null, history: [], historyLoaded: false, search: "", match: null, sessions: [], sel: -1, quitArmed: false,
    hk: {}, debug: false, aiMsg: null, compose: { busy: false, text: "", tone: "muted" }, update: null, draft: "", hkMsg: "", hkBad: false };
  const t = root.I18N.make(() => S.cfg.ui_lang || "en");
  const engineId = () => S.cfg.translator_engine || "google";
  // what the key box holds: the mask, or (after "Show") the saved key of the service in use
  function keyValue() {
    const saved = S.cfg.api_key || "";
    return S.reveal && saved === KEY_MASK && S.shown && S.shown.provider === engineId() ? S.shown.key : saved;
  }
  function hideKey() { S.reveal = false; S.shown = null; }   // on Hide, on leaving the page, on another service
  function paintKey() {   // the box and its button in place: a redraw is skipped while the box has the focus
    if (!view || !view.querySelector) return;
    const box = view.querySelector('[data-input="api_key"]'), button = view.querySelector('[data-act="reveal"]');
    if (box) { box.type = S.reveal ? "text" : "password"; if (!box.dataset.dirty) box.value = keyValue(); }
    if (button) button.textContent = S.reveal ? t("hide") : t("show");
  }
  const label = (k) => (root.I18N.has(k) ? t(k) : String(k));
  let $, view, toastTimer;

  function toast(text) {
    const el = $ && $("#toast"); if (!el) return; el.textContent = text; el.classList.add("show");
    clearTimeout(toastTimer); toastTimer = setTimeout(() => el.classList.remove("show"), 2200);
  }
  function showDialog(body, buttons) {
    return new Promise((resolve) => {
      const d = $ && $("#dlg"); if (!d || !d.showModal) return resolve("");
      $("#dlgBody").innerHTML = body;
      $("#dlgFoot").innerHTML = buttons.map((b) => `<button class="btn${b.primary ? " primary" : ""}" type="button" data-dlg="${esc(b.value)}"${b.focus ? " data-focus" : ""}>${esc(b.label)}</button>`).join("");
      d.returnValue = "";
      const done = () => { d.removeEventListener("close", done); resolve(d.returnValue); };
      d.addEventListener("close", done); d.showModal();
      const first = d.querySelector && d.querySelector("[data-focus]"); if (first) first.focus();
    });
  }
  let dialogs = Promise.resolve();
  function openDialog(body, buttons) {   // a modal question; resolves with the value of the button that was pressed ("" for Esc). A second one waits: one click never answers two
    const answer = dialogs.then(() => showDialog(body, buttons));
    dialogs = answer.catch(() => {});
    return answer;
  }
  // Enter presses the focused button: "No" for a question (it may delete or download something)
  const confirmBox = async (text, yes) => (await openDialog(`<p class="pl">${esc(text)}</p>`, [{ label: t("no"), value: "no", focus: true }, { label: yes || t("yes"), value: "yes", primary: true }])) === "yes";
  const notify = (text) => openDialog(`<p class="pl">${esc(text)}</p>`, [{ label: t("close"), value: "ok", primary: true, focus: true }]);   // a message that must be read

  // ----- small builders (every dynamic text is escaped)
  const row = (title, desc, ctl, cls) => `<div class="row ${cls || ""}"><div class="row-text"><div class="row-title">${title}</div>${desc ? `<div class="row-desc pl">${desc}</div>` : ""}</div><div class="row-ctl">${ctl || ""}</div></div>`;
  const group = (title, rows) => `<section class="group">${title ? `<div class="group-title">${esc(title)}</div>` : ""}${rows.join("")}</section>`;
  const tone = (c) => ({ green: "t-green", yellow: "t-yellow", red: "t-red" }[c] || "");
  const dis = (off) => (off ? " disabled" : "");
  const densitySeg = () => `<div class="seg" role="group">${DENSITIES.map((d) => `<button data-seg="density" data-v="${d}" aria-pressed="${S.cfg.density === d}">${esc(t("density_" + d))}</button>`).join("")}</div>`;
  const badge = () => `<span class="badge">${esc(t("experimental"))}</span>`;

  // ----- settings drawn from the schema
  function isOff(spec) {   // greyed out like the 1.x window: a switch it depends on is off (or itself greyed), or a switch that replaces it is on
    if (!spec) return false;
    if (spec.needs && (!S.cfg[spec.needs] || isOff(SPEC[spec.needs]))) return true;
    if (spec.off_when && S.cfg[spec.off_when]) return true;
    if (spec.key === "read_speaker_names") return !(S.meta.ocr || S.cfg.read_speaker_names);
    return false;
  }
  function selectOptions(spec) {
    const o = spec.options;
    if (o === "languages") return SCHEMA.languages;
    if (o === "languages_auto") return [["auto", t("auto_team")]].concat(SCHEMA.languages);
    return o.map(([v, n]) => [v, label(n)]);
  }
  function selectHtml(spec, off) {
    const opts = selectOptions(spec).slice(); const cur = S.cfg[spec.key];
    if (cur != null && !opts.some(([v]) => String(v) === String(cur))) opts.unshift([cur, String(cur)]);   // a hand-edited value never disappears
    return `<select data-select="${spec.key}"${dis(off)}>${opts.map(([v, n]) => `<option value="${esc(v)}"${String(cur) === String(v) ? " selected" : ""}>${esc(n)}</option>`).join("")}</select>`;
  }
  function noteFor(spec) {
    if (spec.key === "read_speaker_names") return t(S.meta.ocr ? "names_note" : "names_unavailable");
    if (spec.key === "local_detector") return t("ld_help_" + (S.cfg.local_detector === "cld3" ? "cld3" : "fasttext"));
    return spec.note ? t(spec.note) : "";
  }
  function settingRow(spec) {
    const off = isOff(spec), k = spec.key, v = S.cfg[k], title = esc(label(spec.label)), note = noteFor(spec);
    const dim = off ? " dim" : "";
    switch (spec.kind) {
      case "switch": return row(title, esc(note), `<button class="switch" role="switch" aria-checked="${!!v}" data-switch="${k}" aria-label="${esc(label(spec.label))}"${dis(off)}><span></span></button>`, dim);
      case "select": return row(title, esc(note), selectHtml(spec, off), dim);
      case "range": { const val = v == null ? spec.lo : v; return row(title, esc(note), `<div class="range"><input type="range" data-range="${k}" data-unit="${esc(spec.unit || "")}" min="${spec.lo}" max="${spec.hi}" value="${val}" data-fill="${fillPercent(val, spec.lo, spec.hi)}"${dis(off)}><output data-out="${k}">${val}${esc(spec.unit || "")}</output></div>`, dim); }
      case "hotkey": return row(title, "", `<input type="text" data-hk="${k}" value="${esc(S.hk[k] != null ? S.hk[k] : v || "")}" spellcheck="false" autocomplete="off"${dis(off)}>`, dim);
      case "list": return row(title, "", `<input type="text" data-input="${k}" value="${esc(v || "")}" spellcheck="false" autocomplete="off">`, "stack");
      case "port": return row(title, esc(note), `<input type="number" data-port="${k}" value="${esc(v == null ? "" : v)}" min="1024" max="65535">`);
      case "seg": return row(title, esc(t("density_d")), densitySeg());
      case "swatch": return row(title, `${esc(t("accent_d"))} <b class="theme-name">${esc(themeName(S.cfg.accent))}</b>`, `<div class="swatches">${ACCENTS.map(([n, c]) => `<button class="swatch" data-accent="${n}" aria-label="${esc(themeName(n))}" title="${esc(themeName(n))}" aria-pressed="${(S.cfg.accent || "dota") === n}" data-color="${c}"></button>`).join("")}</div>`);
      case "chips": { const skip = new Set(v || []); return `<div class="row stack"><p class="note pl">${esc(note)}</p><div class="chips">${SCHEMA.voiceLanguages.map(([c, n]) => `<button class="chip" data-chip="${esc(c)}" aria-pressed="${skip.has(c)}">${esc(n)}</button>`).join("")}</div></div>`; }
      default: return "";
    }
  }
  const sel = (key) => settingRow(SPEC[key]);

  // ----- panels: blocks with their own buttons and live status; redrawn when their content changes
  const PANELS = {
    data_folder() { return row(esc(t("row_data")), esc(S.meta.data_dir || ""), `<button class="btn" data-act="data_folder">${esc(t("open_data"))}</button>`); },
    engine() {
      const id = S.cfg.translator_engine || "google", cap = (S.meta.ai || {})[id];
      let html = row(esc(t("engine")), "", `<select data-select="translator_engine">${S.meta.engines.map((e) => `<option value="${esc(e.id)}"${e.id === id ? " selected" : ""}>${esc(e.label)}</option>`).join("")}</select>`);
      if (!cap) return html;
      const a = S.status.ai || {}, waiting = a.login === "waiting";
      const msg = S.aiMsg || (a.login && a.login !== "idle" && a.text ? { text: a.text, tone: a.login === "fail" ? "red" : a.login === "ok" ? "green" : "" } : null);   // a test result replaces the sign-in text
      html += `<div class="row stack"><p class="note pl">${esc(t(cap.oauth ? "ai_plan_help" : "ai_help"))}</p>`;
      if (cap.oauth) html += `<div class="ai-line"><span class="lbl">${esc(t("ai_account"))}</span><span class="note ${a.logged ? "t-green" : ""}">${esc(a.account || "")}</span><button class="btn small primary" data-act="ai_login">${esc(waiting ? t("ai_cancel") : t("ai_login_chatgpt"))}</button>${a.logged ? `<button class="btn small" data-act="ai_logout">${esc(t("ai_logout"))}</button>` : ""}</div>`;
      else html += `<div class="ai-line"><span class="lbl">${esc(t(cap.needs_key ? "ai_key" : "ai_key_optional"))}</span><input type="${S.reveal ? "text" : "password"}" data-input="api_key" value="${esc(keyValue())}" autocomplete="off" spellcheck="false"><button class="btn small" data-act="reveal">${esc(S.reveal ? t("hide") : t("show"))}</button></div>`;
      html += `<div class="ai-line"><span class="lbl">${esc(t("ai_model"))}</span><input type="text" data-input="ai_model" value="${esc(S.cfg.ai_model || "")}" placeholder="${esc(t("ai_model_auto", { hint: cap.hint || "" }))}" autocomplete="off" spellcheck="false"></div>`;
      if (cap.has_base_url) html += `<div class="ai-line"><span class="lbl">${esc(t("ai_base_url"))}</span><input type="text" data-input="ai_base_url" value="${esc(S.cfg.ai_base_url || "")}" autocomplete="off" spellcheck="false"></div>`;
      html += `<div class="btn-row">${id === "openrouter" ? `<button class="btn small primary" data-act="ai_login">${esc(waiting ? t("ai_cancel") : t("ai_connect_openrouter"))}</button>` : ""}<button class="btn small" data-act="ai_key_page"${dis(!cap.key_page)}>${esc(t(cap.oauth ? "ai_usage_page" : "ai_get_key"))}</button><button class="btn small" data-act="test">${esc(t("ai_test"))}</button></div>`;
      html += `<div class="note pl ai-status ${msg ? tone(msg.tone) : ""}">${esc(msg ? msg.text : "")}</div></div>`;
      return html;
    },
    langdetect() { const ld = S.status.ld || {}; return `<div class="row stack"><p class="note pl ${ld.bad ? "t-red" : ""}">${esc(ld.text || "")}</p><p class="note pl">${esc(t("ld_note"))}</p></div>`; },
    hotkeys() {
      const hk = S.status.hotkeys || {}, text = S.hkMsg || hk.text || "", bad = S.hkMsg ? S.hkBad : !hk.ok;
      return `<div class="row stack"><div class="btn-row"><button class="btn" data-act="hotkeys_apply"${dis(!S.cfg.compose_enabled)}>${esc(t("apply"))}</button></div><div class="note pl ${text ? (bad ? "t-red" : "t-green") : ""}">${esc(text)}</div></div>`;
    },
    overlay_buttons() { return `<div class="row stack"><div class="btn-row"><button class="btn primary" data-act="preview">${esc(t("preview"))}</button><button class="btn" data-act="calibrate">${esc(t("test_capture"))}</button></div></div>`; },
    art() {
      const a = S.status.art || {}; const pct = a.total ? Math.round((100 * (a.saved || 0)) / a.total) : 0;
      const off = S.cfg.download_hero_art ? "" : " disabled";
      return `<div class="row stack"><div class="note pl" id="artCount">${esc(S.status.art_text || t("art_count", { saved: a.saved || 0, total: a.total || 0 }))}</div><div class="progress"><i id="artBar" data-p="${pct}"></i></div>
        <div class="btn-row"><button class="btn primary" data-act="art_retry"${off}>${esc(t("btn_retry_art"))}</button><button class="btn" data-act="art_folder">${esc(t("btn_open_art"))}</button><button class="btn" data-act="art_manual">${esc(t("btn_manual_art"))}</button><button class="btn" data-act="art_copy">${esc(t("btn_copy_missing_art"))}</button></div></div>`;
    },
    voice() {
      const v = S.status.voice || {}, job = v.job || { phase: "idle" }, busy = job.phase !== "idle";
      let html = `<div class="row stack"><p class="note pl">${esc(t("voice_requirements", SCHEMA.voiceNeeds))}</p>${v.hint ? `<p class="note t-yellow pl">${esc(v.hint)}</p>` : ""}<div class="voice-status pl ${tone(v.color)}">${esc(v.text || "")}</div>`;
      if (job.phase === "downloading") html += `<div class="progress"><i data-p="${Math.round(100 * (job.progress || 0))}"></i></div>`;
      html += `</div>`;
      const missing = new Set(v.missing || []);
      for (const c of v.components || []) {
        const installing = busy && job.kind === "install" && (job.component === c.id || (job.component == null && missing.has(c.id)));
        const removing = job.phase === "removing" && job.component === c.id;
        const text = installing ? t("voice_btn_installing") : removing ? t("voice_btn_removing") : c.ready ? t("voice_btn_uninstall") : t("voice_btn_install");
        html += row(esc(c.name), esc(c.text), `<button class="btn small${c.ready || installing ? "" : " primary"}${c.ready && !installing ? " danger" : ""}" data-act="voice_component" data-arg="${esc(c.id)}"${dis(busy || !c.available)}>${esc(text)}</button>`);
      }
      html += `<div class="row stack"><div class="btn-row">${(v.missing || []).length && !busy ? `<button class="btn primary" data-act="voice_missing">${esc(t("voice_btn_install_missing"))}</button>` : ""}${job.cancellable ? `<button class="btn" data-act="voice_cancel">${esc(t("voice_cancel"))}</button>` : ""}<button class="btn" data-act="voice_folder">${esc(t("voice_open_folder"))}</button></div></div>`;
      return html;
    },
    voice_debug() {
      let html = row(esc(t("cb_voice_debug")), "", `<button class="switch" role="switch" aria-checked="${S.debug}" data-local="debug" aria-label="${esc(t("cb_voice_debug"))}"><span></span></button>`);
      if (S.debug) {
        const choices = (S.status.sources || []);
        html += row(esc(t("voice_listen_to")), "", `<input type="text" list="srcList" data-source value="${esc(S.cfg.voice_source || "")}" spellcheck="false" autocomplete="off"><datalist id="srcList">${choices.map((c) => `<option value="${esc(c)}"></option>`).join("")}</datalist><button class="btn small" data-act="voice_sources">${esc(t("btn_voice_refresh"))}</button>`)
          + `<div class="row stack"><p class="note t-yellow pl">${esc(t("voice_source_note"))}</p></div>`;
      }
      return html;
    },
    dota() {
      const st = S.status, has = !!st.dota_path;
      return `<div class="row stack"><input type="text" data-input="dota_folder" value="${esc(S.cfg.dota_folder || "")}" spellcheck="false" autocomplete="off"><div class="note ${has ? (st.gsi ? "t-green" : "t-yellow") : "t-red"}">${esc(has ? t(st.gsi ? "gsi_installed" : "gsi_not_installed") : t("dota_not_found"))}</div>
        <div class="btn-row"><button class="btn" data-act="dota_browse">${esc(t("browse"))}</button><button class="btn" data-act="dota_detect">${esc(t("detect"))}</button><button class="btn" data-act="gsi_install">${esc(t("install"))}</button><button class="btn" data-act="gsi_uninstall">${esc(t("uninstall"))}</button></div></div>`;
    },
    updates() { return row(esc(t("current_version", { v: S.status.version || "" })), esc(S.updateMsg || ""), `<button class="btn primary" data-act="update_check">${esc(t("check_now"))}</button>`); },
    home_dota() {
      const st = S.status, has = !!st.dota_path;
      return row(`<span class="${has ? "" : "t-red"}">${esc(has ? st.dota_path : t("dota_not_found"))}</span>`, `<span class="${has ? (st.gsi ? "t-green" : "t-yellow") : "t-yellow"}">${esc(t(has && st.gsi ? "gsi_installed" : "gsi_not_installed"))}</span>`,
        has ? `<button class="btn ${st.gsi ? "" : "primary"}" data-act="gsi_toggle">${esc(t(st.gsi ? "uninstall" : "install"))}</button>` : `<button class="btn primary" data-act="go_settings">${esc(t("nav_settings"))}</button>`);
    },
    home_conn() { const c = S.status.conn || {}; return `<div class="row stack"><div class="pl ${tone(c.dot)}">${esc(c.text || "")}</div>${c.match ? `<div class="note">${esc(c.match)}</div>` : ""}</div>`; },
    home_session() { const s = S.status.stats || {}; return row(esc(t("session_in")), "", `<strong>${+s.in || 0}</strong>`) + row(esc(t("session_out")), "", `<strong>${+s.out || 0}</strong>`); },
  };
  const panel = (name) => `<div class="panel" data-panel="${name}">${PANELS[name]()}</div>`;
  const panelGroup = (title, name) => `<section class="group"><div class="group-title">${esc(title)}</div>${panel(name)}</section>`;

  function renderTab(tab) {
    return SCHEMA.layout.filter((g) => g.tab === tab).map((g) => group(label(g.title), g.items.map((it) => (typeof it === "string" ? settingRow(SPEC[it]) : panel(it.panel))))).join("");
  }
  const renderHome = () => panelGroup(t("card_dota"), "home_dota") + panelGroup(t("card_connection"), "home_conn") + panelGroup(t("card_session"), "home_session")
    + group(t("quick_title"), ["incoming_target_lang", "outgoing_lang", "overlay_enabled", "show_original"].map(sel))
    + group(t("tips_title"), [`<div class="row stack"><div class="note pl">${esc(t("tips"))}</div></div>`]);

  // ----- chat rows (Live and History)
  const initial = (name) => Array.from(String(name))[0] || "?";
  const dirTag = (m) => ({ out: t("dir_out"), voice: "🎤 " + t("dir_voice"), test: t("dir_test") }[m.dir] || "");
  const msgHtml = (m, i) => `<article class="msg${m.fresh ? " fresh" : ""}"${i == null ? "" : ` data-i="${i}" tabindex="0"`}><div class="avatar${m.icon ? " pic" : ""}" data-bg="${esc(m.color)}">${m.icon ? `<img src="${esc(m.icon)}" alt="">` : esc(initial(m.name))}</div><div class="body"><div class="who"><span class="name" data-fg="${esc(m.color)}">${esc(m.name)}</span>${m.channel ? `<span class="chan ${m.channel === "allies" ? "allies" : ""}">${esc(m.channel === "allies" ? t("to_allies") : t("to_all"))}</span>` : ""}${dirTag(m) ? `<span class="dirtag">${esc(dirTag(m))}</span>` : ""}</div><div class="tr">${esc(m.translation)}</div><div class="orig">${esc(m.text)}</div></div><div class="meta"><span class="lang">${esc(m.lang + (m.tgt ? "→" + m.tgt : ""))}</span><br>${esc(m.time)}</div></article>`;
  function rowsHtml(list, indexed, prev, base) {   // oldest first, a "Match id" header in front of every run of one match and a day header when the date changes; prev/base continue a list already drawn
    let day = (prev && prev.date) || null, match = prev ? prev.match : undefined, out = "";
    list.forEach((m, i) => {
      if (match === undefined || m.match !== match) { match = m.match; out += `<div class="day match">${esc(t("match_id_label"))} ${esc(match || t("practice"))}</div>`; }
      if (m.date && m.date !== day) { day = m.date; out += `<div class="day">${esc(day)}</div>`; }
      out += msgHtml(m, indexed ? (base || 0) + i : null);
    });
    return out;
  }
  const liveFeedHtml = () => rowsHtml(S.feed) || `<div class="empty"><img src="img/empty.svg" alt="">${esc(t("live_empty"))}</div>`;
  const feedClass = (list) => (list.length > LONG_LIST ? "feed long" : "feed");
  const markLong = (el, list) => { if (el && el.classList) el.classList.toggle("long", list.length > LONG_LIST); };
  // the mute button of Dota's scoreboard, drawn here: text and voice struck through
  const MUTE_ICON = '<svg viewBox="0 0 24 24" aria-hidden="true"><path class="g" d="M3 5h8M7 5v8"/><path class="f" d="M12 15h2.6l3.4-2.8v9l-3.4-2.8H12z"/><path class="g" d="M20 14.5a3.4 3.4 0 010 5"/><path class="s" d="M17.5 3.5l-11 17"/></svg>';
  function muteBarHtml() {   // the ten players by their colour, Radiant then Dire, each with a mute button
    const list = S.status.players || [];
    if (list.length !== 10) return "";
    const chip = (p, i) => {
      const who = p.name ? `${p.label} · ${p.name}` : p.label;
      const hint = p.you ? `${who} · ${t("mute_you")}` : `${t(p.muted ? "unmute" : "mute")} ${who}`;
      return `<span class="pchip${p.muted ? " muted" : ""}${p.you ? " you" : ""}" title="${esc(hint)}"><i class="pdot" data-bg="${esc(p.color)}"></i><button class="mute" data-act="mute" data-seat="${i}" aria-pressed="${!!p.muted}" aria-label="${esc(hint)}"${dis(p.you && !p.muted)}>${MUTE_ICON}</button></span>`;
    };
    const team = (name, from) => `<div class="pteam"><span class="pteam-name">${esc(t(name))}</span>${list.slice(from, from + 5).map((p, i) => chip(p, from + i)).join("")}</div>`;
    return team("radiant", 0) + team("dire", 5);
  }
  let muteBarShown = "";
  function paintMuteBar() {   // only when something changed: a redraw under the pointer would swallow a click
    if (S.page !== "live" || !view.querySelector) return;
    const bar = view.querySelector("#mutebar"); if (!bar) return;
    const html = muteBarHtml(); if (html === muteBarShown) return;
    muteBarShown = html; redraw(bar, html); paintDynamic(bar);
  }
  function renderLive() {
    const c = S.compose;
    muteBarShown = muteBarHtml();
    return `<div class="mutebar" id="mutebar">${muteBarShown}</div><div class="pane"><div class="${feedClass(S.feed)}" id="feed">${liveFeedHtml()}</div></div>
      <div class="compose"><input type="text" id="composeText" value="${esc(S.draft)}" placeholder="${esc(t("compose_placeholder"))}" autocomplete="off"><button class="btn primary" data-act="send" id="composeBtn"${dis(c.busy)}>${esc(t("compose_btn"))}</button>
        <p class="note compose-note pl">${esc(t("compose_hint"))}</p><p class="note compose-note pl ${tone(c.tone)}" id="composeStatus">${esc(c.text)}</p></div>`;
  }
  function historyFeedHtml() {
    if (!S.historyLoaded) return `<div class="empty">${esc(t("loading"))}</div>`;
    if (!S.history.length) return `<div class="empty"><img src="img/empty.svg" alt="">${esc(S.cfg.save_history === false ? t("history_off") : t("history_empty"))}</div>`;
    return rowsHtml(S.history, true);
  }
  const detailHead = (m) => [m.dir === "in" ? t("dir_in") : dirTag(m), m.channel ? t(m.channel === "allies" ? "to_allies" : "to_all") : "", m.slot, `${m.date} ${m.time}`.trim()].filter(Boolean).join(" · ");   // the classic table's Type, Channel, Player and Date columns
  const detailHtml = () => { const m = S.history[S.sel]; return m ? `<div class="pl note">${esc(detailHead(m))}</div><div class="pl"><b>[${esc(m.lang)}]</b> ${esc(m.text)}</div><div class="pl"><b>[${esc(m.tgt || "?")}]</b> ${esc(m.translation)}</div>` : `<span class="note">${esc(t("detail_empty"))}</span>`; };
  function renderHistory() {
    const opts = [`<option value="__all__"${S.match == null ? " selected" : ""}>${esc(t("all_matches"))}</option>`].concat(S.sessions.map((s) => `<option value="${esc(s.match)}"${S.match === s.match ? " selected" : ""}>${esc(s.label)}</option>`));
    return `<div class="toolbar"><input type="text" class="search" id="historySearch" value="${esc(S.search)}" placeholder="${esc(t("search"))}" autocomplete="off" spellcheck="false"><select data-hmatch>${opts.join("")}</select>
      <button class="btn small" data-act="h_refresh">${esc(t("refresh"))}</button><button class="btn small" data-act="h_export">${esc(t("export"))}</button><button class="btn small danger" data-act="h_clear">${esc(t("delete_all"))}</button></div>
      <div class="pane"><div class="${feedClass(S.history)}" id="hfeed">${historyFeedHtml()}</div></div><div class="detail" id="detail">${detailHtml()}</div>`;
  }
  function renderTop() {   // controls in the page header
    const el = $("#topActions");
    el.innerHTML = S.page === "live" ? `<button class="btn small" data-act="live_clear">${esc(t("clear"))}</button>` + densitySeg() : S.page === "history" ? densitySeg() : "";
  }
  const renderAbout = () => group("", [`<div class="about-head"><img src="img/logo.png" alt=""><div><strong>Dota Chat Translator</strong><span class="note">${esc(t("about_tag"))}</span></div></div><dl class="kv"><dt>${esc(t("k_version"))}</dt><dd>${esc(S.status.version || "")}</dd><dt>${esc(t("k_licence"))}</dt><dd>MIT</dd><dt>${esc(t("k_source"))}</dt><dd>github.com/Glodar/DotaOverlayTranslator-GSI</dd></dl><p class="note about-text">${esc(t("about_text"))}</p>`]);

  // ----- painting
  // on Live and History the list scrolls inside its frame; every other page scrolls as a whole
  const scroller = () => (view.querySelector && view.querySelector(S.page === "live" ? "#feed" : S.page === "history" ? "#hfeed" : null)) || view;
  function toBottom() {   // the newest line in view. Rows drawn for the first time can be taller than the guess, so once more afterwards
    const end = () => { const el = scroller(); el.scrollTop = el.scrollHeight; };
    end();
    if (typeof requestAnimationFrame === "function") requestAnimationFrame(() => requestAnimationFrame(end));
  }
  function paintDynamic(scope) {  // values that cannot be written as inline styles (the page forbids them)
    const v = scope || view;
    v.querySelectorAll("[data-bg]").forEach((el) => { el.style.background = el.dataset.bg; });
    v.querySelectorAll("[data-fg]").forEach((el) => { el.style.color = el.dataset.fg; });
    v.querySelectorAll("input[type=range]").forEach((el) => el.style.setProperty("--fill", el.dataset.fill + "%"));
    v.querySelectorAll(".swatch").forEach((el) => { el.style.backgroundColor = el.dataset.color; });
    v.querySelectorAll(".progress i[data-p]").forEach((el) => el.style.setProperty("--p", el.dataset.p + "%"));
  }
  function renderNav() {
    $("#nav").innerHTML = PAGES.map((p) => `<button class="nav-item" data-page="${p}"${S.page === p ? ' aria-current="page"' : ""}><svg viewBox="0 0 24 24" aria-hidden="true">${ICONS[p]}</svg>${esc(t("nav_" + p))}</button>`).join("");
  }
  function pageBody() {
    return S.page === "settings" ? renderTab(S.tab) : S.page === "home" ? renderHome() : S.page === "live" ? renderLive() : S.page === "about" ? renderAbout() : renderHistory();
  }
  let redrawing = 0;   // a redraw removes the focused field; the browser's "changed" / "left" events for that are not the user's
  function redraw(el, html) { redrawing++; try { el.innerHTML = html; } finally { redrawing--; } }
  function markPanels() {   // what was just drawn needs no second drawing (which would also drop the focus)
    PANEL_SIG.clear();
    if (view.querySelectorAll) view.querySelectorAll("[data-panel]").forEach((el) => { if (PANELS[el.dataset.panel]) PANEL_SIG.set(el, PANELS[el.dataset.panel]()); });
  }
  const FIELDS = ["data-input", "data-hk", "data-port", "data-select", "data-range"];
  function holdFocus() {   // returns a function that puts focus, caret and not-yet-saved text back after a redraw
    const el = typeof document !== "undefined" && document.activeElement;
    if (!el || !el.getAttribute || !view.contains || !view.contains(el)) return () => {};
    const attr = FIELDS.find((a) => el.getAttribute(a) != null);
    const where = el.id ? "#" + el.id : attr ? `[${attr}="${el.getAttribute(attr)}"]` : null;
    if (!where) return () => {};
    const typed = el.dataset.dirty ? el.value : null, from = el.selectionStart, to = el.selectionEnd;
    return () => {
      const next = view.querySelector(where); if (!next) return;
      next.focus({ preventScroll: true });
      if (typed != null) { next.value = typed; next.dataset.dirty = "1"; }   // after focus(): focusing a list field empties it
      if (from != null && next.setSelectionRange) try { next.setSelectionRange(from, to); } catch (e) {}
    };
  }
  function paintWindow() {   // our own title bar, when the program took Windows' one away
    const root_ = typeof document !== "undefined" && document.documentElement;
    if (!root_ || !root_.classList) return;
    const w = (S.meta && S.meta.window) || {};
    root_.classList.toggle("framed", !!w.custom_titlebar);
    root_.classList.toggle("maximized", !!w.maximized);
    if (!w.custom_titlebar || !$) return;
    const ver = $("#tbVer"); if (ver) ver.textContent = S.status.version ? "v" + S.status.version : "";
    document.querySelectorAll("[data-win]").forEach((b) => {
      const op = b.dataset.win, text = t(op === "maximize" && w.maximized ? "win_restore" : "win_" + op);
      b.setAttribute("aria-label", text); b.title = text;
    });
  }
  const winAction = async (op, edge) => { try { await root.bridge.action("window", edge ? { op, edge } : { op }); } catch (e) {} };
  function onWindowDown(e) {   // a press on the title bar or a top edge: Windows takes the drag over from here
    if (e.button !== 0 || !e.target.closest) return;
    const grip = e.target.closest("[data-edge]");
    if (grip) { e.preventDefault(); return winAction("resize", grip.dataset.edge); }
    if (e.target.closest("[data-win]")) return e.preventDefault();   // no focus ring on the window buttons
    // Show/Hide leaves the key box focused: leaving it would save and redraw between press and release, and the click was lost
    if (e.target.closest('[data-act="reveal"]')) return e.preventDefault();
    if (!e.target.closest("[data-drag]")) return;
    e.preventDefault();
    return winAction(e.detail === 2 ? "maximize" : "drag");
  }
  async function announceReady() {   // the window stays hidden until the page says it is drawn (app/webwindow.py)
    let sent = false;
    const send = () => { if (sent) return; sent = true; Promise.resolve(root.bridge.action("ui_ready", {})).catch(() => {}); };
    const wait = (ms) => new Promise((r) => setTimeout(r, ms));
    const pictures = Array.from((typeof document !== "undefined" && document.images) || [], (img) => (img.decode ? img.decode().catch(() => {}) : null));
    await Promise.race([Promise.all(pictures), wait(400)]);
    if (typeof requestAnimationFrame === "function") requestAnimationFrame(() => requestAnimationFrame(send));
    setTimeout(send, 120);   // a hidden window may not run animation frames at all
  }
  function render() {
    const refocus = holdFocus();
    $("#pageTitle").textContent = t(S.page === "home" ? "home_title" : S.page + "_title");
    renderNav(); renderTop();
    paintQuit();
    const tabs = $("#tabs"); tabs.hidden = S.page !== "settings";
    if (S.page === "settings") tabs.innerHTML = TABS.map((k) => `<button class="tab" role="tab" data-tab="${k}" aria-selected="${S.tab === k}">${esc(t("tab_" + k))}</button>`).join("");
    if (S.booting) view.classList.add("still"); else view.classList.remove("still");   // the first page appears whole, not sliding in
    view.classList.toggle("split", S.page === "live" || S.page === "history");
    redraw(view, pageBody());
    markPanels();
    paintDynamic();
    if (S.page === "live" || S.page === "history") toBottom();
    $("#verText").textContent = t("version", { v: S.status.version || "" });
    paintWindow();
    refocus();
    paintStatus();
    document.documentElement.lang = S.cfg.ui_lang || "en";
    document.documentElement.dataset.accent = S.cfg.accent || "dota";
    document.documentElement.dataset.density = S.cfg.density === "comfortable" ? "comfortable" : "compact";
  }
  function rerender() {   // the same page again (a switch that greys other controls changed), keeping the scroll position and the focus
    const refocus = holdFocus(); const top = scroller().scrollTop; view.classList.add("still"); redraw(view, pageBody()); markPanels(); paintDynamic(); scroller().scrollTop = top; refocus();
  }
  const PANEL_SIG = new Map();
  function refreshPanels() {   // status panels change on their own: redraw only the ones whose content changed and that are not being typed in
    if (!view || !view.querySelectorAll) return;
    view.querySelectorAll("[data-panel]").forEach((el) => {
      const name = el.dataset.panel; if (!PANELS[name]) return;
      const html = PANELS[name]();
      if (PANEL_SIG.get(el) === html) return;
      if (PANEL_SIG.has(el) && typeof document !== "undefined" && el.contains(document.activeElement) && /^(INPUT|SELECT|TEXTAREA)$/.test(document.activeElement.tagName)) return;
      PANEL_SIG.set(el, html); if (el.innerHTML !== html) { redraw(el, html); paintDynamic(el); }
    });
  }
  function paintStatus() {
    const c = S.status.conn || {}, on = c.dot ? c.dot === "green" : !!S.status.gsi;
    const pill = $("#gsiPill"); pill.classList.toggle("on", on); pill.classList.toggle("warn", c.dot === "yellow");
    $("#gsiText").textContent = c.status || t(on ? "gsi_on" : "gsi_off");
    refreshPanels();
    paintMuteBar();
    const bar = view.querySelector("#artBar"); if (bar) bar.style.setProperty("--p", bar.dataset.p + "%");
    watchJobs();
  }
  let lastJob = "idle", seenMsg = "";
  function watchJobs() {   // the voice install asks before it downloads and says how it ended
    const job = (S.status.voice || {}).job || { phase: "idle" };
    if (job.phase === "confirm" && !S.asking) {
      S.asking = true;
      confirmBox(job.text, job.kind === "remove" ? t("voice_btn_uninstall") : t("voice_btn_install")).then(async (yes) => { await root.bridge.action("voice_confirm", { accept: yes }); S.asking = false; await refreshStatus(); });
    }
    const msg = job.error || job.notice || "";
    if (msg && msg !== seenMsg) { seenMsg = msg; notify(msg); }
    if (!msg) seenMsg = "";
    if (lastJob !== "idle" && job.phase === "idle") refreshState(true);   // a job ended: the settings it changes (voice on, GPU, model) are read again
    lastJob = job.phase;
  }
  function go(page, tab) {
    S.page = PAGES.includes(page) ? page : "home"; if (tab) S.tab = tab;
    const hash = "#" + S.page + (S.page === "settings" ? "/" + S.tab : "");
    if (root.location && root.location.hash !== hash) { try { root.history.replaceState(null, "", hash); } catch (e) {} }
    enter();
  }
  function enter() {   // show the page; History is read again every time it is opened
    hideKey();
    if (S.page === "history") { S.historyLoaded = false; S.sel = -1; loadHistory(); loadSessions(); }
    render();
    if (S.page === "home" || S.page === "settings") return freshen(S.page);
  }
  async function freshen(page) {
    const before = JSON.stringify(S.cfg);
    await refreshState(false);
    if (S.page === page && view && view.querySelector && JSON.stringify(S.cfg) !== before) { rerender(); paintStatus(); }
  }
  let historySeq = 0;
  async function loadHistory() {
    const seq = ++historySeq;
    let rows = [];
    try {
      const r = await root.bridge.action("history", { limit: HISTORY_LIMIT, search: S.search, match: S.match });
      rows = r && Array.isArray(r.rows) ? r.rows : [];
      const icons = r && Array.isArray(r.icons) ? r.icons : [];
      rows.forEach((m) => { if (m && typeof m.icon === "number") m.icon = icons[m.icon] || ""; });
    } catch (e) {}
    if (seq !== historySeq) return;   // a newer search is on its way
    S.history = rows.filter((m) => m && typeof m === "object").map((m) => toLine(m, false, ""));
    S.historyLoaded = true; S.sel = -1;
    paintHistory(true);
  }
  async function loadSessions() {
    try { const r = await root.bridge.action("history_sessions", {}); S.sessions = r && Array.isArray(r.sessions) ? r.sessions : []; } catch (e) { S.sessions = []; }
    if (S.sessions.length && S.match != null && !S.sessions.some((s) => s.match === S.match)) S.match = null;
    if (S.page === "history") { const sel = view.querySelector("[data-hmatch]"); if (sel) sel.outerHTML = renderHistory().match(/<select data-hmatch>[\s\S]*?<\/select>/)[0]; }
  }
  function paintHistory(scroll) {   // only the list and the detail box: the search box keeps its focus
    if (S.page !== "history") return;
    const f = view.querySelector("#hfeed"); if (!f) return render();
    f.innerHTML = historyFeedHtml(); markLong(f, S.history); paintDynamic(f);
    const d = view.querySelector("#detail"); if (d) d.innerHTML = detailHtml();
    if (scroll) toBottom();
  }

  function appendHistory(line, stick) {   // one more saved line at the end of the open list
    S.history.push(line);
    if (S.history.length > HISTORY_CAP + 100) { const cut = S.history.length - HISTORY_CAP; S.history.splice(0, cut); S.sel = Math.max(-1, S.sel - cut); return paintHistory(stick); }
    const f = view.querySelector("#hfeed");
    if (!f || S.history.length === 1 || !f.insertAdjacentHTML) return paintHistory(stick);
    const before = f.children.length;
    f.insertAdjacentHTML("beforeend", rowsHtml([line], true, S.history[S.history.length - 2], S.history.length - 1));
    Array.from(f.children).slice(before).forEach((el) => paintDynamic(el));
    markLong(f, S.history);
    if (stick) toBottom();
  }

  // ----- settings
  async function setKey(key, value, quiet) {
    const prev = S.cfg[key]; S.cfg[key] = value;
    let r; try { r = await root.bridge.set(key, value); } catch (e) { r = { ok: false, error: String(e) }; }
    if (r && r.ok === false) {
      S.cfg[key] = prev;
      if (r.need) await offerInstall(r.need); else toast(r.error && r.error !== "failed" ? r.error : t("failed"));
      await refreshState(true); return r;
    }
    if (!quiet) toast((r && r.text) || t("saved"));
    if (r && r.refresh) await refreshState(true);
    else if (S.page === "settings" && (key === "local_detector" || Object.values(SPEC).some((s) => s.needs === key || s.off_when === key))) rerender();
    return r;
  }
  async function offerInstall(need) {   // the classic "Install it now?" questions of the voice switches
    if (!(await confirmBox(need.text, t("voice_btn_install")))) return;
    const args = { component: need.component };
    if (need.then) { args.then_key = need.then[0]; args.then_value = need.then[1]; }
    await root.bridge.action("voice_install", args);
    await refreshStatus();
  }
  async function refreshState(full) {
    try {
      const st = await root.bridge.getState();
      if (st.cfg) S.cfg = st.cfg;
      S.status = st.status || S.status; if (st.meta) S.meta = st.meta;
    } catch (e) {}
    if (full) { const top = scroller().scrollTop; render(); scroller().scrollTop = top; }
  }

  // ----- actions
  async function copyText(text) {
    try { const r = await root.bridge.action("copy", { text }); if (r && r.ok === false) throw new Error("no"); if (!root.bridge.isMock()) return true; } catch (e) {}
    try { if (navigator.clipboard) { await navigator.clipboard.writeText(text); return true; } } catch (e) {}
    const ta = document.createElement("textarea"); ta.value = text; document.body.appendChild(ta); ta.select();
    let ok = false; try { ok = document.execCommand("copy"); } catch (e) {} ta.remove(); return ok;
  }
  function paintQuit() { const b = $ && $("#quitBtn"); if (!b) return; b.textContent = t(S.quitArmed ? "quit_again" : "btn_quit"); b.classList.toggle("armed", S.quitArmed); }
  function disarmQuit() { S.quitArmed = false; clearTimeout(S.quitTimer); paintQuit(); }
  function say(r, okText) {   // okText "" = nothing to report when it worked (the effect is visible); answers marked "dialog" stay until read
    const failed = r && r.ok === false;
    const msg = failed ? (r.error === "unavailable" ? t("unavailable") : r.error || t("failed")) : (r && r.text) || (okText === undefined ? t("saved") : okText);
    if (!msg) return;
    return r && r.dialog ? notify(msg) : toast(msg);
  }
  async function hostCall(name, args, okText) { let r = null; try { r = await root.bridge.action(name, args || {}); } catch (e) {} say(r, okText); await refreshStatus(); return r; }
  function setCompose(text, toneName, busy) { S.compose = { text, tone: toneName || "muted", busy: !!busy }; if (S.page === "live" && view) { const s = view.querySelector("#composeStatus"); if (s) { s.textContent = text; s.className = "note compose-note pl " + tone(toneName); } const b = view.querySelector("#composeBtn"); if (b) b.disabled = !!busy; } }
  async function offerUpdate(r) {   // asked after "check now" and when the check at start-up found one
    const pick = await openDialog(`<h3>${esc(t("update_title"))}</h3><p class="pl">${esc(t("update_text", { new: r.version, cur: S.status.version || "" }))}</p><p class="pl note">${esc(t("update_notes"))}\n${esc(r.notes || "—")}</p>`,
      [{ label: t("update_skip"), value: "skip" }, { label: t("update_later"), value: "later" }, { label: r.can_self_update ? t("update_now") : t("update_open_page"), value: "now", primary: true, focus: true }]);
    if (pick === "skip") await root.bridge.action("update_skip", { version: r.version });
    else if (pick === "now") say(await root.bridge.action("update_install", {}), r.can_self_update ? t("update_downloading", { pct: 0 }) : "");
  }
  const ACTIONS = {
    async reveal() {
      if (S.reveal) { hideKey(); refreshPanels(); return paintKey(); }
      S.reveal = true; refreshPanels(); paintKey();
      await S.keySaving;   // a key that is still being saved is the one to show
      if (!S.reveal || S.shown || S.cfg.api_key !== KEY_MASK) return;
      let r = null; try { r = await root.bridge.action("ai_key_reveal", {}); } catch (e) {}
      if (!S.reveal) return;   // hidden again, or the page was left, meanwhile
      if (r && r.ok && typeof r.key === "string") S.shown = { provider: String(r.provider), key: r.key };
      else { hideKey(); toast((r && r.error) || t("failed")); }
      refreshPanels(); paintKey();
    },
    async quit() {   // two clicks: the first one only arms the button, the second asks the program to exit
      clearTimeout(S.quitTimer);
      if (!S.quitArmed) { S.quitArmed = true; paintQuit(); S.quitTimer = setTimeout(disarmQuit, 3000); return "armed"; }
      let r = null; try { r = await root.bridge.action("quit", {}); } catch (e) {}
      if (!r || r.ok === false) { disarmQuit(); toast(t("quit_failed")); return "failed"; }
      return "quit";
    },
    async test() { S.aiMsg = { text: t("ai_testing"), tone: "" }; refreshPanels(); await S.keySaving; let r = null; try { r = await root.bridge.action("test_provider", {}); } catch (e) {} S.aiMsg = { text: (r && r.text) || t("failed"), tone: r && r.ok ? "green" : "red" }; refreshPanels(); },
    async preview() { say(await root.bridge.action("preview_overlay", {}), ""); },
    calibrate() { return hostCall("calibrate", {}, ""); },
    async mute(el) {
      const seat = +el.dataset.seat, muted = el.getAttribute("aria-pressed") !== "true";
      let r = null; try { r = await root.bridge.action("mute", { seat, muted }); } catch (e) {}
      if (!r || !r.status) return toast(t("failed"));
      S.status = r.status; paintMuteBar();
    },
    async art_retry() { const r = await root.bridge.action("art_retry", {}); toast(({ started: t("started"), busy: t("art_retry_busy"), off: t("art_retry_off") })[r && r.result] || t("failed")); await refreshStatus(); },
    async art_copy() { const r = await root.bridge.action("art_missing", {}); if (!r || !r.text) return toast(t("art_nothing_missing")); const ok = await copyText(r.text); toast(ok ? t("art_copied", { n: r.n || r.text.split("\n").length }) : t("copy_failed")); },
    async art_folder() { say(await root.bridge.action("open_folder", { which: "art" }), ""); },
    async data_folder() { say(await root.bridge.action("open_folder", { which: "data" }), ""); },
    async voice_folder() { say(await root.bridge.action("open_folder", { which: "voice" }), ""); },
    async gsi_install() { const r = await root.bridge.action("gsi_install", {}); await refreshStatus(); await say(r); },
    async gsi_uninstall() { const r = await root.bridge.action("gsi_uninstall", {}); await refreshStatus(); await say(r); },
    async gsi_toggle() { return S.status.gsi ? ACTIONS.gsi_uninstall() : ACTIONS.gsi_install(); },
    go_settings() { go("settings", "advanced"); },
    async dota_detect() { const r = await root.bridge.action("dota_detect", {}); say(r); await refreshState(true); },
    async dota_browse() { const r = await root.bridge.action("dota_browse", {}); if (!(r && r.cancelled)) say(r); await refreshState(true); },
    async art_manual() { const r = await root.bridge.action("art_manual", {}); await openDialog(`<h3>${esc((r && r.title) || t("manual_title"))}</h3><p class="pl">${esc((r && r.text) || "")}</p>`, [{ label: t("close"), value: "ok", primary: true }]); },
    async ai_login() { S.aiMsg = null; hideKey(); const r = await root.bridge.action("ai_login", {}); if (r && r.ok === false) say(r); await refreshStatus(); },
    async ai_logout() { hideKey(); await root.bridge.action("ai_logout", {}); S.aiMsg = null; await refreshStatus(); },
    async ai_key_page() { say(await root.bridge.action("ai_key_page", {}), ""); },
    async hotkeys_apply() {
      const r = await root.bridge.action("hotkeys_apply", { team: S.hk.compose_hotkey_team != null ? S.hk.compose_hotkey_team : S.cfg.compose_hotkey_team, all: S.hk.compose_hotkey_all != null ? S.hk.compose_hotkey_all : S.cfg.compose_hotkey_all });
      S.hkBad = !(r && r.ok);
      S.hkMsg = !S.hkBad ? "" : (r && r.text) || (r && r.error === "unavailable" ? t("unavailable") : t("failed")); if (!S.hkBad) S.hk = {};
      await refreshState(false); refreshPanels();
    },
    async voice_component(el) {
      const id = el && el.dataset.arg, c = ((S.status.voice || {}).components || []).find((x) => x.id === id); if (!c) return;
      await root.bridge.action(c.ready ? "voice_uninstall" : "voice_install", { component: id }); await refreshStatus();
    },
    async voice_missing() { await root.bridge.action("voice_install", { component: null }); await refreshStatus(); },
    async voice_cancel() { await root.bridge.action("voice_cancel", {}); await refreshStatus(); },
    async voice_sources() { const r = await root.bridge.action("voice_sources", {}); if (r && Array.isArray(r.choices)) { S.status.sources = r.choices; refreshPanels(); } },
    async update_check() {
      S.updateMsg = t("update_checking"); refreshPanels();
      let r = null; try { r = await root.bridge.action("update_check", { manual: true }); } catch (e) {}
      S.updateMsg = "";
      if (!r || r.ok === false) { S.updateMsg = r && r.error === "unavailable" ? t("unavailable") : t("update_check_failed", { err: (r && r.error) || "?" }); return refreshPanels(); }
      if (r.state !== "available") { S.updateMsg = t("up_to_date", { v: S.status.version || "" }); return refreshPanels(); }
      refreshPanels();
      await offerUpdate(r);
    },
    async send() {
      const box = $("#composeText"); const text = box.value.trim(); if (!text || S.compose.busy) return;
      setCompose(t("compose_working"), "muted", true); clearTimeout(S.composeTimer);
      S.composeTimer = setTimeout(() => setCompose("", "muted", false), 30000);
      let r = null; try { r = await root.bridge.action("send", { text }); } catch (e) {}
      if (!r || r.ok === false) { clearTimeout(S.composeTimer); setCompose(t("failed"), "red", false); return; }
      if (S.draft.trim() === text || box.value.trim() === text) { S.draft = ""; const now = $("#composeText"); if (now) now.value = ""; }
      if (root.bridge.isMock()) { clearTimeout(S.composeTimer); setCompose(t("compose_done", { lang: S.cfg.outgoing_lang === "auto" ? S.cfg.outgoing_fallback_lang : S.cfg.outgoing_lang, text }), "green", false); }
    },
    live_clear() { S.feed = []; render(); },
    h_refresh() { S.historyLoaded = false; paintHistory(); loadHistory(); loadSessions(); },
    async h_export() { const r = await root.bridge.action("history_export", { search: S.search, match: S.match }); if (r && r.cancelled) return; say(r, t("saved")); },
    async h_clear() {
      if (!(await confirmBox(t("confirm_delete")))) return;
      const r = await root.bridge.action("history_clear", { confirm: true }); say(r, t("saved")); S.match = null; S.sessions = []; S.historyLoaded = false; render(); loadHistory(); loadSessions();
    },
  };
  function onClick(e) {
    const win = e.target.closest("[data-win]"); if (win && win.dataset && win.dataset.win) return winAction(win.dataset.win);
    const el = e.target.closest("[data-page],[data-tab],[data-switch],[data-seg],[data-chip],[data-act],.swatch[data-accent],[data-local],[data-dlg],.msg[data-i]"); if (!el) return;
    const d = el.dataset;
    if (d.dlg !== undefined) { const dlg = $("#dlg"); if (dlg && dlg.close) dlg.close(d.dlg); return; }
    if (d.page) return go(d.page);
    if (d.tab) return go("settings", d.tab);
    if (d.switch) { if (el.disabled) return; const on = el.getAttribute("aria-checked") !== "true"; el.setAttribute("aria-checked", String(on)); return setKey(d.switch, on).then((r) => { if (r && r.ok === false) el.setAttribute("aria-checked", String(!on)); }); }
    if (d.local === "debug") { S.debug = !S.debug; if (!S.debug) { root.bridge.action("voice_source", { choice: "dota2.exe" }).then(() => refreshState(false)); S.cfg.voice_source = "dota2.exe"; } else ACTIONS.voice_sources(); refreshPanels(); return; }
    if (d.seg) { if (d.seg === "density") document.documentElement.dataset.density = d.v; setKey(d.seg, d.v); el.parentElement.querySelectorAll("button").forEach((b) => b.setAttribute("aria-pressed", String(b === el))); return; }
    if (d.chip) { const set = new Set(S.cfg.voice_skip_langs || []); set.has(d.chip) ? set.delete(d.chip) : set.add(d.chip); el.setAttribute("aria-pressed", String(set.has(d.chip))); return setKey("voice_skip_langs", [...set]); }
    if (d.accent) { document.documentElement.dataset.accent = d.accent; view.querySelectorAll(".swatch").forEach((b) => b.setAttribute("aria-pressed", String(b === el))); const label = view.querySelector(".theme-name"); if (label) label.textContent = themeName(d.accent); return setKey("accent", d.accent); }
    if (d.i !== undefined && el.classList.contains("msg")) { S.sel = +d.i; view.querySelectorAll(".msg.sel").forEach((x) => x.classList.remove("sel")); el.classList.add("sel"); const box = view.querySelector("#detail"); if (box) box.innerHTML = detailHtml(); return; }
    if (d.act && ACTIONS[d.act]) return ACTIONS[d.act](el);
  }
  let searchTimer;
  function onInput(e) {
    const el = e.target;
    if (el.id === "historySearch") { S.search = el.value.trim().slice(0, 100); clearTimeout(searchTimer); searchTimer = setTimeout(() => { S.historyLoaded = false; loadHistory(); }, 220); return; }
    if (el.id === "composeText") { S.draft = el.value; return; }
    if (el.dataset.hk) { S.hk[el.dataset.hk] = el.value; S.hkMsg = ""; return; }
    if (el.dataset.input || el.dataset.port || el.dataset.source !== undefined) el.dataset.dirty = "1";   // typed, not yet saved
    if (el.dataset.range) { const k = el.dataset.range; el.style.setProperty("--fill", fillPercent(+el.value, +el.min, +el.max) + "%"); const out = view.querySelector(`[data-out="${k}"]`); if (out) out.textContent = el.value + (el.dataset.unit || ""); }
  }
  function onFocusIn(e) {
    const el = e.target; if (!el.dataset) return;
    if (el.dataset.input === "api_key" && el.value === KEY_MASK) el.select();   // typing replaces the saved key
    if (el.dataset.source !== undefined) { el.dataset.held = el.value; el.value = ""; }   // or the list only offers what is already typed
  }
  function onFocusOut(e) {
    const el = e.target; if (redrawing || !el.dataset) return;
    if (el.dataset.source !== undefined && el.value === "") el.value = el.dataset.held || "";
    else if (el.dataset.dirty) return onChange(e);   // a redraw put the text back, so the browser will not report it
  }
  function onChange(e) {
    const el = e.target;
    if (redrawing) return;
    if (el.dataset.dirty) delete el.dataset.dirty;
    if (el.dataset.range) return setKey(el.dataset.range, +el.value);
    if (el.dataset.port) { const n = parseInt(el.value, 10); if (!(n >= 1024 && n <= 65535)) { el.value = S.cfg[el.dataset.port]; return toast(t("failed")); } return setKey(el.dataset.port, n, true).then((r) => { if (r && r.ok !== false) toast(t("restart_note")); }); }
    if (el.dataset.input === "api_key") {
      const v = el.value.trim();
      if (v === KEY_MASK || (!v && !S.cfg.api_key) || (S.shown && v === S.shown.key)) return;
      if (v.includes("\u2022")) { el.value = keyValue(); return toast(t("key_retype")); }
      S.shown = S.reveal && v ? { provider: engineId(), key: v } : null;   // what was just typed stays visible
      const saving = setKey("api_key", v).then((r) => { if (r && r.ok === false) S.shown = null; return r; });
      S.keySaving = saving.catch(() => {});
      return saving;
    }
    if (el.dataset.input) return setKey(el.dataset.input, el.value);
    if (el.dataset.source !== undefined) { if (!el.value) return; el.dataset.held = el.value; return root.bridge.action("voice_source", { choice: el.value }).then((r) => { if (r && r.ok) S.cfg.voice_source = r.exe; else toast(t("failed")); refreshPanels(); }); }
    if (el.dataset.hmatch !== undefined) { S.match = el.value === "__all__" ? null : el.value; S.historyLoaded = false; paintHistory(); loadHistory(); return; }
    if (el.dataset.select) {
      const k = el.dataset.select, spec = SPEC[k]; const value = spec && spec.numeric ? Number(el.value) : el.value;
      if (k === "translator_engine") { S.aiMsg = null; hideKey(); }
      return setKey(k, value).then((r) => { if (k === "ui_lang" && (!r || r.ok !== false)) return refreshState(true); });   // the engine names are translated too
    }
  }
  function onKey(e) {
    if ((e.key === "Enter" || e.key === " ") && e.target.classList && e.target.classList.contains("msg") && e.target.dataset.i !== undefined) { e.preventDefault(); return onClick({ target: e.target }); }
    if (e.key !== "Enter") return;
    if (e.target.id === "composeText") ACTIONS.send();
    else if (e.target.id === "historySearch") { clearTimeout(searchTimer); S.search = e.target.value.trim().slice(0, 100); S.historyLoaded = false; loadHistory(); }
    else if (e.target.dataset && e.target.dataset.input) e.target.blur();
  }

  // ----- data in
  // one chat line as the page keeps it (anything the program sends is turned into plain text here)
  const toLine = (m, fresh, defaultTime) => (m = m || {}, { fresh: !!fresh, name: String(m.name == null ? "?" : m.name), color: String(m.color || "#8b929c"), channel: m.channel === "allies" ? "allies" : m.channel === "all" ? "all" : "", text: String(m.text == null ? "" : m.text), translation: String(m.translation == null ? "" : m.translation), lang: String(m.lang || "??"), tgt: String(m.tgt || ""), time: String(m.time || defaultTime), date: String(m.date || ""), dir: String(m.dir || "in"), match: String(m.match || ""), saved: !!m.saved, slot: String(m.slot || ""), icon: /^data:image\/png;base64,[A-Za-z0-9+\/=]+$/.test(String(m.icon || "")) ? String(m.icon) : "", mine: !!m.mine });
  function addChat(m, quiet) {
    S.feed.forEach((x) => { x.fresh = false; });
    S.feed.push(toLine(m, !quiet, new Date().toTimeString().slice(0, 5)));
    if (S.feed.length > PENDING_FEED) S.feed.shift();
    if (!quiet && S.page === "live") { const f = view.querySelector("#feed"); if (f) { const keep = f.scrollHeight - f.scrollTop - f.clientHeight < 80; renderLiveKeep(keep); } }
  }
  function readingPlace(feed) {   // the first line in sight: how far it is from the newest, and where it is on screen
    const rows = feed.querySelectorAll(".msg"); if (!rows.length) return null;
    const top = feed.getBoundingClientRect().top;
    for (let i = 0; i < rows.length; i++) { const r = rows[i].getBoundingClientRect(); if (r.bottom > top) return { fromEnd: rows.length - i, y: r.top }; }
    return null;
  }
  function holdPlace(feed, place) {   // one line was added at the end (and maybe one dropped at the start): keep the read line still
    if (!place) return;
    const rows = feed.querySelectorAll(".msg"), line = rows[rows.length - place.fromEnd - 1];
    if (line) feed.scrollTop += line.getBoundingClientRect().top - place.y;
  }
  function renderLiveKeep(stickToBottom) {  // only the list: the message box keeps its text, caret and focus
    const f = view.querySelector("#feed"); if (!f) return render();
    const place = stickToBottom ? null : readingPlace(f);   // someone reading older lines
    view.classList.add("still");  /* only the new line animates; the others must not replay */
    f.innerHTML = liveFeedHtml(); markLong(f, S.feed); paintDynamic(f);
    S.feed.forEach((x) => { x.fresh = false; });
    if (stickToBottom) toBottom(); else holdPlace(f, place);
  }
  function historyAccepts(line) {   // the classic rule: only saved lines join, and not while a search is shown (it is a snapshot)
    if (!line.saved || S.search) return false;
    return S.match == null || line.match === (S.match === "0" ? "" : S.match);
  }
  async function composed(m) {   // the answer to the message box: say whether it was copied (the program copies it)
    clearTimeout(S.composeTimer);
    if (!m.translation) return setCompose(t("failed"), "red", false);
    const ok = typeof m.copied === "boolean" ? m.copied : await copyText(String(m.translation));
    setCompose(ok ? t("compose_done", { lang: m.tgt || "?", text: m.translation }) : `${t("copy_failed")} ${m.translation}`, ok ? "green" : "red", false);
  }
  function programMessage(m) {   // what the program says on its own; true if it was one of those
    if (typeof m.window_maximized === "boolean") {
      S.meta.window = Object.assign({}, S.meta.window, { maximized: m.window_maximized }); paintWindow();
    } else if (m.compose_result) {
      clearTimeout(S.composeTimer);
      const sent = m.compose_result === "sent";
      setCompose(t(sent ? "compose_sent" : "compose_send_not_sent"), sent ? "green" : "yellow", false);
    } else if (m.update_available) {
      offerUpdate(m.update_available);                 // not awaited: chat lines keep arriving behind the question
    } else if (typeof m.update_progress === "number") {
      updateNote(t("update_downloading", { pct: m.update_progress }));
    } else if (m.update_restarting) {
      updateNote(t("update_restarting"));
    } else if (m.update_failed) {
      S.updateMsg = ""; refreshPanels(); notify(t("update_failed", { err: m.update_failed }));
    } else return false;
    return true;
  }
  function updateNote(text) { S.updateMsg = text; refreshPanels(); toast(text); }
  let polling = false;
  async function pollChat() {
    if (polling) return;          // a slow copy must not let a second poll run beside this one
    polling = true;
    try {
      for (const m of await root.bridge.poll()) {
        if (m && m.composed) { if (m.copy) await composed(m); continue; }
        if (m && programMessage(m)) continue;
        addChat(m);
        if (S.page === "history" && S.historyLoaded) { const line = toLine(m, false, new Date().toTimeString().slice(0, 5)); if (historyAccepts(line)) { const h = scroller(); appendHistory(line, h.scrollHeight - h.scrollTop - h.clientHeight < 120); } }
      }
    } catch (e) {}
    polling = false;
  }
  async function refreshStatus() {   // status only; nothing to redraw while the window is hidden or minimised
    if (typeof document !== "undefined" && document.hidden) return;
    const signing = ((S.status || {}).ai || {}).login === "waiting";
    try { const r = await root.bridge.action("status", {}); if (r && r.status) { S.status = r.status; paintStatus(); } } catch (e) {}
    if (signing && ((S.status || {}).ai || {}).login === "ok") { hideKey(); await refreshState(true); }   // the sign-in saved a key
  }

  async function init() {
    $ = (s) => document.querySelector(s); view = $("#view");
    await root.bridge.ready();
    const st = await root.bridge.getState(); S.cfg = st.cfg; S.status = Object.assign(S.status, st.status); if (st.meta) S.meta = st.meta;
    const q = new URLSearchParams(root.location.search);
    if (q.get("lang")) S.cfg.ui_lang = q.get("lang");
    if (q.get("accent")) S.cfg.accent = q.get("accent");
    if (q.get("density")) S.cfg.density = q.get("density");
    if (!DENSITIES.includes(S.cfg.density)) S.cfg.density = "compact";
    if (root.bridge.isMock() && q.get("framed")) S.meta.window = { custom_titlebar: true, maximized: q.get("framed") === "max" };
    const h = parseHash(root.location.hash); S.page = h.page; S.tab = h.tab;
    if (root.bridge.isMock()) { root.bridge.mockChat().slice(0, 4).forEach((m, i) => addChat({ name: m[0], color: m[1], channel: m[2], text: m[3], translation: m[4], lang: m[5], tgt: "en", time: "21:" + String(10 + i * 2), match: "7771234" }, true)); }
    document.addEventListener("click", onClick); document.addEventListener("input", onInput); document.addEventListener("change", onChange); document.addEventListener("keydown", onKey);
    document.addEventListener("focusin", onFocusIn); document.addEventListener("focusout", onFocusOut);
    document.addEventListener("mousedown", onWindowDown);
    root.addEventListener("hashchange", () => { const x = parseHash(root.location.hash); S.page = x.page; S.tab = x.tab; enter(); });
    S.booting = true; enter(); S.booting = false;
    announceReady();
    setInterval(refreshStatus, 2500);
    document.addEventListener("visibilitychange", () => { if (!document.hidden) refreshStatus(); });
    if (!root.bridge.isMock()) setInterval(pollChat, 700);
    if (root.bridge.isMock()) { let i = 4; setInterval(() => { const m = root.bridge.mockChat()[i++ % 5]; addChat({ name: m[0], color: m[1], channel: m[2], text: m[3], translation: m[4], lang: m[5], tgt: "en", match: "7771234" }); }, 6000); }
  }
  root.ui = { pollChat, onChat: (m) => addChat(m), onStatus: (st) => { S.status = Object.assign(S.status, st); paintStatus(); }, _test: { esc, parseHash, fillPercent, clamp, S, t, SPEC, isOff, settingRow, rowsHtml, renderTab, renderHome, selectOptions, PANELS, onChange, refreshStatus, renderLive } };
  root.ui._test.pollChat = pollChat;
  root.ui._test.history = { toLine, msgHtml, renderHistory, loadHistory, initial, historyAccepts };
  root.ui._test.enter = enter; root.ui._test.ACTIONS = ACTIONS; root.ui._test.disarmQuit = disarmQuit;
  Object.assign(root.ui._test, { scroller, paintWindow, onWindowDown, onClick, programMessage, announceReady, render, openDialog, confirmBox, say, addChat, historyAccepts, appendHistory, onKey, onFocusIn, onFocusOut, onInput, holdFocus, toBottom, setDom: (q, v) => { $ = q; view = v; } });
  if (typeof document !== "undefined" && document.getElementById && document.getElementById("view")) {
    if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init); else init();
  }
})(typeof window !== "undefined" ? window : globalThis);

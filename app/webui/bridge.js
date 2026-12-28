/* The connection to the program. In the app window (pywebview) calls go to the Python object
   `window.pywebview.api`; opened in a plain browser the same calls go to a small in-page mock, so the look
   can be judged without anything installed. Nothing here uses the network. */
(function (root) {
  const SCHEMA = root.SCHEMA || { settings: [] };
  const CL = (root.CLASSIC && root.CLASSIC.en) || {};
  // the same defaults a new user gets (generated from the program's config, see schema.js)
  const MOCK_CFG = Object.assign({}, ...SCHEMA.settings.filter((s) => "default" in s).map((s) => ({ [s.key]: s.default })), {
    ui_lang: "en", api_key: "", ai_model: "", ai_base_url: "", voice_source: "dota2.exe", voice_skip_langs: ["en"],
    translator_engine: "google", dota_folder: "C:\\Program Files (x86)\\Steam\\steamapps\\common\\dota 2 beta",
  });
  const MOCK_META = {
    engines: [["google", CL.engine_google || "Google Translate"], ["gemini", "Google Gemini"], ["claude", "Anthropic Claude"], ["openai", "OpenAI"],
      ["groq", CL.engine_label_groq || "Groq"], ["openrouter", CL.engine_label_openrouter || "OpenRouter"], ["custom", CL.engine_label_custom || "Own server"],
      ["chatgpt", CL.engine_chatgpt_plan || "ChatGPT plan"]].map(([id, label]) => ({ id, label })),
    ai: { gemini: { oauth: false, needs_key: true, has_base_url: false, key_page: true, hint: "gemini-2.5-flash", default_base_url: "" },
      claude: { oauth: false, needs_key: true, has_base_url: false, key_page: true, hint: "", default_base_url: "" },
      openai: { oauth: false, needs_key: true, has_base_url: false, key_page: true, hint: "", default_base_url: "" },
      groq: { oauth: false, needs_key: true, has_base_url: false, key_page: true, hint: "", default_base_url: "" },
      openrouter: { oauth: false, needs_key: true, has_base_url: false, key_page: true, hint: "", default_base_url: "" },
      custom: { oauth: false, needs_key: false, has_base_url: true, key_page: false, hint: CL.engine_hint_custom || "", default_base_url: "" },
      chatgpt: { oauth: true, needs_key: false, has_base_url: false, key_page: true, hint: CL.engine_hint_chatgpt || "", default_base_url: "" } },
    ocr: true, data_dir: "C:\\Users\\you\\AppData\\Roaming\\DotaChatTranslator", art_dir: "",
    window: { custom_titlebar: false, maximized: false },
  };
  const comp = (id, name, ready, text) => ({ id, name, ready, available: true, text });
  const MOCK_STATUS = {
    gsi: true, version: "2.0.5", art: { saved: 128, total: 128, extra: 10, running: false, reason: "" },
    art_text: "Folder: C:\\Users\\you\\AppData\\Roaming\\DotaChatTranslator\\hero_art\n127 of 127 hero pictures saved (+10 of heroes newer than the app's list)\nLast download: OK at 21:14:02.",
    conn: { text: CL.conn_ok || "Receiving the match chat", dot: "green", status: CL.status_connected || "In a match", match: "Match: 7771234" },
    dota_path: "…\\common\\dota 2 beta", stats: { in: 42, out: 3, skipped_local: 11 }, ld: { text: "Ready   ·   Requests saved this session: 11" },
    voice: { text: CL.voice_st_installed || "", color: "muted", ready: true, missing: [], hint: "", nvidia: true, job: { phase: "idle" },
      components: [comp("engine", "Whisper engine", true, "Required · Installed · 120 MB"), comp("cuda", "NVIDIA libraries (for GPU)", false, "Optional · Not installed"),
        comp("turbo", "Turbo model", true, "Required (at least one model) · Installed · 1.62 GB"), comp("small", "Small model", false, "Required (at least one model) · Not installed")] },
    ai: { logged: false, account: CL.ai_not_logged || "Not signed in", login: "idle", text: "" },
    hotkeys: { text: CL.compose_hk_ok || "", ok: true }, sources: [],
    players: [["#3375FF", "blue"], ["#66FFBF", "teal"], ["#BF00BF", "purple"], ["#F3F00B", "yellow"], ["#FF6B00", "orange"],
      ["#FE86C2", "pink"], ["#A1B447", "olive"], ["#65D9F7", "light_blue"], ["#008321", "green"], ["#A46900", "brown"]]
      .map(([color, key], seat) => ({ color, label: CL[key] || key, name: seat === 1 ? "Mirana" : "", muted: false, you: seat === 0 })),
  };
  const CHAT = [
    ["Mirana", "#e9a23b", "all", "Привет всем, удачной игры!", "Hi everyone, have a good game!", "ru"],
    ["Axe", "#5fcf80", "allies", "vamos a pushear mid", "let's push mid", "es"],
    ["Lina", "#4fc3f7", "all", "gg wp", "gg wp", "en"],
    ["Sniper", "#c78bf0", "allies", "Roshan başlıyor, hazır olun", "Roshan is starting, get ready", "tr"],
    ["Pudge", "#f2c94c", "all", "Ko je ovo pustio?", "Who let this one through?", "sr"],
  ];
  const SESSIONS = [{ match: "", label: "2026-12-20 21:10 · Practice / bots (7)" }, { match: "7771234", label: "2026-12-19 21:10 · 7771234 (7)" }];
  function mockHistory(args) {   // a few days of canned lines, enough to judge the spacing, the day headers and the match headers
    const rows = [];
    for (let i = 0; i < 14; i++) {
      const m = CHAT[i % CHAT.length];
      rows.push({ name: m[0], color: m[1], channel: m[2], text: m[3], translation: m[4], lang: m[5], tgt: "en", dir: "in", icon: "", match: i < 7 ? "7771234" : "",
        time: "21:" + String(10 + i * 3).padStart(2, "0"), date: i < 7 ? "2026-12-19" : "2026-12-20" });
    }
    const needle = String((args || {}).search || "").toLowerCase();
    const match = (args || {}).match;
    return rows.filter((r) => (!needle || (r.text + r.translation + r.name).toLowerCase().includes(needle)) && (match == null || r.match === (match === "0" ? "" : match)));
  }
  let mock = { cfg: Object.assign({}, MOCK_CFG), status: JSON.parse(JSON.stringify(MOCK_STATUS)), meta: JSON.parse(JSON.stringify(MOCK_META)) };
  try { const saved = JSON.parse(localStorage.getItem("dct-mock-cfg-2") || "null"); if (saved) Object.assign(mock.cfg, saved); } catch (e) {}
  const api = () => (root.pywebview && root.pywebview.api) || null;
  const bridge = {
    isMock: () => !api(),
    /* Inside the app window the python object arrives only after the page has loaded (pywebview injects it then).
       The launcher opens "index.html#app", so the page knows to wait for it, however long that takes: the sample
       data must never stand in for the program. Opened by double-click it is a plain file and stays on the mock. */
    ready() {
      const loc = root.location || {};
      const inApp = /^#app\b/.test(loc.hash || "") || /^https?:$/.test(loc.protocol || "") || /[?&]app=1\b/.test(loc.search || "");
      if (!inApp || (api() && api().get_state)) return Promise.resolve();
      return new Promise((resolve) => {
        let settled = false;
        const check = () => {
          if (settled) return;
          if (api() && api().get_state) { settled = true; resolve(); } else setTimeout(check, 100);
        };
        root.addEventListener("pywebviewready", check, { once: true });
        setTimeout(check, 100);
      });
    },
    async getState() { const a = api(); return a ? a.get_state() : JSON.parse(JSON.stringify(mock)); },
    async set(key, value) {
      const a = api(); if (a) return a.set(key, value);
      mock.cfg[key] = value;
      try { localStorage.setItem("dct-mock-cfg-2", JSON.stringify(Object.assign({}, mock.cfg, { api_key: "" }))); } catch (e) {}   // never keep something typed as a key
      return { ok: true };
    },
    async action(name, args) {
      const a = api(); if (a) return a.action(name, args || {});
      if (name === "status") return { ok: true, status: JSON.parse(JSON.stringify(mock.status)) };
      if (name === "mute") { mock.status.players[args.seat].muted = !!args.muted; return { ok: true, status: JSON.parse(JSON.stringify(mock.status)) }; }
      if (name === "ai_key_reveal") return mock.cfg.api_key ? { ok: true, key: "demo-key-0000", provider: mock.cfg.translator_engine } : { ok: false };
      if (name === "art_retry") return { result: mock.cfg.download_hero_art ? "started" : "off" };
      if (name === "art_missing") return { n: 3, text: ["axe", "bane", "bloodseeker"].map((h) => "https://cdn.cloudflare.steamstatic.com/apps/dota2/images/dota_react/heroes/" + h + ".png").join("\n") };
      if (name === "art_manual") return { title: CL.art_manual_title || "", text: String(CL.art_manual_body || "").replace("{example}", "…/heroes/axe.png").replace("{folder}", "…\\hero_art") };
      if (name === "send") return { ok: true };
      if (name === "history") return { rows: mockHistory(args) };
      if (name === "history_sessions") return { sessions: SESSIONS };
      if (name === "history_export" || name === "history_clear") return { ok: false, error: "unavailable" };
      if (name === "test_provider") return { ok: true, text: CL.ai_ok ? CL.ai_ok.replace("{model}", "demo").replace("{secs}", "0.4").replace("{sample}", "…").replace("{out}", "…") : "ok" };
      if (name === "voice_sources") return { choices: ["Dota 2 (dota2.exe)", "Discord (Discord.exe)"], default: "dota2.exe" };
      if (name === "quit") return { ok: false };      // a plain browser tab cannot close the program
      return { ok: true };
    },
    async poll() { const a = api(); return a ? a.poll() : []; },
    mockChat() { return CHAT; },
  };
  root.bridge = bridge;
})(typeof window !== "undefined" ? window : globalThis);

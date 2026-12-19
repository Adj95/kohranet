/* KohraNet map client. Reads the nowcast snapshot + bulletin from the API (or local replay files). */
(() => {
  "use strict";
  const API = (window.KOHRANET_API || "").replace(/\/+$/, "");
  const state = { mode: "live", h: 3, lang: "en", tab: "road", snap: null, bulletin: null,
                  events: [], event: null, frame: 0, timer: null };
  const LEVEL_COLORS = { RED: "#e5484d", ORANGE: "#f08c2e", YELLOW: "#e9c63b", GREEN: "#3fb27f", UNKNOWN: "#5b6678" };
  const T = {
    en: { RED: "Dense fog likely", ORANGE: "Dense fog possible", YELLOW: "Fog likely", GREEN: "Clear", UNKNOWN: "No data",
          issued: "Forecast issued", near: "worst near", noLive: "Live feed appears here once the AWS stack is deployed. Try Replay.",
          verifyTitle: "Forecast vs what actually happened", fc: "Forecast", obs: "Observed", noApi: "The Fog Desk needs the deployed API.",
          stale: "Live data is delayed: last update", deskBusy: "The Fog Desk is busy right now. Please try again in a minute.",
          deskDown: "Sorry, the Fog Desk is unavailable right now.",
          score: (h, x) => `Whole night at +${h} h: caught ${x.onsets_caught} of ${x.onsets} fog onsets · ${x.hits} hits · ${x.misses} misses · ${x.false_alarms} false alarms`, aiBy: "current model" },
    hi: { RED: "घना कोहरा संभावित", ORANGE: "घने कोहरे की आशंका", YELLOW: "कोहरा संभावित", GREEN: "साफ़", UNKNOWN: "डेटा नहीं",
          issued: "पूर्वानुमान जारी", near: "सबसे ज़्यादा", noLive: "AWS पर डिप्लॉय होने के बाद लाइव डेटा यहाँ दिखेगा। Replay आज़माएँ।",
          verifyTitle: "पूर्वानुमान बनाम असल में क्या हुआ", fc: "पूर्वानुमान", obs: "दर्ज", noApi: "Fog Desk के लिए डिप्लॉय किया गया API चाहिए।",
          stale: "लाइव डेटा में देरी: आख़िरी अपडेट", deskBusy: "Fog Desk अभी व्यस्त है। एक मिनट बाद फिर कोशिश करें।",
          deskDown: "माफ़ कीजिए, Fog Desk अभी उपलब्ध नहीं है।",
          score: (h, x) => `पूरी रात, +${h} घंटे: ${x.onsets} में से ${x.onsets_caught} बार कोहरा बनने से पहले पकड़ा · ${x.hits} सही · ${x.misses} चूके · ${x.false_alarms} झूठे अलार्म`, aiBy: "मौजूदा मॉडल" },
  };
  // Rule-based Hindi advice, used when the agent has not written text.
  const HI_ACTIONS = {
    road: { RED: "हो सके तो रात और तड़के यात्रा टालें। निकलना ज़रूरी हो तो लो-बीम और फ़ॉग लैंप जलाएँ, दूरी बनाए रखें, ओवरटेक न करें।",
            ORANGE: "धीमे चलें, लो-बीम और फ़ॉग लैंप जलाएँ, आगे की गाड़ी से दूरी बढ़ाएँ।",
            YELLOW: "कहीं-कहीं कोहरा। लो-बीम पर चलें और दृश्यता घटे तो रफ़्तार कम करें।", GREEN: "खास कोहरा अपेक्षित नहीं।" },
    rail: { RED: "कोहरे से ट्रेनें धीमी चलेंगी और देर होगी। स्टेशन जाने से पहले रनिंग स्टेटस देखें।",
            ORANGE: "कोहरे वाले हिस्सों में देरी संभव। यात्रा से पहले रनिंग स्टेटस देखें।",
            YELLOW: "कोहरे से थोड़ी देरी संभव।", GREEN: "खास कोहरा अपेक्षित नहीं।" },
    air:  { RED: "घना कोहरा (200 मीटर से कम) संभावित: केवल CAT-III उड़ानें चल पाएँगी। देरी और डायवर्ज़न की आशंका, एयरलाइन से पुष्टि करें।",
            ORANGE: "लो-विज़िबिलिटी प्रक्रियाएँ संभव। देरी हो सकती है, फ़्लाइट स्टेटस देखें।",
            YELLOW: "दृश्यता कम हो सकती है।", GREEN: "खास कोहरा अपेक्षित नहीं।" },
  };
  const $ = (s) => document.querySelector(s);
  const t = (k) => T[state.lang][k] || k;
  const ist = (iso) => new Date(iso).toLocaleString("en-IN", { timeZone: "Asia/Kolkata", weekday: "short",
    day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", hour12: true }) + " IST";
  const fmtVis = (v) => v == null ? "–" : v >= 1000 ? (v / 1000).toFixed(1) + " km" : Math.round(v) + " m";
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

  // ------------------------------------------------------------- map
  const map = L.map("map", { zoomControl: true, preferCanvas: true }).fitBounds([[22, 73.5], [32.5, 89.5]]);
  // Esri World Dark Gray Base: no API key needed (CARTO basemaps now require one).
  L.tileLayer("https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Dark_Gray_Base/MapServer/tile/{z}/{y}/{x}", {
    attribution: 'Tiles &copy; <a href="https://www.esri.com/">Esri</a> &mdash; Esri, HERE, Garmin, &copy; OpenStreetMap contributors',
    maxZoom: 10 }).addTo(map);
  fetch("india_states.geojson").then((r) => r.json()).then((g) =>
    L.geoJSON(g, { style: { color: "#3a4a66", weight: 1, fill: false }, interactive: false }).addTo(map)).catch(() => {});
  const fogLayer = L.layerGroup().addTo(map);
  const routeLayer = L.layerGroup().addTo(map);
  const stationLayer = L.layerGroup().addTo(map);

  function fogImage(grid, h) {
    const g = grid["h" + h]; if (!g) return null;
    const ny = grid.lats.length, nx = grid.lons.length;
    const cv = document.createElement("canvas"); cv.width = nx; cv.height = ny;
    const ctx = cv.getContext("2d"); const img = ctx.createImageData(nx, ny);
    for (let i = 0; i < ny; i++) for (let j = 0; j < nx; j++) {
      const pf = g.p_fog[i][j], pd = g.p_dense[i][j];
      const o = ((ny - 1 - i) * nx + j) * 4;           // row 0 of the image is the northern edge
      if (pf == null) { img.data[o + 3] = 0; continue; }
      // Fade out towards the edge of station coverage instead of a hard cut-off.
      const dist = grid.nearest_km ? grid.nearest_km[i][j] : 0;
      const edge = Math.min(1, Math.max(0, (grid.max_km - dist) / 100));
      const a = edge * Math.min(0.85, Math.max(0, (pf - 0.15) * 0.75 + (pd || 0) * 0.45));
      img.data[o] = 225; img.data[o + 1] = 232; img.data[o + 2] = 242; img.data[o + 3] = Math.round(a * 255);
    }
    ctx.putImageData(img, 0, 0);
    const dLat = grid.lats[1] - grid.lats[0], dLon = grid.lons[1] - grid.lons[0];
    const bounds = [[grid.lats[0] - dLat / 2, grid.lons[0] - dLon / 2], [grid.lats[ny - 1] + dLat / 2, grid.lons[nx - 1] + dLon / 2]];
    return L.imageOverlay(cv.toDataURL(), bounds, { opacity: 1, className: "fog-overlay" });
  }

  function levelsById(sector) {
    const out = {};
    for (const x of state.bulletin?.sectors?.[sector]?.items || []) out[x.id] = x;
    return out;
  }

  function drawMap() {
    fogLayer.clearLayers(); routeLayer.clearLayers(); stationLayer.clearLayers();
    const s = state.snap; if (!s) return;
    const img = fogImage(s.grid, state.h); if (img) fogLayer.addLayer(img);
    const hk = "h" + state.h;
    for (const [sector, group, dash] of [["road", "roads", null], ["rail", "rail", "6 6"]]) {
      const lv = levelsById(sector);
      for (const [id, c] of Object.entries(s[group] || {})) {
        if (!c.path) continue;
        const level = lv[id]?.levels?.[hk] || "UNKNOWN";
        const r = c[hk] || {};
        L.polyline(c.path, { color: LEVEL_COLORS[level], weight: sector === "road" ? 5 : 3, dashArray: dash, opacity: 0.95 })
          .bindPopup(`<b>${esc(c.name)}</b><br>${esc(t(level))} (+${state.h} h)` +
                     (r.worst_near ? `<br>${t("near")}: ${esc(r.worst_near)}` : "") +
                     (r.min_vis_m != null ? `<br>min visibility ≈ ${fmtVis(r.min_vis_m)}` : ""))
          .addTo(routeLayer);
      }
    }
    const air = levelsById("air");
    for (const st of s.stations) {
      const f = st.forecast[hk]; const level = air[st.icao]?.levels?.[hk] || "UNKNOWN";
      const obs = f.observed_vis_m !== undefined ? `<tr><td>${t("obs")} (+${state.h} h)</td><td>${fmtVis(f.observed_vis_m)}</td></tr>` : "";
      L.circleMarker([st.lat, st.lon], { radius: 8, color: "#0d1420", weight: 2, fillColor: LEVEL_COLORS[level], fillOpacity: 1 })
        .bindTooltip(`${st.icao} ${fmtVis(f.vis_m)}`, { permanent: true, direction: "right", className: "stn-label", offset: [8, 0] })
        .bindPopup(`<b>${esc(st.name)}</b> (${st.icao})<table>
           <tr><td>Now</td><td>${fmtVis(st.obs_vis_m)} · ${st.obs_temp_c ?? "–"}°C · RH ${st.obs_rh ?? "–"}%</td></tr>
           <tr><td>${t("fc")} +${state.h} h</td><td>${fmtVis(f.vis_m)}</td></tr>
           <tr><td>P(fog &lt;1 km)</td><td>${Math.round(f.p_fog * 100)}%</td></tr>
           <tr><td>P(dense &lt;200 m)</td><td>${Math.round(f.p_dense * 100)}%</td></tr>${obs}</table>`)
        .addTo(stationLayer);
    }
  }

  // ------------------------------------------------------------- side panel
  function drawPanel() {
    const s = state.snap;
    const ageH = s ? (Date.now() - new Date(s.issued_at).getTime()) / 3.6e6 : 0;
    const stale = s && state.mode === "live" && ageH > 3;
    $("#issued").textContent = s ? (stale ? `⚠ ${t("stale")} ${ist(s.issued_at)}` : `${t("issued")}: ${ist(s.issued_at)}`) : t("noLive");
    $("#issued").classList.toggle("stale", !!stale);
    const mdl = state.bulletin?.model;
    $("#aiModel").textContent = mdl ? `(${t("aiBy")}: ${mdl.split(":").slice(1).join(":")})` : "";
    document.querySelectorAll("#legend b[data-k]").forEach((b) => { b.textContent = t(b.dataset.k); });
    const sec = state.bulletin?.sectors?.[state.tab];
    const box = $("#bulletin"); box.innerHTML = "";
    if (!sec) return;
    const summary = state.lang === "hi" ? sec.summary_hi : sec.summary_en;
    if (summary) box.insertAdjacentHTML("beforeend", `<p class="summary">${esc(summary)}</p>`);
    for (const x of sec.items) {
      const head = state.lang === "hi" ? x.headline_hi : x.headline_en;
      const action = state.lang === "hi" ? (HI_ACTIONS[state.tab][x.level] || "") : x.action;
      const hz = Object.entries(x.levels || {}).map(([k, v]) => `<span><i class="lv ${v}"></i>${k.replace("h", "+")}h</span>`).join("");
      const el = document.createElement("div");
      el.className = `card ${x.level}`;
      el.innerHTML = `<div class="top"><span class="name">${esc(x.name)}</span><span class="pill">${esc(t(x.level))}</span></div>
        <div class="hz">${hz}${x.worst_near ? `<span>· ${t("near")}: ${esc(x.worst_near)}</span>` : ""}</div>
        ${head ? `<div class="text">${esc(head)}</div>` : ""}<div class="act">${esc(action)}</div>`;
      el.onclick = () => focusItem(state.tab, x.id);
      box.appendChild(el);
    }
    drawVerify();
  }

  function focusItem(sector, id) {
    const s = state.snap; if (!s) return;
    if (sector === "air") { const st = s.stations.find((x) => x.icao === id); if (st) map.setView([st.lat, st.lon], 8); return; }
    const c = s[sector === "road" ? "roads" : "rail"][id]; if (c?.path) map.fitBounds(c.path, { padding: [40, 40] });
  }

  function drawScore() {
    const el = $("#eventScore"); if (!el) return;
    const sc = state.mode === "replay" && state.event?.score?.["h" + state.h];
    el.textContent = sc ? T[state.lang].score(state.h, sc) : "";
  }

  function drawVerify() {
    drawScore();
    const v = $("#verify");
    if (state.mode !== "replay" || !state.snap) { v.hidden = true; return; }
    const hk = "h" + state.h; let rows = "", n = 0, ok = 0;
    for (const st of state.snap.stations) {
      const f = st.forecast[hk]; if (f.observed_vis_m == null) continue;
      const fogF = f.is_fog, fogO = f.observed_vis_m < 1000, good = fogF === fogO; n++; ok += good;
      rows += `<tr><td>${st.icao}</td><td>${fogF ? "🌫️ fog" : "clear"} (${fmtVis(f.vis_m)})</td>
               <td>${fogO ? "🌫️ fog" : "clear"} (${fmtVis(f.observed_vis_m)})</td><td class="${good ? "ok" : "bad"}">${good ? "✓" : "✗"}</td></tr>`;
    }
    if (!n) { v.hidden = true; return; }
    v.hidden = false;
    v.innerHTML = `<h3>${t("verifyTitle")} (+${state.h} h): ${ok}/${n} ✓</h3>
      <table><tr><th></th><th>${t("fc")}</th><th>${t("obs")}</th><th></th></tr>${rows}</table>`;
  }

  // ------------------------------------------------------------- data
  async function getJSON(url, opts) {
    const r = await fetch(url, opts); if (!r.ok) throw new Error(`${r.status} ${url}`); return r.json();
  }
  async function loadLive() {
    try {
      if (!API) throw new Error("no api");
      [state.snap, state.bulletin] = await Promise.all([getJSON(`${API}/snapshot`), getJSON(`${API}/bulletin`)]);
    } catch (e) { state.snap = null; state.bulletin = null; }
    render();
  }
  async function loadFrame() {
    const ev = state.event, f = ev.frames[state.frame];
    const q = `replay=${encodeURIComponent(ev.id)}&t=${encodeURIComponent(f)}`;
    [state.snap, state.bulletin] = API
      ? await Promise.all([getJSON(`${API}/snapshot?${q}`), getJSON(`${API}/bulletin?${q}`)])
      : await Promise.all([getJSON(`replay/${ev.id}/${f}.json`), getJSON(`replay/${ev.id}/bulletin_${f}.json`)]);
    $("#frameTime").textContent = ist(state.snap.issued_at);
    render();
  }
  async function loadEvents() {
    const idx = API ? await getJSON(`${API}/replays`) : await getJSON("replay/index.json");
    state.events = idx.events || [];
    $("#event").innerHTML = state.events.map((e, i) => `<option value="${i}">${esc(e.title)}</option>`).join("");
    state.event = state.events[0];
    $("#slider").max = state.event ? state.event.frames.length - 1 : 0;
  }
  function render() { drawMap(); drawPanel(); }

  // ------------------------------------------------------------- controls
  function seg(sel, attr, cb) {
    document.querySelectorAll(`${sel} button`).forEach((b) => b.addEventListener("click", () => {
      document.querySelectorAll(`${sel} button`).forEach((x) => x.classList.toggle("on", x === b));
      cb(b.dataset[attr]);
    }));
  }
  seg("#horizon", "h", (v) => { state.h = +v; render(); });
  seg("#lang", "lang", (v) => { state.lang = v; render(); });
  seg("#tabs", "tab", (v) => { state.tab = v; drawPanel(); });
  seg("#mode", "mode", async (v) => {
    state.mode = v; stop(); document.body.classList.toggle("replay", v === "replay");
    $("#replaybar").hidden = v !== "replay";
    if (v === "replay") { if (!state.events.length) await loadEvents(); state.frame = +$("#slider").value; await loadFrame(); }
    else await loadLive();
  });
  $("#event").addEventListener("change", async (e) => {
    state.event = state.events[+e.target.value]; state.frame = 0;
    $("#slider").max = state.event.frames.length - 1; $("#slider").value = 0; await loadFrame();
  });
  $("#slider").addEventListener("input", async (e) => { state.frame = +e.target.value; await loadFrame(); });
  function stop() { clearInterval(state.timer); state.timer = null; $("#play").textContent = "▶"; }
  $("#play").addEventListener("click", () => {
    if (state.timer) return stop();
    $("#play").textContent = "⏸";
    state.timer = setInterval(async () => {
      if (state.frame >= state.event.frames.length - 1) return stop();
      state.frame++; $("#slider").value = state.frame; await loadFrame();
    }, 1200);
  });
  // Minimal, safe rendering of the agent's Markdown: escape first, then **bold** and "- " / "* " bullets.
  const mdLite = (txt) => esc(txt).replace(/\*\*(.+?)\*\*/g, "<b>$1</b>").replace(/^\s*[-*] /gm, "• ");
  $("#askForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const btn = $("#askForm button");
    const q = $("#question").value.trim(); if (!q) { $("#question").focus(); return; }
    const out = $("#answer");
    if (!API) { out.textContent = t("noApi"); return; }
    if (btn.disabled) return;  // one question at a time
    btn.disabled = true; out.textContent = "…";
    const body = { question: q };
    if (state.mode === "replay") Object.assign(body, { replay: state.event.id, t: state.event.frames[state.frame] });
    const ctl = new AbortController(); const timer = setTimeout(() => ctl.abort(), 90000);
    try {
      const r = await fetch(`${API}/ask`, { method: "POST", headers: { "content-type": "application/json" },
                                            body: JSON.stringify(body), signal: ctl.signal });
      const data = await r.json().catch(() => ({}));
      if (r.ok && data.answer) out.innerHTML = mdLite(data.answer);
      else out.textContent = r.status === 503 || r.status === 429 ? t("deskBusy") : (data.error || t("deskDown"));
    } catch (err) { out.textContent = err.name === "AbortError" ? t("deskBusy") : t("deskDown"); }
    finally { clearTimeout(timer); btn.disabled = false; }
  });

  window.kohranet = { state, render };  // for debugging and tests
  loadLive();
})();

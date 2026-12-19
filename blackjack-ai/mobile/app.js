/* Blackjack AI — dashboard móvil (PWA). Todas las cifras vienen de la API: nada inventado. */
(function () {
  "use strict";
  const $ = (s, r = document) => r.querySelector(s);
  const view = $("#view");
  const RANKS = ["A", "2", "3", "4", "5", "6", "7", "8", "9", "10", "J", "Q", "K"];
  const SUITS = { S: "♠", H: "♥", D: "♦", C: "♣" };
  const store = {
    get(k, d) { try { const v = localStorage.getItem("bjai." + k); return v == null ? d : JSON.parse(v); } catch { return d; } },
    set(k, v) { localStorage.setItem("bjai." + k, JSON.stringify(v)); },
  };
  const DEFAULT_RULES = { num_decks: 6, dealer_hits_soft_17: false, double_after_split: true, double_on: "any",
    max_split_hands: 4, resplit_aces: false, hit_split_aces: false, split_by_value: true, surrender: "late",
    blackjack_payout: 1.5, dealer_peeks: true, insurance_allowed: true, shuffle_method: "shoe",
    penetration: 0.75, burn_cards: 1, name: "Mesa personalizada" };
  const S = {
    mode: store.get("mode", "live"),
    rules: store.get("rules", DEFAULT_RULES),
    liveId: store.get("liveId", null),
    role: "player", handIndex: 0, suit: "S",
    manual: { player: [], upcard: null, seen: [], target: "player" },
    lastSim: store.get("lastSim", null),
  };

  // ------------------------------------------------------------------ utilidades
  async function api(path, opts = {}) {
    const res = await fetch(path, {
      method: opts.method || (opts.body ? "POST" : "GET"),
      headers: opts.body && !(opts.body instanceof FormData) ? { "Content-Type": "application/json" } : {},
      body: opts.body ? (opts.body instanceof FormData ? opts.body : JSON.stringify(opts.body)) : undefined,
    });
    const txt = await res.text();
    let data; try { data = JSON.parse(txt); } catch { data = txt; }
    if (!res.ok) throw new Error((data && data.detail) ? (typeof data.detail === "string" ? data.detail : JSON.stringify(data.detail)) : res.statusText);
    return data;
  }
  function toast(msg, err) {
    const t = $("#toast"); t.textContent = msg; t.className = "toast" + (err ? " err" : ""); t.style.display = "block";
    clearTimeout(toast._t); toast._t = setTimeout(() => (t.style.display = "none"), 3500);
  }
  const esc = s => String(s ?? "").replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  const pct = (v, d = 3) => v == null || isNaN(v) ? "—" : (v * 100).toFixed(d) + "%";
  const num = (v, d = 4) => v == null || isNaN(v) ? "—" : (+v).toFixed(d);
  const signed = (v, d = 4) => v == null || isNaN(v) ? "—" : (v >= 0 ? "+" : "") + (+v).toFixed(d);
  const money = v => v == null ? "—" : (+v).toLocaleString("es-ES", { maximumFractionDigits: 2 });
  const stat = (k, v, s = "") => `<div class="stat"><div class="k">${k}</div><div class="v">${v}</div>${s ? `<div class="s">${s}</div>` : ""}</div>`;
  const ACT = { hit: "PEDIR", stand: "PLANTARSE", double: "DOBLAR", split: "DIVIDIR", surrender: "RENDIRSE" };
  function cardChip(lab) {
    if (!lab) return "";
    const suit = /[SHDC]$/.test(lab) && lab.length > 1 ? lab.slice(-1) : null;
    const rank = suit ? lab.slice(0, -1) : lab;
    return `<span class="card ${suit === "H" || suit === "D" ? "red" : ""}">${esc(rank)}${suit ? SUITS[suit] : ""}</span>`;
  }
  const hiddenChip = () => `<span class="card hidden">??</span>`;
  function clsBadge(c) {
    const icon = { FAVORABLE: "▲", DESFAVORABLE: "▼", NEUTRAL: "■" }[c] || "?";
    const k = c === "INFORMACIÓN INSUFICIENTE" ? "INSUF" : c;
    return `<span class="cls ${k}">${icon} ${esc(c)}</span>`;
  }
  function setRules(r) { S.rules = r; store.set("rules", r); renderHeader(); }
  function setMode(m) { S.mode = m; store.set("mode", m); renderHeader(); }

  async function renderHeader() {
    $("#mode-badge").textContent = S.mode === "rng" ? "RNG" : "LIVE";
    const r = S.rules;
    $("#rules-line").textContent = `${r.name} · ${r.num_decks}B · ${r.dealer_hits_soft_17 ? "H17" : "S17"} · ${r.double_after_split ? "DAS" : "NDAS"} · rend:${r.surrender} · BJ ${r.blackjack_payout === 1.5 ? "3:2" : r.blackjack_payout === 1.2 ? "6:5" : r.blackjack_payout} · ${r.dealer_peeks ? "peek" : "ENHC"} · ${r.shuffle_method}`;
  }
  async function checkHealth() {
    try { await api("/api/health"); $("#health").className = "dot ok"; }
    catch { $("#health").className = "dot bad"; }
  }

  // ------------------------------------------------------------------ pantallas
  const screens = {};

  screens.inicio = async () => {
    view.innerHTML = `<h2>Terminal de análisis</h2>
      <div class="panel"><h3>Estado del motor</h3><div id="mods" class="muted">Cargando…</div></div>
      <div class="panel"><h3>Actividad registrada</h3><div id="st" class="grid"></div></div>
      <div class="panel"><h3>Acciones rápidas</h3><div class="row">
        <button onclick="location.hash='#decision'">Decisión</button>
        <button onclick="location.hash='#conteo'">Conteo en vivo</button>
        <button onclick="location.hash='#simulaciones'">Simular</button>
        <button onclick="location.hash='#agente'">Agente</button></div></div>
      <div class="notice">Herramienta de estudio matemático. Funciona con su propio simulador y con datos introducidos manualmente.
      No se conecta a casinos ni realiza apuestas. Ninguna estrategia garantiza ganancias: todos los resultados llevan incertidumbre estadística.</div>`;
    try {
      const h = await api("/api/health");
      $("#mods").innerHTML = `<table>${Object.entries(h.modules).map(([k, v]) =>
        `<tr><td>${esc(k)}</td><td>${v === "ok" || v === "sqlite" ? "✓ " : ""}${esc(v)}</td></tr>`).join("")}</table>
        <p class="small muted">v${esc(h.version)} · ${h.cpus} CPU · ${esc(h.safety)}</p>`;
      const s = await api("/api/stats");
      $("#st").innerHTML = stat("Simulaciones", s.simulations) + stat("Manos simuladas", s.simulated_hands.toLocaleString("es-ES")) +
        stat("Sesiones agente", s.agent_sessions) + stat("Sesiones en vivo", s.live_sessions) + stat("Decisiones", s.decisions);
    } catch (e) { $("#mods").textContent = "No se puede contactar con la API: " + e.message; }
  };

  screens.modalidad = async () => {
    view.innerHTML = `<h2>Modalidad</h2>
      <div class="choice">
        <button id="m-rng" class="${S.mode === "rng" ? "sel" : ""}"><b>RNG</b>Blackjack digital: cartas generadas por un sistema aleatorio. Normalmente se rebaraja cada ronda → el conteo no aplica.</button>
        <button id="m-live" class="${S.mode === "live" ? "sel" : ""}"><b>LIVE</b>Crupier real con zapato físico. El conteo Hi-Lo aplica si sigues el zapato desde el barajado.</button>
      </div>
      <div class="panel" style="margin-top:12px" id="mode-info"></div>`;
    const info = () => $("#mode-info").innerHTML = S.mode === "rng"
      ? `<h3>RNG</h3><p class="muted">Las cartas de rondas anteriores no cambian las probabilidades si el RNG es independiente. La única palanca es elegir reglas con menor ventaja de la casa y jugar la estrategia óptima. Usa <a href="#analisis">Análisis</a> para la ventaja de la casa y el efecto de cada regla.</p>`
      : `<h3>LIVE</h3><p class="muted">Registra en <a href="#conteo">Conteo</a> cada carta visible. La carta oculta del crupier se cuenta como desconocida hasta que se revela; al barajar, pulsa «Zapato nuevo».</p>`;
    info();
    $("#m-rng").onclick = async () => {
      setMode("rng");
      if (S.rules.shuffle_method === "shoe") {
        const p = await api("/api/presets"); setRules({ ...p.rng_online, name: p.rng_online.name });
        toast("Modo RNG: cargada mesa RNG con rebarajado por ronda (edítala en Mesa)");
      }
      screens.modalidad();
    };
    $("#m-live").onclick = () => {
      setMode("live");
      if (S.rules.shuffle_method !== "shoe") setRules({ ...S.rules, shuffle_method: "shoe" });
      screens.modalidad();
    };
  };

  screens.mesa = async () => {
    const r = S.rules;
    const sel = (id, opts, val) => `<select id="${id}">${opts.map(([v, t]) => `<option value="${v}" ${String(v) === String(val) ? "selected" : ""}>${t}</option>`).join("")}</select>`;
    view.innerHTML = `<h2>Configuración de mesa</h2>
      <div class="panel"><label>Plantilla</label><select id="preset"><option value="">— elegir —</option></select>
      <label>Nombre</label><input id="name" value="${esc(r.name)}">
      <div class="grid2">
        <div><label>Barajas</label>${sel("num_decks", [[1, 1], [2, 2], [4, 4], [6, 6], [8, 8]], r.num_decks)}
        <label>Crupier con soft 17</label>${sel("dealer_hits_soft_17", [["false", "Se planta (S17)"], ["true", "Pide (H17)"]], r.dealer_hits_soft_17)}
        <label>Doblar tras dividir</label>${sel("double_after_split", [["true", "Sí (DAS)"], ["false", "No"]], r.double_after_split)}
        <label>Doblar con</label>${sel("double_on", [["any", "Cualquier total"], ["9-11", "9 a 11"], ["10-11", "10 y 11"]], r.double_on)}
        <label>Máx. manos tras dividir</label>${sel("max_split_hands", [[2, 2], [3, 3], [4, 4]], r.max_split_hands)}
        <label>Re-dividir ases</label>${sel("resplit_aces", [["false", "No"], ["true", "Sí"]], r.resplit_aces)}
        <label>Pedir con ases divididos</label>${sel("hit_split_aces", [["false", "No (1 carta)"], ["true", "Sí"]], r.hit_split_aces)}</div>
        <div><label>Rendición</label>${sel("surrender", [["none", "No"], ["late", "Tardía"], ["early", "Temprana"]], r.surrender)}
        <label>Pago de Blackjack</label>${sel("blackjack_payout", [[1.5, "3:2"], [1.2, "6:5"], [1, "1:1"]], r.blackjack_payout)}
        <label>Carta oculta</label>${sel("dealer_peeks", [["true", "Peek (americano)"], ["false", "ENHC (europeo)"]], r.dealer_peeks)}
        <label>Dividir J+K (mismo valor)</label>${sel("split_by_value", [["true", "Sí"], ["false", "Solo mismo rango"]], r.split_by_value)}
        <label>Barajado</label>${sel("shuffle_method", [["shoe", "Zapato con penetración"], ["csm", "Barajado continuo (CSM)"], ["rng_per_round", "RNG / rebarajado por ronda"]], r.shuffle_method)}
        <label>Penetración (zapato)</label><input id="penetration" type="number" min="0.2" max="0.95" step="0.05" value="${r.penetration}">
        <label>Cartas quemadas</label><input id="burn_cards" type="number" min="0" max="5" value="${r.burn_cards}"></div>
      </div>
      <div class="row" style="margin-top:12px"><button class="primary" id="apply">Aplicar y calcular</button><button id="save">Guardar mesa</button></div></div>
      <div class="panel" id="he"><h3>Ventaja de la casa</h3><p class="muted">Pulsa «Aplicar» para calcularla.</p></div>`;
    const presets = await api("/api/presets");
    const ps = $("#preset");
    Object.entries(presets).forEach(([k, p]) => ps.insertAdjacentHTML("beforeend", `<option value="${k}">${esc(p.name)}</option>`));
    ps.onchange = () => { if (ps.value) { const p = { ...presets[ps.value] }; delete p.description; setRules(p); screens.mesa(); } };
    const read = () => {
      const g = id => $("#" + id).value;
      return { ...S.rules, name: g("name"), num_decks: +g("num_decks"), dealer_hits_soft_17: g("dealer_hits_soft_17") === "true",
        double_after_split: g("double_after_split") === "true", double_on: g("double_on"), max_split_hands: +g("max_split_hands"),
        resplit_aces: g("resplit_aces") === "true", hit_split_aces: g("hit_split_aces") === "true", surrender: g("surrender"),
        blackjack_payout: +g("blackjack_payout"), dealer_peeks: g("dealer_peeks") === "true", split_by_value: g("split_by_value") === "true",
        shuffle_method: g("shuffle_method"), penetration: +g("penetration"), burn_cards: +g("burn_cards") };
    };
    $("#apply").onclick = async () => {
      try {
        const nr = read(); const v = await api("/api/rules/validate", { body: nr }); setRules(nr);
        $("#he").innerHTML = `<h3>Ventaja de la casa</h3><div class="grid">${stat("Casa", pct(v.house_edge), "con estrategia óptima")}
          ${stat("EV jugador", signed(-v.house_edge * 100, 3) + "%", "por mano")}
          ${stat("Conteo", v.counting_applicable ? "Aplicable" : "No aplica", v.counting_applicable ? "zapato persistente" : "rebarajado continuo")}</div>
          <p class="small muted">${esc(v.description)}. Análisis combinatorio (validado con simulación).</p>`;
      } catch (e) { toast(e.message, true); }
    };
    $("#save").onclick = async () => {
      try { const nr = read(); setRules(nr); const t = await api("/api/tables", { body: { name: nr.name, mode: S.mode, rules: nr } }); toast(`Mesa guardada (#${t.id})`); }
      catch (e) { toast(e.message, true); }
    };
  };

  screens.analisis = async () => {
    view.innerHTML = `<h2>Análisis de partida · ${S.mode === "rng" ? "RNG" : "LIVE"}</h2><div id="an">Calculando…</div>`;
    try {
      const a = await api("/api/rng/analyze", { body: S.rules });
      let live = "";
      if (S.mode === "live" && S.liveId) {
        try {
          const [st, adv] = await Promise.all([api(`/api/live/sessions/${S.liveId}`), api(`/api/live/sessions/${S.liveId}/advantage`)]);
          live = `<div class="panel"><h3>Mesa en vivo — ronda actual</h3>${roundHtml(st.current_round)}
            <div class="grid" style="margin-top:8px">${stat("TC", num(adv.true_count, 2))}
            ${stat("EV composición", adv.composition_ev == null ? "—" : signed(adv.composition_ev * 100, 3) + "%", "próxima ronda")}
            ${stat("EV aprox. Hi-Lo", signed(adv.hilo_approx_ev * 100, 3) + "%", "~0,5%/TC")}
            ${stat("EV base reglas", signed(adv.base_ev * 100, 3) + "%")}</div>
            <p class="small muted">${esc(adv.composition_note)}</p></div>`;
        } catch (e) { live = ""; }
      }
      const RULE_ES = { num_decks: "Barajas", surrender: "Rendición", resplit_aces: "Re-dividir ases", dealer_peeks: "Peek del crupier",
        double_after_split: "Doblar tras dividir", double_on: "Doblar con", dealer_hits_soft_17: "Crupier pide soft 17", blackjack_payout: "Pago BJ" };
      const effects = a.rule_effects.map(e => `<tr><td>${esc(RULE_ES[e.rule] || e.rule)}</td><td class="mono">${esc(e.from)} → ${esc(e.to)}</td>
        <td class="num">${pct(e.house_edge)}</td><td class="num">${signed(e.delta * 100, 3)}%</td></tr>`).join("");
      $("#an").innerHTML = live + `<div class="panel"><h3>Reglas y ventaja de la casa</h3>
          <div class="grid">${stat("Ventaja casa", pct(a.house_edge))}${stat("EV jugador/mano", signed(a.player_ev_per_hand * 100, 3) + "%")}
          ${stat("Barajado", esc(a.shuffle_model.name))}${stat("Conteo", a.shuffle_model.counting_applicable ? "Aplicable" : "No aplica")}</div>
          <p class="small muted">${esc(a.shuffle_model.explanation)}</p><p class="small muted">${esc(a.independence_statement)}</p>
          <p class="small muted">Método: ${esc(a.method)}</p></div>
        <div class="panel"><h3>Efecto calculado de cada regla</h3><div class="scroll"><table><tr><th>Regla</th><th>Cambio</th><th class="num">Casa</th><th class="num">Δ</th></tr>${effects}</table></div>
          <p class="small muted">Δ negativo = mejor para el jugador.</p></div>
        <div class="panel"><h3>Estrategia básica calculada</h3>${strategyGrid(a.basic_strategy)}</div>
        ${S.mode === "rng" ? shuffleTestPanel() : ""}`;
      if (S.mode === "rng") bindShuffleTest();
    } catch (e) { $("#an").innerHTML = `<div class="notice">${esc(e.message)}</div>`; }
  };
  function shuffleTestPanel() {
    return `<div class="panel"><h3>Prueba de barajado (datos observados)</h3>
      <p class="small muted">Pega cartas CONSECUTIVAS observadas (p.ej. <span class="mono">AS 10H 5D 7C …</span>). Es una prueba estadística, no una predicción.</p>
      <textarea id="seq" rows="3" style="width:100%;background:var(--surface-2);color:var(--text-primary);border:1px solid var(--border);border-radius:8px"></textarea>
      <button id="seq-go" style="margin-top:6px">Analizar secuencia</button><div id="seq-out"></div></div>`;
  }
  function bindShuffleTest() {
    $("#seq-go").onclick = async () => {
      const cards = $("#seq").value.trim().split(/[\s,;]+/).filter(Boolean);
      try {
        const r = await api("/api/rng/shuffle-test", { body: { cards, num_decks: S.rules.num_decks } });
        $("#seq-out").innerHTML = `<p><b>${esc(r.verdict)}</b> · ${r.cards} cartas</p><p class="small muted">${esc(r.explanation)}</p>` +
          (r.chi2 != null ? `<p class="small mono">χ²=${num(r.chi2, 2)} (p=${num(r.chi2_p_value, 3)}) · corr=${num(r.count_next_card_correlation, 4)} (p=${num(r.correlation_p_one_sided, 3)})</p>` : "");
      } catch (e) { toast(e.message, true); }
    };
  }
  function strategyGrid(g) {
    const head = `<tr><th></th>${g.upcards.map(u => `<th>${u}</th>`).join("")}</tr>`;
    const block = (title, rows) => `<tr><th colspan="11" style="text-align:left">${title}</th></tr>` +
      Object.entries(rows).map(([k, v]) => `<tr><th>${k}</th>${v.map(c => `<td class="${c}">${c}</td>`).join("")}</tr>`).join("");
    return `<div class="scroll"><table class="strat">${head}${block("Duras", g.hard)}${block("Blandas", g.soft)}${block("Parejas", g.pairs)}</table></div>
      <p class="small muted">H pedir · S plantarse · Dh doblar/si no pedir · Ds doblar/si no plantarse · P dividir · Rh rendirse/si no pedir. Generada por cálculo de EV para estas reglas.</p>`;
  }
  function roundHtml(r) {
    if (!r) return `<p class="muted">Sin ronda en curso.</p>`;
    const hands = r.player_hands.map((h, i) => `<div class="row" style="margin:4px 0"><span class="muted small" style="flex:0 0 70px">Mano ${i + 1}</span>
      <div class="cards">${h.cards.map(cardChip).join("") || '<span class="muted small">—</span>'}</div><span class="mono small" style="flex:0 0 auto">${h.cards.length ? (h.soft ? "blanda " : "") + h.total : ""}</span></div>`).join("");
    return `<div class="row"><span class="muted small" style="flex:0 0 70px">Crupier</span><div class="cards">${r.dealer_cards.map(cardChip).join("")}${r.hole_pending ? hiddenChip() : ""}</div></div>
      ${hands}${r.other_cards.length ? `<div class="row"><span class="muted small" style="flex:0 0 70px">Otros</span><div class="cards">${r.other_cards.map(cardChip).join("")}</div></div>` : ""}
      <p class="small muted">Ronda ${r.number}${r.closed ? " (cerrada)" : ""}</p>`;
  }

  // ------------------------------------------------------------------ conteo en vivo
  async function ensureLive() {
    if (S.liveId) { try { return await api(`/api/live/sessions/${S.liveId}`); } catch { S.liveId = null; } }
    const r = await api("/api/live/sessions", { body: { name: S.rules.name, rules: S.rules } });
    S.liveId = r.id; store.set("liveId", r.id); return r.state;
  }
  screens.conteo = async () => {
    if (S.mode === "rng" || S.rules.shuffle_method !== "shoe") {
      view.innerHTML = `<h2>Conteo de cartas</h2><div class="notice">Con la mesa actual (${esc(S.rules.shuffle_method)}) el zapato se rebaraja continuamente:
        el conteo Hi-Lo no aporta información. Cambia a modalidad LIVE con barajado «Zapato» en <a href="#mesa">Mesa</a>.</div>`;
      return;
    }
    let st;
    try { st = await ensureLive(); } catch (e) { view.innerHTML = `<div class="notice">${esc(e.message)}</div>`; return; }
    const roles = [["player", "Jugador"], ["dealer_up", "Crupier visible"], ["dealer", "Crupier (robo)"], ["hole_hidden", "Oculta (boca abajo)"],
      ["hole_revealed", "Revelar oculta"], ["other", "Otros jugadores"], ["burn_unknown", "Quemada oculta"], ["burn_visible", "Quemada visible"]];
    view.innerHTML = `<h2>Conteo Hi-Lo · sesión #${S.liveId}</h2>
      <div class="panel"><div class="grid" id="cnt"></div></div>
      <div class="panel"><h3>Ronda</h3><div id="rnd"></div>
        <div class="row" style="margin-top:8px"><button id="r-new">Nueva ronda</button><button id="r-split">Dividir mano</button>
        <button id="r-rec" class="primary">Recomendar</button></div></div>
      <div class="panel"><h3>Registrar carta</h3>
        <div class="roles" id="roles">${roles.map(([k, t]) => `<button data-role="${k}" class="${S.role === k ? "sel" : ""}">${t}</button>`).join("")}</div>
        <div class="row" style="margin:8px 0"><label style="flex:0 0 auto;margin:0">Mano</label>
          <select id="hi" style="flex:0 0 80px">${[0, 1, 2, 3].map(i => `<option value="${i}" ${S.handIndex === i ? "selected" : ""}>${i + 1}</option>`).join("")}</select>
          <label style="flex:0 0 auto;margin:0">Palo</label>
          <select id="suit" style="flex:0 0 90px">${Object.entries(SUITS).map(([k, s]) => `<option value="${k}" ${S.suit === k ? "selected" : ""}>${s}</option>`).join("")}</select></div>
        <div class="keypad" id="kp">${RANKS.map(r => `<button data-r="${r}">${r}</button>`).join("")}<button data-unknown="1" title="Carta boca abajo">?</button></div>
        <div class="row" style="margin-top:8px"><button id="undo">Deshacer</button><button id="endr">Cerrar ronda</button><button class="danger" id="shoe">Zapato nuevo</button></div>
        <p class="small muted">«?» registra una carta boca abajo (oculta o quemada) sin revelar su valor: no cambia el Running Count, sí las barajas restantes.</p></div>
      <div class="panel"><h3>Cámara (experimental)</h3>
        <p class="small muted">Toma una foto de la mesa. El reconocimiento es experimental: confirma o corrige cada carta antes de registrarla.</p>
        <input type="file" accept="image/*" capture="environment" id="cam"><div id="cam-out"></div></div>
      <div class="panel"><h3>Composición vista</h3><div id="comp"></div></div>`;
    const draw = s => {
      const c = s.counter;
      $("#cnt").innerHTML = stat("Running Count", (c.running_count > 0 ? "+" : "") + c.running_count) + stat("True Count", signed(c.true_count, 2)) +
        stat("Barajas restantes", num(c.decks_remaining, 2), `${c.cards_remaining} cartas`) + stat("Cartas vistas", c.cards_seen, `${c.unknown_cards} desconocidas`) +
        stat("Penetración", pct(c.penetration, 1)) + stat("Zapato", "#" + c.shoe_id, s.tracked_from_start ? "seguido desde el inicio" : "NO seguido desde el inicio");
      $("#rnd").innerHTML = roundHtml(s.current_round);
      const lab = Object.keys(c.seen_by_value);
      $("#comp").innerHTML = `<div class="scroll"><table><tr><th>Valor</th>${lab.map(l => `<th class="num">${l}</th>`).join("")}</tr>
        <tr><td>Vistas</td>${lab.map(l => `<td class="num">${c.seen_by_value[l]}</td>`).join("")}</tr>
        <tr><td>No vistas</td>${lab.map(l => `<td class="num">${c.unseen_by_value[l]}</td>`).join("")}</tr></table></div>`;
    };
    draw(st);
    const call = async (path, body) => { try { const s = await api(`/api/live/sessions/${S.liveId}${path}`, { body: body || {} }); draw(s); return s; } catch (e) { toast(e.message, true); } };
    $("#roles").onclick = e => { const b = e.target.closest("button"); if (!b) return; S.role = b.dataset.role;
      [...$("#roles").children].forEach(x => x.classList.toggle("sel", x === b)); };
    $("#hi").onchange = e => (S.handIndex = +e.target.value);
    $("#suit").onchange = e => (S.suit = e.target.value);
    $("#kp").onclick = async e => {
      const b = e.target.closest("button"); if (!b) return;
      if (b.dataset.unknown) {
        const role = S.role === "hole_hidden" || S.role === "dealer_up" || S.role === "dealer" ? "hole_hidden" : "burn_unknown";
        await call("/cards", { role }); return;
      }
      if (S.role === "hole_hidden" || S.role === "burn_unknown") { await call("/cards", { role: S.role }); return; }
      const s = await call("/cards", { card: b.dataset.r + S.suit, role: S.role, hand_index: S.handIndex });
      if (s && S.role === "dealer_up") { S.role = "player"; [...$("#roles").children].forEach(x => x.classList.toggle("sel", x.dataset.role === "player")); }
    };
    $("#undo").onclick = () => call("/undo");
    $("#endr").onclick = () => { const v = prompt("Resultado de la ronda en unidades (opcional, p.ej. -1, 1.5):", ""); call("/round/end", { result_units: v === "" || v == null ? null : +v }); };
    $("#r-new").onclick = () => call("/round/start");
    $("#r-split").onclick = async () => { try { draw(await api(`/api/live/sessions/${S.liveId}/split?hand_index=${S.handIndex}`, { method: "POST" })); } catch (e) { toast(e.message, true); } };
    $("#shoe").onclick = () => { if (confirm("¿Empieza un zapato nuevo? El conteo vuelve a cero.")) call("/new-shoe"); };
    $("#r-rec").onclick = () => { S.recHand = S.handIndex; location.hash = "#decision"; };
    $("#cam").onchange = async e => {
      const f = e.target.files[0]; if (!f) return;
      const fd = new FormData(); fd.append("file", f);
      $("#cam-out").innerHTML = `<p class="muted">Analizando…</p>`;
      try {
        const r = await api("/api/vision/detect", { body: fd });
        if (!r.detections.length) { $("#cam-out").innerHTML = `<p class="muted">No se detectaron cartas.</p>`; return; }
        $("#cam-out").innerHTML = `<table>${r.detections.map((d, i) => `<tr><td>${cardChip(d.label || "?")}</td>
          <td class="num">${pct(d.confidence, 0)}</td><td><input id="fix${i}" value="${esc(d.label || "")}" style="width:70px"></td>
          <td><button data-i="${i}">Registrar</button></td></tr>`).join("")}</table><p class="small muted">${esc(r.note)}</p>`;
        $("#cam-out").onclick = async ev => { const b = ev.target.closest("button[data-i]"); if (!b) return;
          const lab = $("#fix" + b.dataset.i).value.trim(); if (!lab) return;
          const s = await call("/cards", { card: lab, role: S.role, hand_index: S.handIndex }); if (s) { b.disabled = true; b.textContent = "✓"; } };
      } catch (err) { $("#cam-out").innerHTML = `<div class="notice">${esc(err.message)}</div>`; }
    };
  };

  // ------------------------------------------------------------------ decisión
  screens.decision = async () => {
    view.innerHTML = `<h2>Decisión recomendada</h2><div id="live-dec"></div>
      <div class="panel"><h3>Mano manual</h3>
        <div class="row"><button data-t="player" class="t ${S.manual.target === "player" ? "sel" : ""}">Mis cartas</button>
          <button data-t="upcard" class="t ${S.manual.target === "upcard" ? "sel" : ""}">Carta crupier</button>
          <button data-t="seen" class="t ${S.manual.target === "seen" ? "sel" : ""}">Vistas antes</button></div>
        <div style="margin:8px 0"><div class="row"><span class="muted small" style="flex:0 0 90px">Mis cartas</span><div class="cards" id="mp"></div></div>
          <div class="row"><span class="muted small" style="flex:0 0 90px">Crupier</span><div class="cards" id="mu"></div></div>
          <div class="row"><span class="muted small" style="flex:0 0 90px">Vistas antes</span><div class="cards" id="ms"></div></div></div>
        <div class="keypad" id="dk">${RANKS.map(r => `<button data-r="${r}">${r}</button>`).join("")}<button data-clear="1">⌫</button></div>
        <div class="row" style="margin-top:8px"><button class="primary" id="calc">Calcular EV</button></div></div>
      <div id="dec-out"></div>`;
    const drawManual = () => {
      $("#mp").innerHTML = S.manual.player.map(cardChip).join("");
      $("#mu").innerHTML = S.manual.upcard ? cardChip(S.manual.upcard) : "";
      $("#ms").innerHTML = S.manual.seen.map(cardChip).join("") || `<span class="muted small">ninguna (composición = zapato completo)</span>`;
    };
    drawManual();
    view.querySelectorAll("button.t").forEach(b => b.onclick = () => { S.manual.target = b.dataset.t;
      view.querySelectorAll("button.t").forEach(x => x.classList.toggle("sel", x === b)); });
    $("#dk").onclick = e => {
      const b = e.target.closest("button"); if (!b) return; const t = S.manual.target;
      if (b.dataset.clear) { if (t === "upcard") S.manual.upcard = null; else S.manual[t].pop(); }
      else if (t === "upcard") S.manual.upcard = b.dataset.r; else S.manual[t].push(b.dataset.r);
      drawManual();
    };
    $("#calc").onclick = async () => {
      if (S.manual.player.length < 2 || !S.manual.upcard) { toast("Necesitas 2+ cartas propias y la carta del crupier", true); return; }
      try {
        const res = await api("/api/decision", { body: { rules: S.rules, player_cards: S.manual.player, upcard: S.manual.upcard,
          seen_cards: S.manual.seen.length ? S.manual.seen : null, mode: S.mode } });
        $("#dec-out").innerHTML = decisionHtml(res, null); drawActionChart(res);
      } catch (e) { toast(e.message, true); }
    };
    if (S.mode === "live" && S.liveId) {
      try {
        const st = await api(`/api/live/sessions/${S.liveId}`);
        const r = st.current_round;
        if (r && r.dealer_up && r.player_hands.some(h => h.cards.length >= 2)) {
          const hi = Math.min(S.recHand || 0, r.player_hands.length - 1);
          const res = await api(`/api/live/sessions/${S.liveId}/recommend?hand_index=${hi}`);
          $("#live-dec").innerHTML = `<div class="panel"><h3>Mesa en vivo · mano ${hi + 1}</h3>${roundHtml(r)}</div>` + decisionHtml(res, st.counter);
          drawActionChart(res);
        }
      } catch (e) { $("#live-dec").innerHTML = `<div class="notice">${esc(e.message)}</div>`; }
    }
  };
  function decisionHtml(res, counter) {
    const best = res.actions[0];
    const rows = res.actions.map(a => `<tr class="${a.action === res.recommended ? "best" : ""}"><td>${ACT[a.action]}</td>
      <td class="num">${signed(a.ev)}</td><td class="num">${pct(a.p_win, 1)}</td><td class="num">${pct(a.p_push, 1)}</td>
      <td class="num">${pct(a.p_loss, 1)}</td><td class="num">${num(a.std, 2)}</td></tr>`).join("");
    const dev = res.hilo_deviation ? `<p class="small">Desviación Hi-Lo: <b>${esc(res.hilo_deviation.index_play)}</b> (índice ${res.hilo_deviation.index}, TC ${res.hilo_deviation.true_count}) → ${ACT[res.hilo_deviation.action]}</p>` : "";
    const ins = res.insurance ? `<p class="small">Seguro: EV ${signed(res.insurance.ev_per_unit)} por unidad · P(10 oculto)=${pct(res.insurance.p_ten_hole, 2)} → <b>${res.insurance.take ? "TOMAR" : "NO tomar"}</b></p>` : "";
    return `<div class="panel"><div class="row" style="align-items:flex-end">
        <div><div class="muted small">Acción recomendada (máximo EV)</div><div class="action-big">${ACT[res.recommended]}</div></div>
        <div style="flex:0 0 auto;text-align:right"><div class="muted small">EV</div><div class="mono" style="font-size:22px">${signed(best.ev)}</div></div></div>
      <div class="grid" style="margin-top:8px">${stat("Mano", `${res.soft ? "Blanda" : "Dura"} ${res.total}`, res.player_cards.join("-") + " vs " + res.upcard)}
        ${stat("Confianza", res.confidence, "")}${stat("Estrategia básica", ACT[res.basic_strategy])}
        ${counter ? stat("RC / TC", `${counter.running_count} / ${signed(counter.true_count, 1)}`) : stat("P(BJ crupier)", pct(res.dealer_blackjack_probability, 2))}</div>
      <div id="act-chart" style="margin-top:10px"></div>
      <div class="scroll"><table><tr><th>Acción</th><th class="num">EV</th><th class="num">Gana</th><th class="num">Empata</th><th class="num">Pierde</th><th class="num">σ</th></tr>${rows}</table></div>
      ${dev}${ins}
      <h3 style="margin-top:10px">Justificación</h3><ul class="reasons">${res.justification.map(j => `<li>${esc(j)}</li>`).join("")}</ul>
      <p class="small muted">${esc(res.confidence_detail)} Precisión: ${esc(res.precision)} · ${esc(res.composition_source)}. ${res.notes.map(esc).join(" ")}</p></div>`;
  }
  function drawActionChart(res) {
    const c = $("#act-chart"); if (!c) return;
    Charts.bars(c, res.actions.map(a => ({ label: ACT[a.action].slice(0, 5), value: a.ev,
      tip: `${ACT[a.action]}\nEV ${signed(a.ev)}\nGana ${pct(a.p_win, 1)} · Pierde ${pct(a.p_loss, 1)}` })), { height: 150, label: "EV por acción" });
    c.insertAdjacentHTML("beforeend", `<div class="legend"><span><i style="background:var(--div-pos)"></i>EV ≥ 0</span><span><i style="background:var(--div-neg)"></i>EV &lt; 0</span><span>unidades de apuesta</span></div>`);
  }

  // ------------------------------------------------------------------ simulaciones
  screens.simulaciones = async () => {
    view.innerHTML = `<h2>Simulaciones</h2>
      <div class="panel"><div class="grid2"><div>
        <label>Manos</label><select id="hands"><option>10000</option><option selected>100000</option><option>1000000</option><option>5000000</option></select>
        <label>Estrategia</label><select id="strat"><option value="basic">Estrategia básica</option><option value="hilo">Básica + desviaciones Hi-Lo</option>
          <option value="ev">EV exacto por decisión (≤20.000)</option><option value="mimic_dealer">Imitar crupier (referencia)</option><option value="never_bust">Nunca pasarse (referencia)</option></select>
        <label>Sistema de apuestas</label><select id="bets"><option value="flat">Fija (1 unidad)</option><option value="hilo_ramp">Rampa Hi-Lo 1-12</option>
          <option value="kelly">Kelly 1/2 (secuencial)</option><option value="martingale">Martingala (solo estudio)</option></select></div>
        <div><label>Semilla</label><input id="seed" type="number" value="12345">
        <label>Bankroll inicial</label><input id="bank" type="number" value="10000">
        <label>Unidad de apuesta</label><input id="unit" type="number" value="10">
        <label>Límite de pérdida (opcional)</label><input id="sl" type="number" placeholder="sin límite"></div></div>
        <div class="row" style="margin-top:12px"><button class="primary" id="run">Ejecutar</button><button id="cmp">Comparar estrategias</button></div>
        <div id="prog" style="margin-top:10px"></div></div>
      <div id="sim-out"></div>`;
    const cfg = () => ({ name: `${S.rules.name} · ${$("#strat").value} · ${$("#bets").value}`, rules: S.rules, mode: S.mode,
      strategy: $("#strat").value, bet_system: { name: $("#bets").value }, hands: +$("#hands").value, seed: +$("#seed").value,
      bankroll: +$("#bank").value, unit: +$("#unit").value, stop_loss: $("#sl").value ? +$("#sl").value : null });
    $("#run").onclick = async () => {
      try { const job = await api("/api/simulations", { body: cfg() }); await follow([job]); }
      catch (e) { toast(e.message, true); }
    };
    $("#cmp").onclick = async () => {
      try {
        const base = cfg(); base.hands = Math.min(base.hands, 1000000);
        const jobs = await api("/api/simulations/compare", { body: { base, strategies: ["basic", "hilo", "mimic_dealer", "never_bust"] } });
        const ids = await follow(jobs, true);
        const sims = await Promise.all(ids.map(id => api(`/api/simulations/${id}`)));
        $("#sim-out").innerHTML = `<div class="panel"><h3>Comparación (mismas reglas, semilla y manos)</h3><div class="scroll"><table>
          <tr><th>Estrategia</th><th class="num">EV/unidad</th><th class="num">IC95</th><th class="num">u/ronda</th><th class="num">σ</th></tr>
          ${sims.map(s => { const m = s.summary; return `<tr><td>${esc(m.config.strategy)}</td><td class="num">${signed(m.ev_per_initial_unit * 100, 3)}%</td>
            <td class="num">±${num((m.ev_ci95[1] - m.ev_ci95[0]) / 2 * 100, 3)}%</td><td class="num">${signed(m.ev_units_per_round, 4)}</td><td class="num">${num(m.std_per_initial_unit, 3)}</td></tr>`; }).join("")}
          </table></div><div id="cmp-chart"></div></div>`;
        Charts.bars($("#cmp-chart"), sims.map(s => ({ label: s.summary.config.strategy.slice(0, 8), value: s.summary.ev_per_initial_unit * 100,
          tip: `${s.summary.config.strategy}\nEV ${signed(s.summary.ev_per_initial_unit * 100, 3)}%` })), { label: "EV por estrategia (%)", yFmt: v => v.toFixed(1) + "%" });
      } catch (e) { toast(e.message, true); }
    };
    if (S.lastSim) { try { renderSim(await api(`/api/simulations/${S.lastSim}`)); } catch { /* borrada */ } }
  };
  async function follow(jobs, quiet) {
    const ids = [];
    for (const j of jobs) {
      for (;;) {
        const st = await api(`/api/jobs/${j.id}`);
        $("#prog").innerHTML = `<div class="small muted">${esc(st.name)} · ${st.hands.toLocaleString("es-ES")} manos · ${st.status}</div>
          <div class="progress"><div style="width:${(st.progress * 100).toFixed(0)}%"></div></div>`;
        if (st.status === "done") { ids.push(st.simulation_id); break; }
        if (st.status === "error") throw new Error(st.error);
        await new Promise(r => setTimeout(r, 600));
      }
    }
    $("#prog").innerHTML = `<div class="small muted">Completado.</div>`;
    if (!quiet && ids.length) { S.lastSim = ids[0]; store.set("lastSim", ids[0]); renderSim(await api(`/api/simulations/${ids[0]}`)); }
    return ids;
  }
  function renderSim(sim) {
    const s = sim.summary, c = s.counts, n = s.hands_played;
    $("#sim-out").innerHTML = `<div class="panel"><h3>${esc(sim.name)} · #${sim.id}</h3>
      <div class="grid">${stat("Manos", n.toLocaleString("es-ES"), `${s.elapsed_s}s · ${(s.hands_per_second || 0).toLocaleString("es-ES")}/s`)}
      ${stat("EV estrategia", signed(s.ev_per_initial_unit * 100, 3) + "%", `IC95 ${signed(s.ev_ci95[0] * 100, 2)}…${signed(s.ev_ci95[1] * 100, 2)}%`)}
      ${stat("EV analítico", signed(s.analytic_ev_basic_strategy * 100, 3) + "%", "estrategia básica")}
      ${stat("Resultado/ronda", signed(s.ev_units_per_round, 4) + " u", `σ ${num(s.std_units_per_round, 3)} u`)}
      ${stat("Beneficio neto", money(s.net_money), `apostado ${money(s.wagered_money)}`)}
      ${stat("Drawdown máx.", money(s.max_drawdown))}
      ${stat("Riesgo ruina", pct(s.risk_of_ruin_horizon, 1), `en ${s.ror_horizon_hands.toLocaleString("es-ES")} manos`)}
      ${stat("Ruina (∞)", pct(s.risk_of_ruin_infinite, 1), "aprox. difusión")}
      ${stat("Gana/Empata/Pierde", `${pct(c.wins / n, 1)}`, `${pct(c.pushes / n, 1)} · ${pct(c.losses / n, 1)}`)}
      ${stat("Blackjacks", pct(c.blackjacks / n, 2), `dobles ${pct(c.doubles / n, 1)} · div. ${pct(c.splits / n, 1)}`)}</div>
      <p>${esc(s.interpretation)}</p><p class="small muted">${esc(s.interpretation_strategy)}</p>
      <h3>Bankroll</h3><div id="ch-bank"></div>
      ${s.by_true_count.length > 1 ? `<h3>EV por True Count</h3><div id="ch-tc"></div>
        <div class="legend"><span><i style="background:var(--div-pos)"></i>EV ≥ 0</span><span><i style="background:var(--div-neg)"></i>EV &lt; 0</span><span>% por unidad</span></div>
        <details><summary>Tabla por True Count</summary><table><tr><th>TC</th><th class="num">Manos</th><th class="num">Frec.</th><th class="num">EV</th><th class="num">IC95</th></tr>
        ${s.by_true_count.map(b => `<tr><td>${b.tc}</td><td class="num">${b.hands.toLocaleString("es-ES")}</td><td class="num">${pct(b.freq, 1)}</td><td class="num">${signed(b.ev_per_unit * 100, 2)}%</td><td class="num">±${num(b.ci95 * 100, 2)}%</td></tr>`).join("")}</table></details>` : ""}
      <div class="row" style="margin-top:10px"><a href="/api/simulations/${sim.id}/report.pdf"><button>PDF</button></a>
        <a href="/api/simulations/${sim.id}/report.csv"><button>CSV</button></a><a href="/api/simulations/${sim.id}/report.json"><button>JSON</button></a></div></div>`;
    const curve = s.bankroll_curve;
    Charts.line($("#ch-bank"), curve, { label: "Bankroll", baseline: s.config.bankroll, xLabel: `${n.toLocaleString("es-ES")} manos →`,
      tipFmt: (i, v) => `mano ≈ ${Math.round(i / Math.max(curve.length - 1, 1) * n).toLocaleString("es-ES")}\nbankroll ${money(v)}` });
    if (s.by_true_count.length > 1) Charts.bars($("#ch-tc"), s.by_true_count.map(b => ({ label: String(b.tc), value: b.ev_per_unit * 100,
      tip: `TC ${b.tc}\nEV ${signed(b.ev_per_unit * 100, 2)}% ±${num(b.ci95 * 100, 2)}\n${b.hands.toLocaleString("es-ES")} manos` })), { yFmt: v => v.toFixed(1) + "%", label: "EV por TC" });
  }

  // ------------------------------------------------------------------ agente
  screens.agente = async () => {
    view.innerHTML = `<h2>Agente autónomo</h2>
      <div class="panel"><div class="grid2"><div><label>Rondas</label><input id="ar" type="number" value="1000">
        <label>Estrategia</label><select id="as"><option value="basic">Básica</option><option value="hilo">Hi-Lo + desviaciones</option><option value="ev">EV exacto (≤2.000)</option></select>
        <label>Apuestas</label><select id="ab"><option value="flat">Fija</option><option value="hilo_ramp">Rampa Hi-Lo</option><option value="kelly">Kelly 1/2</option></select></div>
        <div><label>Semilla</label><input id="aseed" type="number" value="1"><label>Bankroll</label><input id="abank" type="number" value="1000">
        <label>Unidad</label><input id="aunit" type="number" value="10"></div></div>
        <div class="row" style="margin-top:10px"><button class="primary" id="arun">Jugar</button></div>
        <p class="small muted">El agente juega dentro del simulador propio, solo con la información visible (nunca ve la carta oculta), y registra cada decisión con su justificación.</p></div>
      <div id="ag-out"></div>`;
    $("#arun").onclick = async () => {
      $("#ag-out").innerHTML = `<p class="muted">Jugando…</p>`;
      try {
        const r = await api("/api/agent/run", { body: { rules: S.rules, strategy: $("#as").value, bet_system: { name: $("#ab").value },
          rounds: +$("#ar").value, seed: +$("#aseed").value, bankroll: +$("#abank").value, unit: +$("#aunit").value, keep_log_rounds: 30 } });
        const s = r.summary, st = s.stats, n = Math.max(s.rounds_played_total, 1);
        const log = r.history.map(h => `<details><summary>Ronda ${h.round} · apuesta ${h.bet_units}u · TC ${signed(h.true_count_before, 1)} · ${signed(h.net_units, 2)}u</summary>
          <div class="small"><div class="row"><span class="muted" style="flex:0 0 60px">Crupier</span><div class="cards">${h.dealer.map(cardChip).join("")}</div><span class="mono">${h.dealer_total}</span></div>
          ${h.hands.map(x => `<div class="row"><span class="muted" style="flex:0 0 60px">Mano</span><div class="cards">${x.cards.map(cardChip).join("")}</div><span class="mono">${x.total} → ${signed(x.result, 1)}</span></div>`).join("")}
          <ul class="reasons">${(h.decisions || []).map(d => d.step === "insurance" ? `<li>Seguro: ${d.take ? "tomado" : "rechazado"} (TC ${d.true_count})</li>` :
            `<li>${d.cards.join("-")} vs ${d.upcard} → <b>${ACT[d.action]}</b> (${esc(d.source)}) · ${esc(d.reason)}</li>`).join("")}</ul></div></details>`).join("");
        $("#ag-out").innerHTML = `<div class="panel"><h3>Sesión #${r.id}</h3><div class="grid">
          ${stat("Rondas", s.rounds_played_total)}${stat("Resultado", signed(s.net_units, 2) + " u", `media ${signed(s.ev_per_round_observed, 4)} u/ronda`)}
          ${stat("Bankroll", money(s.bankroll))}${stat("G/E/P", pct(st.wins / n, 1), `${pct(st.pushes / n, 1)} · ${pct(st.losses / n, 1)}`)}
          ${stat("Blackjacks", st.blackjacks)}${stat("Barajados", st.shuffles)}</div>
          ${s.stopped_reason ? `<div class="notice">Detenido: ${esc(s.stopped_reason)}</div>` : ""}
          <p class="small muted">${esc(s.note)}</p>
          <div class="row"><a href="/api/agent/sessions/${r.id}/report.csv"><button>CSV</button></a><a href="/api/agent/sessions/${r.id}/report.json"><button>JSON</button></a></div></div>
          <div class="panel"><h3>Registro de decisiones (primeras ${r.history.length} rondas)</h3>${log}</div>`;
      } catch (e) { $("#ag-out").innerHTML = `<div class="notice">${esc(e.message)}</div>`; }
    };
  };

  // ------------------------------------------------------------------ oportunidades
  screens.oportunidades = async () => {
    view.innerHTML = `<h2>Detector de oportunidades</h2><div id="op">Calculando…</div>
      <div class="panel"><h3>Comprobar una racha</h3><div class="row"><input id="oh" type="number" placeholder="manos jugadas"><input id="on" type="number" placeholder="resultado neto (unidades)"></div>
      <button id="ogo" style="margin-top:8px">Comprobar</button><div id="oout"></div></div>`;
    const show = (r, el) => {
      el.innerHTML = `<div class="panel"><div class="row"><div>${clsBadge(r.classification)}</div>
        <div style="flex:0 0 auto;text-align:right"><div class="muted small">Ventaja estimada</div><div class="mono" style="font-size:20px">${r.estimated_edge == null ? "—" : signed(r.estimated_edge * 100, 3) + "%"}</div></div></div>
        <p class="small muted">${esc(r.rules_text)} · modo ${esc(r.mode)}${r.edge_source ? " · fuente: " + esc(r.edge_source) : ""}</p>
        <ul class="reasons">${r.reasons.map(x => `<li>${esc(x)}</li>`).join("")}</ul><p class="small muted">${esc(r.disclaimer)}</p></div>`;
    };
    try {
      const r = (S.mode === "live" && S.liveId && S.rules.shuffle_method === "shoe")
        ? await api(`/api/live/sessions/${S.liveId}/opportunity`)
        : await api("/api/opportunity", { body: { rules: S.rules, mode: S.mode } });
      show(r, $("#op"));
    } catch (e) { $("#op").innerHTML = `<div class="notice">${esc(e.message)}</div>`; }
    $("#ogo").onclick = async () => {
      try { const r = await api("/api/opportunity", { body: { rules: S.rules, mode: S.mode, observed_hands: +$("#oh").value, observed_net_units: +$("#on").value } });
        $("#oout").innerHTML = `<p class="small">${esc(r.observed.explanation)}</p>`; } catch (e) { toast(e.message, true); }
    };
  };

  // ------------------------------------------------------------------ historial e informes
  const date = t => new Date(t * 1000).toLocaleString("es-ES");
  screens.historial = async () => {
    view.innerHTML = `<h2>Historial</h2><div id="h">Cargando…</div>`;
    try {
      const h = await api("/api/history");
      $("#h").innerHTML = `<div class="panel"><h3>Simulaciones</h3>${h.simulations.length ? `<div class="scroll"><table><tr><th>#</th><th>Nombre</th><th class="num">Manos</th><th class="num">u/ronda</th><th>Fecha</th></tr>
          ${h.simulations.map(s => `<tr><td><a href="#simulaciones" data-sim="${s.id}">${s.id}</a></td><td>${esc(s.name)}</td><td class="num">${s.hands.toLocaleString("es-ES")}</td><td class="num">${signed(s.ev, 4)}</td><td class="small">${date(s.created)}</td></tr>`).join("")}</table></div>` : `<p class="muted">Sin simulaciones.</p>`}</div>
        <div class="panel"><h3>Sesiones del agente</h3>${h.agent_sessions.length ? `<table><tr><th>#</th><th>Estrategia</th><th class="num">Rondas</th><th class="num">Neto (u)</th></tr>
          ${h.agent_sessions.map(a => `<tr><td>${a.id}</td><td>${esc(a.strategy)}</td><td class="num">${a.rounds}</td><td class="num">${signed(a.net_units, 2)}</td></tr>`).join("")}</table>` : `<p class="muted">Sin sesiones.</p>`}</div>
        <div class="panel"><h3>Sesiones en vivo</h3>${h.live_sessions.length ? `<table><tr><th>#</th><th>Nombre</th><th class="num">Rondas</th><th class="num">RC</th><th></th></tr>
          ${h.live_sessions.map(s => `<tr><td>${s.id}</td><td>${esc(s.name)}</td><td class="num">${s.rounds ?? 0}</td><td class="num">${s.counter ? s.counter.running_count : "—"}</td>
          <td><button data-live="${s.id}">${s.id === S.liveId ? "Activa" : "Usar"}</button></td></tr>`).join("")}</table>` : `<p class="muted">Sin sesiones.</p>`}
          <button id="newlive" style="margin-top:8px">Nueva sesión en vivo con la mesa actual</button></div>
        <div class="panel"><h3>Mesas guardadas</h3>${h.tables.length ? `<table>${h.tables.map(t => `<tr><td>${esc(t.name)}</td><td class="small">${esc(t.mode)}</td><td><button data-table="${t.id}">Cargar</button></td></tr>`).join("")}</table>` : `<p class="muted">Ninguna.</p>`}</div>
        <div class="panel"><h3>Últimas decisiones</h3>${h.decisions.length ? `<table>${h.decisions.slice(0, 20).map(d => `<tr><td class="small">${date(d.created)}</td><td>${(d.result.player_cards || []).join("-")} vs ${esc(d.result.upcard)}</td><td><b>${ACT[d.result.recommended] || ""}</b></td><td class="num">${signed(d.result.recommended_ev)}</td></tr>`).join("")}</table>` : `<p class="muted">Ninguna.</p>`}</div>`;
      $("#h").onclick = async e => {
        const b = e.target.closest("[data-sim],[data-live],[data-table],#newlive"); if (!b) return;
        if (b.dataset.sim) { S.lastSim = +b.dataset.sim; store.set("lastSim", S.lastSim); }
        if (b.dataset.live) { S.liveId = +b.dataset.live; store.set("liveId", S.liveId);
          const s = h.live_sessions.find(x => x.id === S.liveId); toast("Sesión en vivo #" + S.liveId + " activa"); screens.historial(); }
        if (b.dataset.table) { const t = h.tables.find(x => x.id === +b.dataset.table); setRules(t.rules); setMode(t.mode); toast("Mesa cargada"); }
        if (b.id === "newlive") { S.liveId = null; store.set("liveId", null); await ensureLive(); toast("Nueva sesión #" + S.liveId); screens.historial(); }
      };
    } catch (e) { $("#h").innerHTML = `<div class="notice">${esc(e.message)}</div>`; }
  };

  screens.informes = async () => {
    view.innerHTML = `<h2>Informes</h2><div class="panel"><h3>Exportar historial</h3><div class="row">
        <a href="/api/history/export.json"><button>Historial JSON</button></a><a href="/api/history/export.csv"><button>Simulaciones CSV</button></a></div></div>
      <div class="panel"><h3>Informes de simulación</h3><div id="rep">Cargando…</div></div>
      <div class="panel"><h3>API</h3><p class="small muted">Documentación interactiva de todos los endpoints: <a href="/docs">/docs</a></p></div>`;
    try {
      const reps = await api("/api/reports");
      $("#rep").innerHTML = reps.length ? `<table>${reps.map(r => `<tr><td>#${r.simulation_id}</td><td class="small">${esc(r.name)}</td>
        <td><a href="${r.pdf}">PDF</a> · <a href="${r.csv}">CSV</a> · <a href="${r.json}">JSON</a></td></tr>`).join("")}</table>` : `<p class="muted">Ejecuta una simulación para generar informes.</p>`;
    } catch (e) { $("#rep").textContent = e.message; }
  };

  // ------------------------------------------------------------------ router
  function route() {
    const tab = (location.hash || "#inicio").slice(1);
    const fn = screens[tab] || screens.inicio;
    document.querySelectorAll("#tabs a").forEach(a => a.classList.toggle("active", a.dataset.tab === tab));
    const act = document.querySelector(`#tabs a[data-tab="${tab}"]`); if (act) act.scrollIntoView({ inline: "center", block: "nearest" });
    fn();
    window.scrollTo(0, 0);
  }
  window.addEventListener("hashchange", route);
  renderHeader(); checkHealth(); route();
  if ("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js").catch(() => {});
})();

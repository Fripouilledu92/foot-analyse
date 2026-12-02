"use strict";
// Site statique : lit les fichiers JSON produits par la collecte et les affiche.
// Tout texte venant des données est échappé avant affichage.

const $ = (s, el = document) => el.querySelector(s);
const main = $("#main"), tip = $("#tip");
const state = { teams: [], slug: null, tab: "diagnostic", data: {}, player: null, season: null, confirmedOnly: false };

const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (ch) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[ch]));
const na = (v, suffix = "") => (v === null || v === undefined || v === "" ? "N/A" : esc(v) + suffix);
const safeLink = (u) => (/^https?:\/\//.test(u || "") ? esc(u) : "#");
const fmt = (iso, opts) => (iso ? new Intl.DateTimeFormat("fr-FR", { timeZone: "Europe/Paris", ...opts }).format(new Date(iso)) : "N/A");
const dateTime = (iso) => fmt(iso, { weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
const day = (iso) => fmt(iso, { day: "numeric", month: "short" });
const tag = (kind, label) => `<span class="tag ${kind}">${esc(label)}</span>`;
const conf = (c) => (c ? tag("estimation", "confiance " + c) : "");
const seq = (s) => (s ? `<span class="seq">${[...s].map((r) => `<span class="${esc(r)}">${esc(r)}</span>`).join("")}</span>` : "N/A");
const signed = (n) => (n === null || n === undefined ? "N/A" : (n > 0 ? "+" : "") + n);

async function getJSON(path) {
  try {
    const r = await fetch(path, { cache: "no-store" });
    return r.ok ? await r.json() : null;
  } catch { return null; }
}

// ---------- infobulle ----------
function bindTips(root) {
  root.querySelectorAll("[data-tip]").forEach((el) => {
    el.addEventListener("pointermove", (e) => {
      tip.textContent = el.dataset.tip; tip.hidden = false;
      const x = Math.min(e.clientX + 12, window.innerWidth - tip.offsetWidth - 8);
      tip.style.left = x + "px"; tip.style.top = e.clientY + 14 + "px";
    });
    el.addEventListener("pointerleave", () => { tip.hidden = true; });
  });
}

// ---------- graphiques (SVG, sans bibliothèque) ----------
function lineChart(points, { max, min = 0, color = "var(--team)", unit = "" }) {
  // points : [{label, value|null, tip}]
  const W = 640, H = 200, L = 30, R = 10, T = 10, B = 24;
  if (!points.some((p) => p.value !== null)) return `<p class="note">Pas encore de données à tracer.</p>`;
  const x = (i) => L + (points.length === 1 ? (W - L - R) / 2 : (i * (W - L - R)) / (points.length - 1));
  const y = (v) => T + (H - T - B) * (1 - (v - min) / (max - min));
  const ticks = [min, (min + max) / 2, max];
  let path = "", pen = false;
  points.forEach((p, i) => {
    if (p.value === null) { pen = false; return; }
    path += `${pen ? "L" : "M"}${x(i).toFixed(1)},${y(p.value).toFixed(1)}`; pen = true;
  });
  const step = Math.ceil(points.length / 8);
  return `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Évolution dans le temps">
    ${ticks.map((t) => `<line class="gridline" x1="${L}" x2="${W - R}" y1="${y(t)}" y2="${y(t)}"/><text x="${L - 6}" y="${y(t) + 4}" text-anchor="end">${t}${unit}</text>`).join("")}
    <path d="${path}" fill="none" stroke="${color}" stroke-width="2" stroke-linejoin="round"/>
    ${points.map((p, i) => (p.value === null ? "" : `<circle cx="${x(i)}" cy="${y(p.value)}" r="4" fill="${color}" stroke="var(--surface)" stroke-width="2"/>`)).join("")}
    ${points.map((p, i) => `<rect x="${x(i) - 12}" y="${T}" width="24" height="${H - T - B}" fill="transparent" data-tip="${esc(p.tip)}"/>`).join("")}
    ${points.map((p, i) => (i % step ? "" : `<text x="${x(i)}" y="${H - 6}" text-anchor="middle">${esc(p.label)}</text>`)).join("")}
  </svg>`;
}

function radar(axes) {
  // axes : [{label, value|null, tip}] sur une échelle 0-100
  const S = 600, C = S / 2, Rr = 150, n = axes.length;
  const pt = (i, v) => {
    const a = -Math.PI / 2 + (2 * Math.PI * i) / n;
    return [C + Math.cos(a) * Rr * (v / 100), C + Math.sin(a) * Rr * (v / 100)];
  };
  const ring = (v) => axes.map((_, i) => pt(i, v).map((z) => z.toFixed(1)).join(",")).join(" ");
  // Le tracé ne relie que les critères mesurés : un N/A n'est pas un zéro.
  const poly = axes.map((a, i) => (a.value === null ? null : pt(i, a.value).map((z) => z.toFixed(1)).join(","))).filter(Boolean).join(" ");
  return `<svg viewBox="0 0 ${S} ${S}" role="img" aria-label="Radar des 16 critères">
    ${[25, 50, 75, 100].map((v) => `<polygon points="${ring(v)}" fill="none" class="${v === 50 ? "axis" : "gridline"}" stroke-dasharray="${v === 50 ? "4 3" : ""}"/>`).join("")}
    ${axes.map((_, i) => { const [x, y] = pt(i, 100); return `<line class="gridline" x1="${C}" y1="${C}" x2="${x}" y2="${y}"/>`; }).join("")}
    <polygon points="${poly}" fill="var(--team)" fill-opacity="0.18" stroke="var(--team)" stroke-width="2" stroke-linejoin="round"/>
    ${axes.map((a, i) => {
      const [x, y] = pt(i, a.value ?? 0), [lx, ly] = pt(i, 112);
      const anchor = Math.abs(lx - C) < 12 ? "middle" : lx > C ? "start" : "end";
      const dot = a.value === null ? ""
        : `<circle cx="${x}" cy="${y}" r="4" fill="var(--team)" stroke="var(--surface)" stroke-width="2"/>`;
      return `${dot}<text x="${lx}" y="${ly + 4}" text-anchor="${anchor}">${esc(a.label)}${a.value === null ? " (N/A)" : ""}</text>
        <circle cx="${lx}" cy="${ly}" r="26" fill="transparent" data-tip="${esc(a.tip)}"/>`;
    }).join("")}
  </svg>`;
}

function compare(rows, teamName, oppName) {
  // Une ligne par mesure, chacune sur sa propre échelle : jamais deux unités sur un même axe.
  const body = rows.map((r) => {
    const vals = [r.team, r.opp].filter((v) => v !== null && v !== undefined);
    const max = Math.max(...vals, 0.0001);
    const bar = (v, color, who) => (v === null || v === undefined
      ? `<div class="row"><span class="muted">N/A</span></div>`
      : `<div class="row" data-tip="${esc(who)} : ${esc(r.label)} = ${v}"><div class="bar" style="width:${(70 * v) / max}%;background:${color}"></div><span>${v}</span></div>`);
    return `<div>${esc(r.label)}</div><div class="bars">${bar(r.team, "var(--team)", teamName)}${bar(r.opp, "var(--opp)", oppName)}</div>`;
  }).join("");
  return `<p class="small"><span class="swatch" style="background:var(--team)"></span>${esc(teamName)}
    &nbsp; <span class="swatch" style="background:var(--opp)"></span>${esc(oppName)}</p><div class="cmp">${body}</div>`;
}

const SHORT = { 1: "Agressivité déf.", 2: "Agressivité off.", 3: "Vision", 4: "Passes", 5: "Joga bonito", 6: "Envie", 7: "Ouvertures",
  8: "Frappes", 9: "Tacles", 10: "Placement off.", 11: "Placement déf.", 12: "Plac. gardien", 13: "Envie gardien", 14: "Entraîneur",
  15: "Adjoint", 16: "Possession" };

// ---------- onglets ----------
function narrativeBlock(n, fields) {
  if (!n || !n.available) return `<p class="note">Texte d'analyse indisponible${n && n.reason ? " : " + esc(n.reason) : ""}.</p>`;
  return `<p>${tag("opinion", "Opinion IA")} ${conf(n.confiance)} <span class="muted small">rédigé le ${dateTime(n.generated_at)}</span></p>
    ${n.confiance_note ? `<p class="note">${esc(n.confiance_note)}</p>` : ""}
    ${fields.map(([k, label]) => (n[k] ? `<h3>${esc(label)}</h3><p>${esc(n[k])}</p>` : "")).join("")}`;
}

function eventRow(e) {
  const src = (e.sources || []).slice(0, 4).map((s) =>
    `<a href="${safeLink(s.link)}" target="_blank" rel="noopener noreferrer">${esc(s.media || s.domain)}</a> <span class="muted">(${esc(s.reliability)}, ${day(s.published_at)})</span>`).join(" · ");
  return `<div class="event">
    <div>${e.confirmed ?? e.confirme ? tag("ok", "Confirmé") : tag("no", "Non confirmé")} ${tag("estimation", "impact " + e.impact)}
      <span class="muted small">${esc(e.category || e.categorie)} · ${esc(e.reliability || e.fiabilite)}</span></div>
    <div>${esc(e.summary_fr || e.resume)}</div>
    ${e.decision ? `<div class="small"><b>Décision :</b> ${esc(e.decision)}</div>` : ""}
    ${e.why_fr || e.pourquoi ? `<div class="small muted">${tag("opinion", "Opinion IA")} ${esc(e.why_fr || e.pourquoi)}</div>` : ""}
    ${src ? `<div class="small">Sources : ${src}${e.source_count > 4 ? ` <span class="muted">et ${e.source_count - 4} autres</span>` : ""}</div>` : ""}
  </div>`;
}

function standingTile(code, s) {
  if (!s) return "";
  const gaps = Object.entries(s.points_gap || {}).map(([k, v]) => `${esc(k)} : ${signed(v)} pt`).join("<br>");
  return `<div class="tile"><div class="label">${esc(s.competition)} ${tag("fait", "Fait")}</div>
    <div class="value">${s.position}<span class="sub">e sur ${s.teams}</span></div>
    <div class="sub">${s.points} pts en ${s.played} matchs (${s.won} V, ${s.draw} N, ${s.lost} D)<br>${gaps}</div></div>`;
}

function teamFormChart(matches, fdId) {
  const done = (matches?.matches || []).filter((m) => m.status === "FINISHED" && m.score && m.score.home !== null);
  const rows = done.map((m) => {
    const home = m.home.id === fdId, gf = home ? m.score.home : m.score.away, ga = home ? m.score.away : m.score.home;
    return { date: m.utc_date, opp: home ? m.away.name : m.home.name, home, gf, ga, pts: gf > ga ? 3 : gf === ga ? 1 : 0, comp: m.competition };
  });
  const pts = rows.map((r, i) => {
    const last = rows.slice(Math.max(0, i - 4), i + 1);
    return { label: day(r.date), value: i < 4 ? null : last.reduce((a, b) => a + b.pts, 0),
      tip: `${day(r.date)} · ${r.home ? "dom." : "ext."} ${r.opp} ${r.gf}-${r.ga} (${r.comp})` + (i < 4 ? "" : ` · ${last.reduce((a, b) => a + b.pts, 0)} pts sur 5 matchs`) };
  });
  return lineChart(pts, { max: 15, unit: "" });
}

function renderDiagnostic(d) {
  const diag = d.diagnosis;
  if (!diag) return `<section class="card"><p class="note">Diagnostic pas encore disponible.</p></section>`;
  const f = diag.facts, st = f.staff || {};
  const crit = (c, label) => (c && c.value !== null
    ? `<div class="tile"><div class="label">${esc(label)} ${tag("estimation", "Estimation")}</div><div class="value">${c.value}<span class="sub">/100</span></div><div class="sub">confiance ${esc(c.confidence)} · ${esc(c.definition || "")}</div></div>`
    : `<div class="tile"><div class="label">${esc(label)}</div><div class="value">N/A</div><div class="sub">${esc(c?.reason || "")}</div></div>`);
  return `
  <section class="card"><h2>Situation</h2>
    <div class="grid">
      ${Object.entries(f.standings || {}).map(([k, s]) => standingTile(k, s)).join("")}
      <div class="tile"><div class="label">5 derniers matchs ${tag("fait", "Fait")}</div><div class="value">${seq(f.form_last5?.sequence)}</div>
        <div class="sub">${na(f.form_last5?.points)} pts · ${na(f.form_last5?.goals_for)} buts pour, ${na(f.form_last5?.goals_against)} contre<br>
        Domicile ${seq(f.form_home_last5?.sequence)}<br>Extérieur ${seq(f.form_away_last5?.sequence)}</div></div>
    </div>
    <p class="muted small">Résultats hors coupe nationale (non couverte par la source gratuite).</p>
  </section>
  <section class="card"><h2>Forme de l'équipe</h2>
    <p class="muted small">Points pris sur les 5 derniers matchs, match après match (maximum 15). ${tag("fait", "Fait")}</p>
    ${teamFormChart(d.matches, d.team.fd_id)}
  </section>
  <section class="card"><h2>Conclusion</h2>
    ${narrativeBlock(diag.narrative, [["conclusion_fr", "Conclusion"], ["forme_fr", "Forme"], ["points_forts_fr", "Points forts"], ["points_faibles_fr", "Points faibles"], ["contexte_fr", "Contexte"]])}
  </section>
  <section class="card"><h2>Buteurs ${tag("fait", "Fait")}</h2>
    ${(f.scorers || []).length ? `<div class="scroll"><table><tr><th>Joueur</th><th>Compétition</th><th class="num">Buts</th><th class="num">Passes déc.</th><th class="num">Matchs</th></tr>
      ${f.scorers.map((s) => `<tr><td>${esc(s.player)}</td><td>${esc(s.competition)}</td><td class="num">${na(s.goals)}</td><td class="num">${na(s.assists)}</td><td class="num">${na(s.played)}</td></tr>`).join("")}</table></div>` : `<p class="note">N/A</p>`}
    ${f.players_note ? `<p class="note">Notes des joueurs : ${esc(f.players_note)}. Voir l'onglet Joueurs pour l'historique.</p>` : ""}
  </section>
  <section class="card"><h2>Blessés, suspendus, problèmes internes</h2>
    ${[...(f.absences || []), ...(f.internal_issues || [])].map(eventRow).join("") || `<p class="note">Aucune information de ce type dans la presse suivie sur 14 jours. Cela ne prouve pas qu'il n'y a aucun absent.</p>`}
  </section>
  <section class="card"><h2>Encadrement</h2>
    <p>Entraîneur : <b>${na(st.coach)}</b> <span class="muted small">${esc(st.coach_source || "")}</span></p>
    <div class="grid">${crit(st.criterion_14_coach_motivation, "Critère 14 · Motivation de l'entraîneur")}${crit(st.criterion_15_assistant_motivation, "Critère 15 · Motivation de l'adjoint")}</div>
  </section>
  <section class="card"><h2>Impact des annonces</h2>
    <p class="muted small">Chaque annonce notable des 14 derniers jours, et ce qu'elle a changé. Une annonce non confirmée ne modifie jamais l'analyse.</p>
    ${(f.announcements || []).map(eventRow).join("") || `<p class="note">Aucune annonce notable.</p>`}
    <p class="muted small">${f.minor_announcements ?? 0} autres annonces jugées sans impact notable : rien n'a été changé.</p>
    <p class="muted small">Diagnostic mis à jour le ${dateTime(diag.updated_at)}. Sources : ${esc(diag.sources)}</p>
  </section>`;
}

function perGame(s, key) { return s && s.played ? Math.round((100 * s[key]) / s.played) / 100 : null; }

function renderMatch(p, team) {
  const when = dateTime(p.kickoff), place = p.home ? "à domicile" : "à l'extérieur";
  const head = `<h2>${esc(team.name)} – ${esc(p.opponent)} <span class="muted small">${esc(p.competition)} · ${when} · ${place}</span></h2>`;
  const freeze = p.frozen
    ? `<p>${tag("frozen", "Analyse figée")} depuis le ${dateTime(p.frozen_at)} (3 h avant le coup d'envoi). Dernière mise à jour : ${dateTime(p.updated_at)}.</p>`
    : `<p class="muted small">Analyse modifiable jusqu'au ${dateTime(p.freeze_at)}, puis figée. Dernière mise à jour : ${dateTime(p.updated_at)}.</p>`;
  if (!p.facts) return `<section class="card">${head}${freeze}<p class="note">${esc(p.note || "Analyse indisponible.")}</p></section>`;
  const f = p.facts, m = f.model, o = f.opponent, t = f.team;
  const teamP = m.available ? (p.home ? m.home_win : m.away_win) : null, oppP = m.available ? (p.home ? m.away_win : m.home_win) : null;
  const model = m.available ? `
    <p>${tag("estimation", "Estimation")} ${conf(m.confidence)} <span class="muted small">à 90 minutes</span></p>
    <div class="probbar" role="img" aria-label="Probabilités : ${esc(team.name)} ${teamP} %, nul ${m.draw} %, ${esc(p.opponent)} ${oppP} %">
      <div class="t" style="flex:${teamP}" data-tip="Victoire ${esc(team.name)} : ${teamP} %">${teamP} %</div>
      <div class="n" style="flex:${m.draw}" data-tip="Match nul : ${m.draw} %">${m.draw} %</div>
      <div class="o" style="flex:${oppP}" data-tip="Victoire ${esc(p.opponent)} : ${oppP} %">${oppP} %</div></div>
    <div class="problegend"><span>Victoire ${esc(team.name)}</span><span>Nul</span><span>Victoire ${esc(p.opponent)}</span></div>
    <div class="grid" style="margin-top:12px">
      <div class="tile"><div class="label">Buts attendus</div><div class="value">${p.home ? m.expected_goals.home : m.expected_goals.away} – ${p.home ? m.expected_goals.away : m.expected_goals.home}</div><div class="sub">${esc(team.name)} – ${esc(p.opponent)}</div></div>
      <div class="tile"><div class="label">Plus de 2,5 buts</div><div class="value">${m.over_2_5} %</div></div>
      <div class="tile"><div class="label">Les deux équipes marquent</div><div class="value">${m.both_score} %</div></div>
      <div class="tile"><div class="label">${esc(team.name)} sans encaisser</div><div class="value">${p.home ? m.home_clean_sheet : m.away_clean_sheet} %</div></div>
    </div>
    <h3>Scores les plus probables</h3>
    <div class="chips">${m.likely_scores.map((s) => `<span class="chip">${esc(p.home ? team.name : p.opponent)} ${s.home}-${s.away} ${esc(p.home ? p.opponent : team.name)} · ${s.probability} %</span>`).join("")}</div>
    <p class="muted small">${esc(m.method)}</p>`
    : `<p class="note">Probabilités : N/A. ${esc(m.reason)}.</p>`;
  const cmp = compare([
    { label: "Points par match", team: perGame(t.standing, "points"), opp: perGame(o.standing, "points") },
    { label: "Buts marqués par match", team: perGame(t.standing, "goals_for"), opp: perGame(o.standing, "goals_for") },
    { label: "Buts encaissés par match", team: perGame(t.standing, "goals_against"), opp: perGame(o.standing, "goals_against") },
    { label: "Points sur 5 matchs", team: t.form_last5?.points ?? null, opp: o.form_last5?.points ?? null },
  ], team.name, p.opponent);
  const side = (x, label) => `<div><h3>${esc(label)}</h3>
    <p class="small">Classement : ${x.standing ? `${x.standing.position}e, ${x.standing.points} pts` : "N/A"}<br>
    5 derniers : ${seq(x.form_last5?.sequence)}<br>${p.home === (x === t) ? "À domicile" : "À l'extérieur"} : ${seq(x.form_venue_last5?.sequence)}<br>
    Buteurs : ${(x.scorers || []).slice(0, 4).map((s) => `${esc(s.player)} (${s.goals})`).join(", ") || "N/A"}</p></div>`;
  const oppEvents = o.events === null ? `<p class="note">${esc(o.events_note)}</p>` : (o.events.map(eventRow).join("") || `<p class="note">Aucune information notable trouvée sur l'adversaire.</p>`);
  return `<section class="card">${head}${freeze}
    ${model}
    <h3>Comparaison ${tag("fait", "Fait")}</h3>${cmp}
    <div class="two">${side(t, team.name)}${side(o, p.opponent)}</div>
    <h3>Analyse</h3>
    ${narrativeBlock(p.narrative, [["conclusion_fr", "Conclusion"], ["enjeux_fr", "Enjeux"], ["rapport_de_force_fr", "Rapport de force"], ["adversaire_fr", "L'adversaire"], ["scenario_fr", "Scénario probable"], ["pourquoi_confiance_fr", "Pourquoi ce niveau de confiance"]])}
    ${p.narrative?.joueurs_cles?.length ? `<h3>Joueurs clés</h3><div class="chips">${p.narrative.joueurs_cles.map((n) => `<span class="chip">${esc(n)}</span>`).join("")}</div>` : ""}
    <h3>Infos sur l'adversaire</h3>${oppEvents}
  </section>`;
}

function renderMatchs(d) {
  const list = (d.upcoming || []).filter((p) => new Date(p.kickoff) > Date.now() - 3 * 3600e3);
  return list.map((p) => renderMatch(p, d.team)).join("") || `<section class="card"><p class="note">Aucun match à venir dans les 14 jours.</p></section>`;
}

function renderJoueurs(d) {
  const r = d.ratings;
  if (!r) return `<section class="card"><p class="note">Notes pas encore disponibles.</p></section>`;
  const seasons = Object.keys(r.players_by_season || {}).sort().reverse();
  if (!seasons.length) return `<section class="card"><p class="note">Aucun match noté pour l'instant.</p></section>`;
  if (!seasons.includes(state.season)) state.season = seasons[0];
  const players = r.players_by_season[state.season];
  const sel = players.find((p) => p.id === state.player) || players[0];
  state.player = sel.id;
  const label = (s) => `${s}-${String(Number(s) + 1).slice(2)}`;
  const posName = { G: "Gardien", D: "Défenseur", M: "Milieu", F: "Attaquant" };
  const crits = r.method.criteria;
  const axes = crits.map((c) => {
    const v = sel.form_criteria[String(c.id)];
    return { label: `${c.id}. ${SHORT[c.id] || c.name}`, value: v ?? null,
      tip: `${c.name} : ${v ?? "N/A"}${v === null || v === undefined ? "" : "/100"} · ${c.definition}` };
  });
  const rows = r.matches.filter((m) => String(m.season) === state.season)
    .map((m) => ({ m, p: m.players.find((x) => x.id === sel.id) })).filter((x) => x.p);
  const evo = rows.map(({ m, p }) => ({ label: day(m.date), value: p.overall.value ?? null,
    tip: `${day(m.date)} · ${m.home ? "dom." : "ext."} ${m.opponent} ${m.goals_for}-${m.goals_against} · ${p.minutes} min · note ${p.overall.value ?? "N/A"} · fournisseur ${p.provider_rating ?? "N/A"}` }));
  return `
  <section class="card"><h2>Joueurs</h2>
    <div class="filters"><label>Saison <select id="season">${seasons.map((s) => `<option value="${s}" ${s === state.season ? "selected" : ""}>${label(s)}</option>`).join("")}</select></label>
      <span class="muted">Clique sur un joueur pour voir son détail.</span></div>
    <p class="muted small">Note de 0 à 100 : position parmi les joueurs du même poste (50 = médiane). ${tag("estimation", "Estimation")} Référence : ${Object.entries(r.method.reference_size).map(([k, v]) => `${v} ${esc(k)}s`).join(", ")}.</p>
    <div class="scroll"><table><tr><th>Joueur</th><th>Poste</th><th class="num">Matchs</th><th class="num">Minutes</th><th class="num">Buts</th><th class="num">Passes déc.</th><th class="num">Forme (5 derniers)</th><th class="num">Saison</th><th class="num">Note fournisseur</th></tr>
    ${players.map((p) => `<tr class="pick ${p.id === sel.id ? "sel" : ""}" data-player="${p.id}"><td>${esc(p.name)}</td><td>${esc(posName[p.position] || p.position)}</td><td class="num">${p.matches}</td><td class="num">${p.minutes}</td><td class="num">${p.goals}</td><td class="num">${p.assists}</td><td class="num">${na(p.form_overall)}</td><td class="num">${na(p.season_overall)}</td><td class="num">${na(p.form_provider_rating)}</td></tr>`).join("")}</table></div>
  </section>
  <section class="card" id="player-detail"><h2>${esc(sel.name)} <span class="muted small">${esc(posName[sel.position] || "")} · saison ${label(state.season)}</span></h2>
    <div class="two">
      <div><h3>Les 16 critères, moyenne des ${sel.form_matches} derniers matchs</h3>${radar(axes)}
        <p class="muted small">Le trait pointillé marque 50, la médiane du poste. Un critère N/A n'est pas tracé.</p></div>
      <div><h3>Évolution de la note globale</h3>${lineChart(evo, { max: 100, min: 0 })}
        <h3>Détail des critères</h3>
        <div class="scroll"><table><tr><th>Critère</th><th class="num">Valeur</th><th>Nature</th><th>Confiance</th></tr>
        ${crits.map((c) => { const v = sel.form_criteria[String(c.id)]; return `<tr data-tip="${esc(c.definition)}"><td>${c.id}. ${esc(c.name)}</td><td class="num">${na(v)}</td><td>${esc(c.kind || "N/A")}</td><td>${esc(c.confidence || "N/A")}</td></tr>`; }).join("")}</table></div></div>
    </div>
    <p class="muted small">Source : ${esc(r.source)}. Critères 14 et 15 : voir l'onglet Diagnostic.</p>
  </section>`;
}

function renderPresse(d) {
  const all = d.events?.events || [];
  const list = all.filter((e) => !state.confirmedOnly || e.confirmed);
  return `<section class="card"><h2>Presse et déclarations</h2>
    <div class="filters"><label><input type="checkbox" id="confirmed" ${state.confirmedOnly ? "checked" : ""}> Seulement les informations confirmées</label>
      <span class="muted">${list.length} sur ${all.length} événements (30 jours)</span></div>
    <p class="muted small">${esc(d.events?.note || "")} Les titres sur la vie privée sont écartés.</p>
    ${list.map(eventRow).join("") || `<p class="note">Aucun événement.</p>`}</section>`;
}

function renderVerification(d) {
  const v = d.verdicts;
  if (!v || !v.matches.length) return `<section class="card"><h2>Vérification des pronostics</h2><p class="note">Aucun match figé n'est encore terminé. Ce tableau se remplira après chaque match.</p></section>`;
  const s = v.summary, lab = { home_win: "victoire domicile", draw: "nul", away_win: "victoire extérieur" };
  return `<section class="card"><h2>Vérification des pronostics</h2>
    <div class="grid"><div class="tile"><div class="label">Matchs jugés</div><div class="value">${s.judged}</div></div>
      <div class="tile"><div class="label">Favori du modèle gagnant</div><div class="value">${s.favorite_correct}<span class="sub"> sur ${s.judged}</span></div></div>
      <div class="tile"><div class="label">Score de Brier moyen</div><div class="value">${na(s.mean_brier)}</div><div class="sub">0 = parfait · 0,667 = hasard</div></div></div>
    <div class="scroll"><table><tr><th>Match</th><th>Figé le</th><th>Pronostic (dom. / nul / ext.)</th><th>Score</th><th>Favori juste</th><th>Score prévu</th></tr>
    ${v.matches.map((m) => `<tr><td>${day(m.kickoff)} · ${m.home ? "dom." : "ext."} ${esc(m.opponent)}<br><span class="muted">${esc(m.competition)}</span></td><td>${dateTime(m.frozen_at)}</td>
      <td>${m.predicted ? `${m.predicted.home_win} / ${m.predicted.draw} / ${m.predicted.away_win} %<br><span class="muted">favori : ${esc(lab[m.favorite])}</span>` : "N/A"}</td>
      <td>${m.score.home}-${m.score.away}</td><td>${m.predicted ? (m.favorite_correct ? tag("ok", "Oui") : tag("no", "Non")) : "N/A"}</td><td>${m.predicted ? (m.score_in_top5 ? "dans les 5" : "hors des 5") : "N/A"}</td></tr>`).join("")}</table></div>
    <p class="muted small">${esc(v.note)}</p></section>`;
}

const RENDER = { diagnostic: renderDiagnostic, matchs: renderMatchs, joueurs: renderJoueurs, presse: renderPresse, verification: renderVerification };

function render() {
  const d = state.data[state.slug];
  if (!d) { main.innerHTML = `<section class="card"><p class="note">Données indisponibles.</p></section>`; return; }
  $("#team-name").textContent = d.team.name;
  main.innerHTML = RENDER[state.tab](d);
  bindTips(main);
  main.querySelectorAll("[data-player]").forEach((tr) => tr.addEventListener("click", () => {
    state.player = Number(tr.dataset.player); render(); $("#player-detail")?.scrollIntoView({ behavior: "smooth", block: "start" });
  }));
  $("#season")?.addEventListener("change", (e) => { state.season = e.target.value; state.player = null; render(); });
  $("#confirmed")?.addEventListener("change", (e) => { state.confirmedOnly = e.target.checked; render(); });
}

async function loadTeam(slug) {
  const base = `data/${slug}/`;
  const [diagnosis, upcoming, ratings, events, verdicts, matches] = await Promise.all(
    ["diagnosis", "upcoming", "ratings", "events", "verdicts", "matches"].map((n) => getJSON(`${base}${n}.json`)));
  state.data[slug] = { team: state.teams.find((t) => t.slug === slug), diagnosis, upcoming, ratings, events, verdicts, matches };
}

async function start() {
  const index = await getJSON("data/index.json");
  if (!index || !index.teams?.length) { $("#updated").textContent = "Aucune donnée publiée pour l'instant."; return; }
  state.teams = index.teams;
  const meta = index.meta || {};
  const age = meta.updated_at ? (Date.now() - new Date(meta.updated_at)) / 3600e3 : null;
  $("#updated").innerHTML = `Dernière collecte : ${dateTime(meta.updated_at)}`
    + (age !== null && age > 3 ? ` <span class="err">· données vieilles de ${Math.round(age)} h, la collecte semble arrêtée</span>` : "")
    + ((meta.errors || []).length ? ` <span class="err">· ${meta.errors.length} erreur(s) au dernier passage : ${esc(meta.errors[0])}</span>` : "");
  const select = $("#team-select");
  select.innerHTML = state.teams.map((t) => `<option value="${esc(t.slug)}">${esc(t.name)}</option>`).join("");
  select.hidden = state.teams.length < 2;
  select.addEventListener("change", async () => { state.slug = select.value; state.player = null; state.season = null; if (!state.data[state.slug]) await loadTeam(state.slug); render(); });
  $("#tabs").addEventListener("click", (e) => {
    const b = e.target.closest("button[data-tab]"); if (!b) return;
    state.tab = b.dataset.tab;
    document.querySelectorAll("#tabs button").forEach((x) => x.setAttribute("aria-selected", String(x === b)));
    render(); window.scrollTo({ top: 0 });
  });
  state.slug = state.teams[0].slug;
  await loadTeam(state.slug);
  render();
}

start();

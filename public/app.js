"use strict";
// Site statique : lit les fichiers JSON produits par la collecte et les dessine.
// Tout texte venant des données est échappé avant affichage.

const $ = (s, el = document) => el.querySelector(s);
const main = $("#main"), tip = $("#tip");
const state = { teams: [], slug: null, tab: "equipes", data: {}, player: null, season: null, confirmedOnly: false, pos: "all", sort: "buts", seasonYear: null };
let uid = 0;

const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (ch) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[ch]));
const na = (v, suffix = "") => (v === null || v === undefined || v === "" ? "N/A" : esc(v) + suffix);
const safeLink = (u) => (/^https?:\/\//.test(u || "") ? esc(u) : "#");
const fmt = (iso, opts) => (iso ? new Intl.DateTimeFormat("fr-FR", { timeZone: "Europe/Paris", ...opts }).format(new Date(iso)) : "N/A");
const dateTime = (iso) => fmt(iso, { weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
const day = (iso) => fmt(iso, { day: "numeric", month: "short" });
// Motif d'absence en français, et virgule décimale : les fiches déjà calculées gardent l'ancien texte des fournisseurs.
const PARTS_FR = [["cruciate", "ligament croisé du genou"], ["acl", "ligament croisé du genou"], ["meniscus", "ménisque"], ["knee", "genou"],
  ["hamstring", "ischio-jambiers"], ["achilles", "tendon d'Achille"], ["ankle", "cheville"], ["calf", "mollet"], ["thigh", "cuisse"],
  ["groin", "aine"], ["adductor", "adducteurs"], ["hip", "hanche"], ["foot", "pied"], ["toe", "orteil"], ["heel", "talon"], ["leg", "jambe"],
  ["back", "dos"], ["shoulder", "épaule"], ["collarbone", "clavicule"], ["rib", "côte"], ["head", "tête"], ["concussion", "commotion"],
  ["hand", "main"], ["wrist", "poignet"], ["arm", "bras"], ["muscle", "muscle"]];
const WHOLE_FR = [["red card", "suspendu (carton rouge)"], ["yellow card", "suspendu (cumul de cartons jaunes)"], ["suspen", "suspendu"],
  ["illness", "malade"], ["virus", "malade"], ["surgery", "opération"], ["inactive", "hors du groupe"],
  ["loan", "prêté par l'adversaire : ne peut pas jouer ce match"], ["personal", "raisons personnelles"], ["national", "retenu en sélection"],
  ["knock", "coup"], ["fitness", "manque de condition"], ["unknown", "motif non précisé"]];
function reasonFr(text) {
  if (!text) return "motif non précisé";
  const [base, tail] = String(text).split(", retour prévu le ");
  const low = " " + base.toLowerCase() + " ";
  let out = (WHOLE_FR.find(([en]) => low.includes(en)) || [])[1];
  if (!out) {
    const part = (PARTS_FR.find(([en]) => low.includes(en)) || [])[1];
    const kind = /broken|fractur/.test(low) ? "fracture" : /tear|ruptur/.test(low) ? "rupture" : "blessure";
    out = part ? (part === "muscle" && kind === "blessure" ? "blessure musculaire" : `${kind} : ${part}`)
      : /injur|problem|strain/.test(low) ? "blessure (sans précision)" : base.trim();
  }
  if (tail) { const [y, m, d] = tail.split("-"); out += `, retour prévu le ${d && m ? `${d}/${m}/${y}` : tail}`; }
  return out;
}
const commaFr = (t) => String(t ?? "").replace(/(\d)\.(\d)/g, "$1,$2");
// Un joueur qui marque dans deux compétitions apparaît deux fois dans les listes : on additionne ses buts.
const topScorers = (list, n = 4) => { const by = new Map();
  for (const s of list || []) by.set(s.player, (by.get(s.player) || 0) + (s.goals || 0));
  return [...by].map(([player, goals]) => ({ player, goals })).sort((a, b) => b.goals - a.goals).slice(0, n); };
const fr = (n, d = 1) => (n === null || n === undefined ? "N/A" : Number(n).toLocaleString("fr-FR", { maximumFractionDigits: d }));
const pill = (kind, label, icon = "") => `<span class="pill ${kind}">${icon}${esc(label)}</span>`;
const conf = (c) => (c ? pill("", "confiance " + c) : "");
const seq = (s) => (s ? `<span class="seq">${[...s].map((r) => `<i class="${esc(r)}">${esc(r)}</i>`).join("")}</span>` : `<span class="sub">N/A</span>`);
// « Les deux marquent » : l'indicateur principal des matchs. 1 = oui (vert), 0 = non (rouge).
const seqB = (s) => (s ? `<span class="seq" aria-label="${[...s].filter((r) => r === "1").length} fois sur ${s.length} les deux équipes ont marqué">${[...s].map((r) => (r === "1" ? `<i class="oui">✓</i>` : `<i class="non">✗</i>`)).join("")}</span>` : `<span class="sub">N/A</span>`);
// Seuils vérifiés sur les saisons rejouées : sous 50 %, les deux marquent moins d'une fois sur deux ; au-dessus de 60 %, environ 6 fois sur 10.
const openness = (v) => (Math.round(v) >= 60 ? "match ouvert" : Math.round(v) >= 50 ? "plutôt oui" : "plutôt non");
const winBar = (w) => `<div class="mini"><i style="flex:${w.home};background:var(--blue)"></i><i style="flex:${w.draw};background:var(--gray)"></i><i style="flex:${w.away};background:var(--orange)"></i></div>`;
const bttsBar = (v) => `<div class="mini"><i style="flex:${v};background:var(--green)"></i><i style="flex:${100 - v};background:var(--red)"></i></div>`;
const signed = (n) => (n === null || n === undefined ? "N/A" : (n > 0 ? "+" : "") + n);
const SHORTS = {};   // nom complet -> nom court officiel des équipes suivies
const short = (name) => SHORTS[name] || String(name || "").replace(/\b(FC|AC|AS|SS|SSC|US|ACF|BC|CFC|Calcio|Balompié|19\d\d)\b/g, "").replace(/\s+/g, " ").trim();
const LOCK = `<svg viewBox="0 0 12 12" fill="currentColor"><path d="M6 1a2.5 2.5 0 0 0-2.5 2.5V5H3a1 1 0 0 0-1 1v4a1 1 0 0 0 1 1h6a1 1 0 0 0 1-1V6a1 1 0 0 0-1-1h-.5V3.5A2.5 2.5 0 0 0 6 1Zm1.3 4H4.7V3.5a1.3 1.3 0 0 1 2.6 0V5Z"/></svg>`;

async function getJSON(path, timeout = 15000) {
  const ctl = new AbortController(), timer = setTimeout(() => ctl.abort(), timeout);  // jamais d'attente sans fin
  try { const r = await fetch(path, { cache: "no-store", signal: ctl.signal }); return r.ok ? await r.json() : null; } catch { return null; } finally { clearTimeout(timer); }
}

// ---------- infobulle ----------
let tipMuted = null;  // élément sur lequel on vient de cliquer : son infobulle reste cachée jusqu'à ce que la souris le quitte
function hideTip() { tip.hidden = true; }
function bindTips(root) {
  root.querySelectorAll("[data-tip]").forEach((el) => {
    el.addEventListener("pointermove", (e) => {
      if (tipMuted === el || e.pointerType === "touch") return;
      tip.textContent = el.dataset.tip; tip.hidden = false;
      tip.style.left = Math.max(8, Math.min(e.clientX + 14, window.innerWidth - tip.offsetWidth - 8)) + "px";
      tip.style.top = Math.min(e.clientY + 16, window.innerHeight - tip.offsetHeight - 8) + "px";
    });
    el.addEventListener("pointerleave", () => { hideTip(); if (tipMuted === el) tipMuted = null; });
  });
}
// Un clic, un défilement ou un changement de page ferme toujours l'infobulle : l'élément survolé peut avoir disparu sans prévenir.
document.addEventListener("pointerdown", (e) => { tipMuted = e.target.closest?.("[data-tip]") || null; hideTip(); }, true);
document.addEventListener("scroll", hideTip, { capture: true, passive: true });
window.addEventListener("blur", hideTip);

// ---------- graphiques ----------
function ring(value, { size = 96, stroke = 10, color = "var(--blue)", text, sub = "", tipText = "", prev } = {}) {
  const r = (size - stroke) / 2, has = value !== null && value !== undefined, fs = Math.round(size * 0.27), c = size / 2;
  const v = has ? Math.max(0.5, Math.min(100, value)) : 0, hasPrev = has && prev !== null && prev !== undefined;
  const seg = (from, len, col, extra = "") => (len <= 0 ? "" : `<circle class="arc" cx="${c}" cy="${c}" r="${r}" fill="none" stroke="${col}" stroke-width="${stroke}" pathLength="100" stroke-dashoffset="${-from}" style="--len:${len}" ${extra}/>`);
  // Avec une valeur de la veille : la partie déjà acquise est en foncé, le gain en couleur vive, la perte en clair.
  const dark = `color-mix(in srgb, ${color} 58%, #000)`, p = hasPrev ? Math.max(0, Math.min(100, prev)) : null;
  const arcs = !has ? "" : !hasPrev
    ? `<circle class="arc" cx="${c}" cy="${c}" r="${r}" fill="none" stroke="${color}" stroke-width="${stroke}" stroke-linecap="round" pathLength="100" style="--len:${v}"/>`
    : seg(0, Math.min(v, p), dark) + seg(p, v - p, color) + seg(v, p - v, color, 'stroke-opacity="0.25"');
  return `<div class="ring" style="width:${size}px;height:${size}px" ${tipText ? `data-tip="${esc(tipText)}"` : ""}>
    <svg width="${size}" height="${size}" viewBox="0 0 ${size} ${size}">
      <circle class="track" cx="${c}" cy="${c}" r="${r}" fill="none" stroke-width="${stroke}"/>${arcs}
    </svg>
    <div class="mid"><div><b style="font-size:${fs}px">${has ? esc(text ?? Math.round(value)) : "N/A"}</b>${sub ? `<span>${esc(sub)}</span>` : ""}</div></div></div>`;
}

function donut(parts, center, sub) {
  // parts : [{value, color, tip}] en pourcentage, total 100
  const size = 190, stroke = 22, r = (size - stroke) / 2, gap = 1.4;
  let start = 0;
  const arcs = parts.map((p) => {
    const len = Math.max(0.1, p.value - gap), s = start + gap / 2; start += p.value;
    return `<circle class="arc" cx="${size / 2}" cy="${size / 2}" r="${r}" fill="none" stroke="${p.color}" stroke-width="${stroke}" pathLength="100"
      stroke-dashoffset="${-s}" style="--len:${len}" data-tip="${esc(p.tip)}"/>`;
  }).join("");
  return `<div class="ring" style="width:${size}px;height:${size}px"><svg width="${size}" height="${size}" viewBox="0 0 ${size} ${size}">
    <circle class="track" cx="${size / 2}" cy="${size / 2}" r="${r}" fill="none" stroke-width="${stroke}"/>${arcs}</svg>
    <div class="mid"><div><b style="font-size:44px">${esc(center)}</b><span>${esc(sub)}</span></div></div></div>`;
}

function smooth(pts) {
  // Courbe lissée passant par tous les points (Catmull-Rom vers Bézier), sans dépasser les valeurs.
  if (pts.length < 2) return pts.length ? `M${pts[0][0]},${pts[0][1]}` : "";
  let d = `M${pts[0][0].toFixed(1)},${pts[0][1].toFixed(1)}`;
  for (let i = 0; i < pts.length - 1; i++) {
    const p0 = pts[Math.max(0, i - 1)], p1 = pts[i], p2 = pts[i + 1], p3 = pts[Math.min(pts.length - 1, i + 2)];
    const lo = Math.min(p1[1], p2[1]), hi = Math.max(p1[1], p2[1]), clamp = (y) => Math.max(lo, Math.min(hi, y));
    d += `C${(p1[0] + (p2[0] - p0[0]) / 6).toFixed(1)},${clamp(p1[1] + (p2[1] - p0[1]) / 6).toFixed(1)} ${(p2[0] - (p3[0] - p1[0]) / 6).toFixed(1)},${clamp(p2[1] - (p3[1] - p1[1]) / 6).toFixed(1)} ${p2[0].toFixed(1)},${p2[1].toFixed(1)}`;
  }
  return d;
}

function areaChart(points, { max, min = 0, color = "var(--blue)", mid = null, height = 220, bars = null } = {}) {
  // points : [{label, value|null, tip}] ; bars (facultatif) : [{value, color}] dessinés sous la courbe
  if (!points.some((p) => p.value !== null)) return `<p class="note">Pas encore de données à tracer.</p>`;
  const W = 720, L = 30, R = 14, T = 14, barH = bars ? 84 : 0, B = 26 + barH, H = height + barH, id = "g" + ++uid;
  const x = (i) => L + (points.length === 1 ? (W - L - R) / 2 : (i * (W - L - R)) / (points.length - 1));
  const y = (v) => T + (H - T - B) * (1 - (v - min) / (max - min)), base = H - B;
  const segs = []; let cur = [];
  points.forEach((p, i) => { if (p.value === null) { if (cur.length) segs.push(cur); cur = []; } else cur.push([x(i), y(p.value)]); });
  if (cur.length) segs.push(cur);
  const step = Math.ceil(points.length / 7), bw = Math.max(3, Math.min(18, ((W - L - R) / points.length) * 0.62));
  const bmax = bars ? Math.min(4, Math.max(1, ...bars.map((b) => Math.abs(b.value)))) : 1,  // au-delà de 4 buts d'écart, la barre est plafonnée
     bmid = base + 12 + barH / 2 - 6;
  return `<svg class="chart" viewBox="0 0 ${W} ${H}" role="img" aria-label="Évolution dans le temps">
    <defs><linearGradient id="${id}" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="${color}" stop-opacity="0.34"/><stop offset="1" stop-color="${color}" stop-opacity="0"/></linearGradient></defs>
    ${[min, (min + max) / 2, max].map((t) => `<line class="gridline" x1="${L}" x2="${W - R}" y1="${y(t)}" y2="${y(t)}" ${t === mid ? 'stroke-dasharray="4 4"' : ""}/><text x="${L - 8}" y="${y(t) + 4}" text-anchor="end">${t}</text>`).join("")}
    ${segs.map((s) => `<path class="fade" d="${smooth(s)}L${s[s.length - 1][0]},${base}L${s[0][0]},${base}Z" fill="url(#${id})"/>
      <path class="draw" d="${smooth(s)}" pathLength="1" fill="none" stroke="${color}" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"/>`).join("")}
    ${bars ? `<line class="gridline" x1="${L}" x2="${W - R}" y1="${bmid}" y2="${bmid}"/>` + bars.map((b, i) => {
      const h = b.value === 0 ? 3 : (Math.min(bmax, Math.abs(b.value)) / bmax) * (barH / 2 - 4);
      return `<rect class="fade" x="${x(i) - bw / 2}" y="${b.value > 0 ? bmid - h : b.value < 0 ? bmid : bmid - 1.5}" width="${bw}" height="${h}" rx="${Math.min(3, bw / 2)}" fill="${b.color}"/>`;
    }).join("") : ""}
    ${points.map((p, i) => `<g><rect class="hit" x="${x(i) - (W - L - R) / points.length / 2}" y="0" width="${(W - L - R) / points.length}" height="${H - 22}" data-tip="${esc(p.tip)}"/>
      <g class="guide"><line x1="${x(i)}" x2="${x(i)}" y1="${T}" y2="${H - 26}" stroke="var(--text3)" stroke-width="1"/>
      ${p.value === null ? "" : `<circle cx="${x(i)}" cy="${y(p.value)}" r="5.5" fill="${color}" stroke="var(--card)" stroke-width="3"/>`}</g></g>`).join("")}
    ${points.map((p, i) => (i % step ? "" : `<text x="${x(i)}" y="${H - 6}" text-anchor="middle">${esc(p.label)}</text>`)).join("")}
  </svg>`;
}

function sparkline(values) {
  const v = values.filter((n) => n !== null);
  if (v.length < 2) return "";
  const W = 84, H = 26, pts = v.map((n, i) => [3 + (i * (W - 6)) / (v.length - 1), 3 + (H - 6) * (1 - n / 100)]);
  return `<svg class="spark" viewBox="0 0 ${W} ${H}"><path d="${smooth(pts)}" fill="none" stroke="var(--blue)" stroke-width="2" stroke-linecap="round"/>
    <circle cx="${pts[pts.length - 1][0]}" cy="${pts[pts.length - 1][1]}" r="2.6" fill="var(--blue)"/></svg>`;
}

function radar(axes) {
  const S = 620, C = S / 2, Rr = 190, n = axes.length, id = "g" + ++uid;
  const pt = (i, v) => { const a = -Math.PI / 2 + (2 * Math.PI * i) / n; return [C + Math.cos(a) * Rr * (v / 100), C + Math.sin(a) * Rr * (v / 100)]; };
  const ringPts = (v) => axes.map((_, i) => pt(i, v).map((z) => z.toFixed(1)).join(",")).join(" ");
  // Le tracé ne relie que les critères mesurés : un N/A n'est pas un zéro.
  const poly = axes.map((a, i) => (a.value === null ? null : pt(i, a.value).map((z) => z.toFixed(1)).join(","))).filter(Boolean).join(" ");
  return `<svg class="chart" viewBox="0 0 ${S} ${S}" role="img" aria-label="Radar des 16 critères">
    <defs><radialGradient id="${id}"><stop offset="0" stop-color="var(--blue)" stop-opacity="0.08"/><stop offset="1" stop-color="var(--blue)" stop-opacity="0.42"/></radialGradient></defs>
    ${[25, 50, 75, 100].map((v) => `<polygon points="${ringPts(v)}" fill="${v === 100 ? "var(--card2)" : "none"}" fill-opacity="0.5" stroke="${v === 50 ? "var(--text3)" : "var(--hair)"}" ${v === 50 ? 'stroke-dasharray="5 5"' : ""}/>`).join("")}
    ${axes.map((_, i) => { const [x, y] = pt(i, 100); return `<line class="gridline" x1="${C}" y1="${C}" x2="${x}" y2="${y}"/>`; }).join("")}
    <g class="radar-poly"><polygon points="${poly}" fill="url(#${id})" stroke="var(--blue)" stroke-width="3" stroke-linejoin="round"/>
    ${axes.map((a, i) => { if (a.value === null) return ""; const [x, y] = pt(i, a.value); return `<circle cx="${x}" cy="${y}" r="5" fill="var(--blue)" stroke="var(--card)" stroke-width="2.5"/>`; }).join("")}</g>
    ${axes.map((a, i) => {
      const [lx, ly] = pt(i, 113), anchor = Math.abs(lx - C) < 14 ? "middle" : lx > C ? "start" : "end";
      return `<text x="${lx}" y="${ly}" text-anchor="${anchor}" style="font-size:13px;font-weight:600;fill:var(--text2)">${esc(a.label)}</text>
        <text x="${lx}" y="${ly + 16}" text-anchor="${anchor}" style="font-size:13px;font-weight:700;fill:${a.value === null ? "var(--text3)" : "var(--text)"}">${a.value === null ? "N/A" : a.value}</text>
        <circle cx="${lx}" cy="${ly + 4}" r="30" fill="transparent" data-tip="${esc(a.tip)}"/>`;
    }).join("")}
  </svg>`;
}

// Évolution depuis la veille : flèche et écart. lowerIsBetter inverse la couleur (buts encaissés).
function trendMark(now, before, digits = 1, lowerIsBetter = false) {
  if (now === null || now === undefined || before === null || before === undefined) return "";
  const d = Math.round((now - before) * 10 ** digits) / 10 ** digits;
  if (d === 0) return `<small class="dl flat">=</small>`;
  const good = lowerIsBetter ? d < 0 : d > 0;
  return `<small class="dl ${good ? "up" : "down"}">${d > 0 ? "▲" : "▼"} ${fr(Math.abs(d), digits)}</small>`;
}
function ydayOf(d) {
  const days = d?.history?.days || [], today = new Date().toISOString().slice(0, 10);
  const y = [...days].reverse().find((x) => x.date < today) || null, last = days[days.length - 1];
  if (!y || y.method === last.method) return y;
  // La formule a changé entre-temps : comparer les notes de forme et de motivation n'aurait pas de sens.
  const m = {};
  Object.entries(y.matches || {}).forEach(([k, v]) => { m[k] = { ...v, probs: null, form: null, motivation: null, cmp_form: null, cmp_motivation: null }; });
  return { ...y, form: null, motivation: null, form_parts: null, motivation_parts: null, matches: m, methodChanged: true };
}

function tape(rows, a, b) {
  return `<div class="key"><span>${esc(a)}</span><span>${esc(b)}</span></div><div class="tape">${rows.map((r) => {
    const max = Math.max(r.team ?? 0, r.opp ?? 0, r.teamPrev ?? 0, r.oppPrev ?? 0, 0.0001), w = (v) => (v === null || v === undefined ? 0 : Math.max(3, (100 * v) / max));
    // Barre : foncé = niveau d'hier, vif = gain, clair = perte.
    const bar = (v, pv, col) => (pv === null || pv === undefined || v === null || v === undefined) ? `<i style="width:${w(v)}%"></i>`
      : `<i style="width:${Math.min(w(v), w(pv))}%;background:color-mix(in srgb, ${col} 58%, #000)"></i>` + (v > pv ? `<i style="width:${w(v) - w(pv)}%;background:${col}"></i>` : "") + (pv > v ? `<i style="width:${w(pv) - w(v)}%;background:${col};opacity:0.28"></i>` : "");
    return `<div data-tip="${esc(r.label)} · ${esc(a)} ${fr(r.team, 2)} · ${esc(b)} ${fr(r.opp, 2)}${r.teamPrev != null ? ` · hier ${fr(r.teamPrev, 2)} et ${fr(r.oppPrev, 2)}` : ""}"><div class="l">${esc(r.label)}</div><div class="b">
      <b>${fr(r.team, 2)}${trendMark(r.team, r.teamPrev, 2, r.lower)}</b><div class="h left seg">${bar(r.team, r.teamPrev, "var(--blue)")}</div><div class="h right seg">${bar(r.opp, r.oppPrev, "var(--orange)")}</div><b>${fr(r.opp, 2)}${trendMark(r.opp, r.oppPrev, 2, r.lower)}</b></div></div>`;
  }).join("")}</div>`;
}

function heat(grid, homeName, awayName) {
  const max = Math.max(...grid.flat()), top = max;
  let k = 0;
  return `<div class="heat"><div class="ax"></div>${[0, 1, 2, 3, 4].map((a) => `<div class="ax">${a}</div>`).join("")}
    ${grid.map((row, h) => `<div class="ax">${h}</div>` + row.map((p, a) => `<div class="cell ${p / max > 0.55 ? "hi" : ""} ${p === top ? "best" : ""}" style="--p:${Math.round((100 * p) / max)};--k:${k++}"
      data-tip="${esc(homeName)} ${h} – ${a} ${esc(awayName)} : ${fr(p)} %">${p >= 1 ? fr(p, 0) : ""}</div>`).join("")).join("")}</div>
    <p class="fine">Lignes : buts de ${esc(homeName)}. Colonnes : buts de ${esc(awayName)}. Valeurs en %, score le plus probable encadré.</p>`;
}

function hbars(rows, { max = 100, median = false } = {}) {
  return `<div class="hbars">${rows.map((r, k) => `<div class="hbar" ${r.tip ? `data-tip="${esc(r.tip)}"` : ""}>
    <div class="n">${esc(r.label)}${r.sub ? `<small>${esc(r.sub)}</small>` : ""}</div>
    <div class="t" style="--k:${k}">${(r.parts || []).map((p) => `<i style="width:${Math.max(0, (100 * p.value) / max)}%;background:${p.color}"></i>`).join("")}${median ? "<u></u>" : ""}</div>
    <b>${esc(r.value)}</b></div>`).join("")}</div>`;
}

// ---------- blocs communs ----------
function narrative(n, lead, fields) {
  if (!n || !n.available) return `<p class="note">Texte d'analyse indisponible${n && n.reason ? " : " + esc(n.reason) : ""}.</p>`;
  return `<div class="eyebrow">${pill("opinion", "Opinion IA")} ${conf(n.confiance)} <span>rédigé ${dateTime(n.generated_at)}</span></div>
    ${n[lead] ? `<p class="quote">${esc(n[lead])}</p>` : ""}
    ${n.confiance_note ? `<p class="fine">${esc(n.confiance_note)}</p>` : ""}
    <div class="prose">${fields.map(([k, label]) => (n[k] ? `<h3>${esc(label)}</h3><p>${esc(n[k])}</p>` : "")).join("")}</div>`;
}

function eventRow(e) {
  const ok = e.confirmed ?? e.confirme, impact = e.impact;
  const src = (e.sources || []).slice(0, 4).map((s) => `<a href="${safeLink(s.link)}" target="_blank" rel="noopener noreferrer">${esc(s.media || s.domain)}</a> (${esc(s.reliability)}, ${day(s.published_at)})`).join(" · ");
  return `<div class="event ${ok ? "ok" : ""} ${!ok && impact === "fort" ? "fort" : ""}"><i></i><div>
    <div class="h">${ok ? pill("ok", "Confirmé") : pill("no", "Non confirmé")} ${pill("", "impact " + impact)} ${pill("", e.category || e.categorie)}</div>
    <div class="s">${esc(e.summary_fr || e.resume)}</div>
    ${e.decision ? `<div class="m"><b>Décision :</b> ${esc(e.decision)}</div>` : ""}
    ${e.why_fr || e.pourquoi ? `<div class="m">${esc(e.why_fr || e.pourquoi)}</div>` : ""}
    <div class="m">${esc(e.reliability || e.fiabilite)}${src ? " · " + src : ""}${e.source_count > 4 ? ` et ${e.source_count - 4} autres` : ""}</div></div></div>`;
}

function standingCard(s, i) {
  if (!s) return "";
  const league = s.teams <= 24;
  const zones = league
    ? [[4, "var(--blue)", "Ligue des champions"], [2, "var(--teal)", "Europe"], [s.teams - 9, "var(--gray)", ""], [3, "var(--red)", "Relégation"]]
    : [[8, "var(--blue)", "Qualifié direct"], [16, "var(--teal)", "Barrages"], [s.teams - 24, "var(--red)", "Éliminé"]];
  const x = ((s.position - 0.5) / s.teams) * 100;
  return `<section class="card c6" style="--i:${i}"><div class="eyebrow">${esc(s.competition)} ${pill("fait", "Fait")}</div>
    <div class="row" style="align-items:flex-end;justify-content:space-between">
      <div class="big">${s.position}<small>e sur ${s.teams}</small></div>
      <div style="text-align:right"><div class="big" style="font-size:2rem">${s.points}<small>pts</small></div><div class="sub num">${s.won} V · ${s.draw} N · ${s.lost} D · ${signed(s.goal_difference)}</div></div>
    </div>
    <div class="track-pos" data-tip="${s.position}e sur ${s.teams}">${zones.map(([n, c]) => `<span style="flex:${n};background:${c}"></span>`).join("")}<em style="--x:${x}%"></em></div>
    <div class="zones">${zones.filter((z) => z[2]).map(([, c, l]) => `<span><i style="background:${c}"></i>${esc(l)}</span>`).join("")}</div>
    <div class="gaps">${Object.entries(s.points_gap || {}).map(([k, v]) => `<div><b>${signed(v)} pt</b>${esc(k)}</div>`).join("")}</div></section>`;
}

function seasonRows(matches, fdId) {
  return (matches?.matches || []).filter((m) => m.status === "FINISHED" && m.score && m.score.home !== null).map((m) => {
    const home = m.home.id === fdId, gf = home ? m.score.home : m.score.away, ga = home ? m.score.away : m.score.home;
    return { date: m.utc_date, opp: home ? m.away.name : m.home.name, home, gf, ga, pts: gf > ga ? 3 : gf === ga ? 1 : 0, comp: m.competition, res: gf > ga ? "V" : gf === ga ? "N" : "D" };
  });
}

function nextMatch(d) { return (d.upcoming || []).find((p) => new Date(p.kickoff) > Date.now() - 2.5 * 3600e3); }

function countdown(iso) {
  const ms = new Date(iso) - Date.now();
  if (ms <= 0) return "maintenant";
  const h = Math.floor(ms / 3600e3), dd = Math.floor(h / 24);
  return dd ? `${dd} j ${h % 24} h` : h ? `${h} h ${Math.floor((ms % 3600e3) / 60e3)} min` : `${Math.floor(ms / 60e3)} min`;
}

function probs(p) {
  const m = p.facts?.model;
  if (!m?.available) return null;
  return { team: p.home ? m.home_win : m.away_win, draw: m.draw, opp: p.home ? m.away_win : m.home_win };
}

function probDonut(p, team) {
  const y = ydayOf(state.data[state.slug])?.matches?.[p.key]?.probs || [null, null, null];
  const pr = probs(p), fav = pr.team >= pr.opp && pr.team >= pr.draw ? ["team", short(team.name)] : pr.opp >= pr.draw ? ["opp", short(p.opponent)] : ["draw", "Match nul"];
  return `<div class="row">${donut([
    { value: pr.team, color: "var(--blue)", tip: `Victoire ${team.name} : ${fr(pr.team)} %` },
    { value: pr.draw, color: "var(--gray)", tip: `Match nul : ${fr(pr.draw)} %` },
    { value: pr.opp, color: "var(--orange)", tip: `Victoire ${p.opponent} : ${fr(pr.opp)} %` }], Math.round(pr[fav[0]]) + " %", fav[1])}
    <div class="legend3 grow">
      <div><i style="background:var(--blue)"></i><span>Victoire ${esc(short(team.name))}</span><b>${fr(pr.team)} %${trendMark(pr.team, y[0])}</b></div>
      <div><i style="background:var(--gray)"></i><span>Match nul</span><b>${fr(pr.draw)} %${trendMark(pr.draw, y[1]).replace(/dl (up|down)/, "dl flat")}</b></div>
      <div><i style="background:var(--orange)"></i><span>Victoire ${esc(short(p.opponent))}</span><b>${fr(pr.opp)} %${trendMark(pr.opp, y[2], 1, true)}</b></div>
      ${y[0] === null ? `<p class="fine">L'évolution s'affichera dès que ce match aura deux jours de suivi.</p>` : `<p class="fine">Flèches : évolution depuis hier, vue du côté de ${esc(short(team.name))}.</p>`}
    </div></div>`;
}

// ---------- Diagnostic ----------
function renderDiagnostic(d) {
  const diag = d.diagnosis;
  if (!diag) return `<section class="card"><p class="note">Diagnostic pas encore disponible.</p></section>`;
  const f = diag.facts, st = f.staff || {}, rows = seasonRows(d.matches, d.team.fd_id), nm = nextMatch(d);
  const c14 = st.criterion_14_coach_motivation || {}, c15 = st.criterion_15_assistant_motivation || {};
  const last5 = (f.form_last5?.detail || []);
  const pts = rows.map((r, i) => {
    const last = rows.slice(Math.max(0, i - 4), i + 1), sum = last.reduce((a, b) => a + b.pts, 0);
    return { label: day(r.date), value: i < 4 ? null : sum, tip: `${day(r.date)} · ${r.home ? "domicile" : "extérieur"} · ${short(r.opp)} ${r.gf}-${r.ga} (${r.comp})${i < 4 ? "" : ` · ${sum} pts sur 5 matchs`}` };
  });
  const bars = rows.map((r) => ({ value: r.gf - r.ga, color: r.res === "V" ? "var(--green)" : r.res === "D" ? "var(--red)" : "var(--gray)" }));
  const sc = {};
  (f.scorers || []).forEach((s) => { const o = (sc[s.player] ||= { goals: 0, assists: 0 }); o.goals += s.goals || 0; o.assists += s.assists || 0; });
  const scorers = Object.entries(sc).sort((a, b) => b[1].goals - a[1].goals || b[1].assists - a[1].assists).slice(0, 8);
  const smax = Math.max(1, ...scorers.map(([, v]) => v.goals + v.assists));
  let i = 0;
  const alerts = [...(nm?.facts?.breaking || []), ...(f.breaking || []).filter((b) => !(nm?.facts?.breaking || []).some((x) => x.key && x.key === b.key))];
  // Ordre : ce qui change une décision d'abord (alertes, prochain match, notes), le détail ensuite.
  const me = state.teams.find((t) => t.slug === state.slug) || {}, sm = me.summary || {};
  // Comparaison avec la veille : dernière journée enregistrée avant aujourd'hui.
  const days = (d.history?.days || []).filter((x, _, all) => x.method === all[all.length - 1].method), yday = ydayOf(d);
  return `${state.teams.find((t) => t.slug === state.slug)?.summary?.depth?.level !== "complète" ? depthCard(state.teams.find((t) => t.slug === state.slug)?.summary?.depth) : ""}${qualityCard(f.quality, f.style, d.team.name, 1)}
  <section class="card teamhead" style="--i:${i++};${band(sm.colors)}">${crest(d.team.fd_id, d.team.name, 68)}<div><h2>${esc(d.team.name)}</h2>
    <p>${sm.standing ? `${esc(sm.standing.competition)} · ${sm.standing.position}e sur ${sm.standing.teams} · ${sm.standing.points} pts` : "Classement national N/A"}${st.coach ? ` · entraîneur ${esc(st.coach)}` : ""}</p></div></section>
  ${breakingBanner(alerts, i++)}
  ${nm ? `<section class="card tap" style="--i:${i++}" data-goto="matchs"><div class="eyebrow">Prochain match · ${esc(nm.competition)} ${nm.frozen ? pill("frozen", "Analyse figée", LOCK) : pill("", "gel dans " + countdown(nm.freeze_at))}</div>
      <div class="row" style="justify-content:space-between"><div class="grow"><div class="vs">${esc(short(nm.home ? d.team.name : nm.opponent))} <span>–</span> ${esc(short(nm.home ? nm.opponent : d.team.name))}</div>
        <p class="sub">${dateTime(nm.kickoff)} · ${nm.home ? "à domicile" : "à l'extérieur"} · touche pour l'analyse complète</p></div>
        ${probs(nm) ? `<div class="row" style="gap:14px">${ring(probs(nm).team, { size: 84, text: Math.round(probs(nm).team) + "%", sub: "victoire", tipText: "Estimation du modèle, à 90 minutes" })}</div>` : `<span class="pill">probabilités N/A</span>`}
      </div></section>` : ""}
  ${changesCard(d, i++)}
  <section class="card c6" style="--i:${i++}">${scoreBlock(f.form_score, { eyebrow: "Note de forme globale", title: "Forme de l'équipe", sub: "Cinq volets réunis en une note : résultats, efficacité, jeu sur les 16 critères, mental et physique.", prev: f.form_score?.before_last?.value ?? null, prevLabel: f.form_score?.before_last ? `avant le dernier match (${f.form_score.before_last.match})` : null, prevParts: null, trend: days.map((x) => ({ label: day(x.date), value: x.form ?? null, tip: `${day(x.date)} : forme ${x.form ?? "N/A"}` })) })}</section>
  <section class="card c6" style="--i:${i++}">${f.motivation_next ? scoreBlock(f.motivation_next, { eyebrow: "Motivation · prochain match", title: `Envie de gagner contre ${short(f.motivation_next.opponent)}`, sub: "Enjeu réel du match, place dans le calendrier, déclarations, confiance, fraîcheur et envie sur le terrain. On mesure ce qui rend la motivation probable, pas la motivation elle-même.", prev: yday?.motivation ?? null, prevParts: yday?.motivation_parts ?? null }) : `<div class="eyebrow">Motivation · prochain match</div><p class="note">Aucun match à venir connu.</p>`}</section>
  ${outlookCard(f.season_outlook, i++)}
  <section class="card c8" style="--i:${i++}">${narrative(diag.narrative, "conclusion_fr", [["forme_fr", "Forme"], ["points_forts_fr", "Points forts"], ["points_faibles_fr", "Points faibles"], ["contexte_fr", "Contexte"]])}</section>
  <section class="card c4" style="--i:${i++}"><div class="eyebrow">5 derniers matchs ${pill("fait", "Fait")}</div>
    <div class="big">${na(f.form_last5?.points)}<small>pts sur 15</small></div>
    <div class="last5">${last5.map((r) => `<div class="${esc(r.result)}" data-tip="${day(r.date)} · ${esc(r.competition)} · ${r.home ? "domicile" : "extérieur"}"><b>${r.goals_for}-${r.goals_against}</b><span>${esc(short(r.opponent))}</span></div>`).join("")}</div>
    <h3>Domicile</h3>${seq(f.form_home_last5?.sequence)}<h3>Extérieur</h3>${seq(f.form_away_last5?.sequence)}
    <p class="fine">Hors coupe nationale, non couverte par la source gratuite.</p></section>
  <section class="card" style="--i:${i++}"><div class="eyebrow">Blessés, suspendus, problèmes internes</div>
    ${[...(f.absences || []), ...(f.internal_issues || [])].map(eventRow).join("") || `<p class="note">Aucune information de ce type dans la presse suivie sur 14 jours. Cela ne prouve pas qu'il n'y a aucun absent.</p>`}</section>
  ${bttsCard(f.win_stats, d.team.name, i++)}
  ${winCard(f.win_stats, d.team.name, i++)}
  ${Object.values(f.standings || {}).map((s) => standingCard(s, i++)).join("")}
  <section class="card" style="--i:${i++}"><div class="eyebrow">Forme de l'équipe ${pill("fait", "Fait")}</div>
    <h2>Points pris sur 5 matchs glissants</h2><p class="sub">Maximum 15. En dessous : l'écart de buts de chaque match.</p>
    ${areaChart(pts, { max: 15, mid: 7.5, bars })}</section>
  <section class="card c6" style="--i:${i++}"><div class="eyebrow">Buteurs ${pill("fait", "Fait")}</div><h2>Buts et passes décisives</h2>
    ${scorers.length ? hbars(scorers.map(([n, v]) => ({ label: n, value: `${v.goals} + ${v.assists}`, tip: `${n} : ${v.goals} buts, ${v.assists} passes décisives`,
      parts: [{ value: v.goals, color: "var(--blue)" }, { value: v.assists, color: "color-mix(in srgb, var(--blue) 38%, transparent)" }] })), { max: smax })
      + `<p class="fine">Bleu plein : buts. Bleu clair : passes décisives. Toutes compétitions couvertes.</p>` : `<p class="note">N/A</p>`}
    ${f.players_note ? `<p class="fine">Notes des joueurs : ${esc(f.players_note)}.</p>` : ""}</section>
  <section class="card c6" style="--i:${i++}"><div class="eyebrow">Encadrement</div><h2>${na(st.coach)}</h2><p class="sub">${esc(st.coach_source || "")}</p>
    <div class="rings" style="margin-top:16px">
      <div>${ring(c14.value ?? null, { size: 104, sub: "/100", color: "var(--green)", tipText: c14.definition || c14.reason || "" })}<div class="lab">Critère 14<br>Motivation de l'entraîneur</div></div>
      <div>${ring(c15.value ?? null, { size: 104, tipText: c15.reason || "" })}<div class="lab">Critère 15<br>Motivation de l'adjoint</div></div></div>
    <p class="fine">${c14.value != null ? `Estimation, confiance ${esc(c14.confidence)} : ${c14.declarations} déclarations confirmées, ${c14.positives} positives, ${c14.negatives} négatives.` : esc(c14.reason || "")} Adjoint : ${esc(c15.reason || "N/A")}.</p></section>
  <section class="card" style="--i:${i++}"><div class="eyebrow">Impact des annonces</div><h2>Ce que chaque annonce a changé</h2>
    <p class="sub">Une annonce non confirmée ne modifie jamais l'analyse.</p>
    <details class="more"><summary>Voir les ${(f.announcements || []).length} annonces notables</summary>${(f.announcements || []).map(eventRow).join("") || `<p class="note">Aucune annonce notable.</p>`}</details>
    <p class="fine">${f.minor_announcements ?? 0} autres annonces jugées sans impact notable : rien n'a été changé. Diagnostic mis à jour ${dateTime(diag.updated_at)}. Sources : ${esc(diag.sources)}</p></section>`;
}

// ---------- Matchs à venir ----------
const perGame = (s, key) => (s && s.played ? Math.round((100 * s[key]) / s.played) / 100 : null);

const sec = (title, body, open = false) => (body ? `<details class="more sec" ${open ? "open" : ""}><summary>${title}</summary><div class="secbody">${body.replace(/^\s*<h3>[\s\S]*?<\/h3>/, "")}</div></details>` : "");

function renderMatch(p, team, i, open = i === 0) {
  const homeName = p.home ? team.name : p.opponent, awayName = p.home ? p.opponent : team.name;
  const head = `<div class="eyebrow">${esc(p.competition)} · ${dateTime(p.kickoff)} · ${p.home ? "à domicile" : "à l'extérieur"}
      ${p.frozen ? pill("frozen", "Analyse figée", LOCK) : pill("", "gel dans " + countdown(p.freeze_at))}</div>
    <div class="vs">${crest(p.home ? team.fd_id : p.opponent_fd_id, homeName, 34)}${esc(short(homeName))} <span>–</span> ${esc(short(awayName))}${crest(p.home ? p.opponent_fd_id : team.fd_id, awayName, 34)}</div>
    <p class="sub">${p.frozen ? `Figée depuis ${dateTime(p.frozen_at)}, 30 minutes avant le coup d'envoi. Dernière mise à jour ${dateTime(p.updated_at)}.` : `Modifiable jusqu'à ${dateTime(p.freeze_at)}. Dernière mise à jour ${dateTime(p.updated_at)}.`}</p>`;
  if (!p.facts) return `<section class="card" id="m-${esc(p.key)}" style="--i:${i}">${head}<p class="note" style="margin-top:14px">${esc(p.note || "Analyse indisponible.")}</p></section>`;
  const f = p.facts, m = f.model, o = f.opponent, t = f.team, fb = o.fallback;
  const xgT = m.available ? (p.home ? m.expected_goals.home : m.expected_goals.away) : null, xgO = m.available ? (p.home ? m.expected_goals.away : m.expected_goals.home) : null;
  const probsHtml = m.available ? `<p style="margin-bottom:10px">${pill("", "Estimation")} ${conf(m.confidence)} <span class="sub">à 90 minutes</span></p>${probDonut(p, team)}
    ${marketBlock(p.facts.market, homeName, awayName)}
    ${m.steps ? stepsBlock(m, homeName, awayName) : legacyNotes(m, homeName, awayName, p, team)}`
    : `<p class="note">Probabilités : N/A. ${esc(m.reason)}. ${fb?.available ? "Les deux équipes ne jouent pas dans le même championnat : leurs chiffres ne sont pas comparables par le modèle, mais le bilan de l'adversaire est affiché plus bas." : ""}</p>` + marketBlock(p.facts.market, homeName, awayName);
  const indic = m.available ? `<div class="rings">
      <div>${ring((xgT / Math.max(3, xgT, xgO)) * 100, { text: fr(xgT, 2), sub: "buts", tipText: `Buts attendus ${team.name}` })}<div class="lab">Buts attendus<br>${esc(short(team.name))}</div></div>
      <div>${ring((xgO / Math.max(3, xgT, xgO)) * 100, { text: fr(xgO, 2), sub: "buts", color: "var(--orange)", tipText: `Buts attendus ${p.opponent}` })}<div class="lab">Buts attendus<br>${esc(short(p.opponent))}</div></div>
      <div>${ring(m.over_2_5, { text: Math.round(m.over_2_5) + "%", color: "var(--teal)" })}<div class="lab">Plus de<br>2,5 buts</div></div>
      <div>${ring(m.both_score, { text: Math.round(m.both_score) + "%", color: "var(--teal)" })}<div class="lab">Les deux<br>marquent</div></div>
      <div>${ring(p.home ? m.home_clean_sheet : m.away_clean_sheet, { text: Math.round(p.home ? m.home_clean_sheet : m.away_clean_sheet) + "%", color: "var(--green)" })}<div class="lab">${esc(short(team.name))}<br>sans encaisser</div></div></div>
    <h3>Scores probables</h3>
    ${m.score_grid ? heat(m.score_grid, short(homeName), short(awayName)) : `<div class="chips">${m.likely_scores.map((s) => `<span class="chip">${s.home}-${s.away} · ${fr(s.probability)} %</span>`).join("")}</div>`}
    <p class="fine">${esc(m.adjustment ? m.method.replace(" Ne tient compte ni des absents ni de la forme récente.", " Corrigé d'après la composition officielle ; ne tient pas compte de la forme récente.") : m.method)}</p>` : "";
  const cmp = tape(t.profile ? compareRows(p) : [
    { label: "Points par match", teamPrev: pv("ppg", 0), oppPrev: pv("ppg", 1), lower: false, team: perGame(t.standing, "points"), opp: perGame(o.standing, "points") },
    { label: "Buts marqués par match", teamPrev: pv("gf", 0), oppPrev: pv("gf", 1), lower: false, team: perGame(t.standing, "goals_for"), opp: perGame(o.standing, "goals_for") },
    { label: "Buts encaissés par match", team: perGame(t.standing, "goals_against"), opp: perGame(o.standing, "goals_against") },
  ], short(team.name), short(p.opponent));
  const side = (x, isTeam) => `<div class="grow"><p class="sub" style="font-weight:600;color:${isTeam ? "var(--blue)" : "var(--orange)"}">${esc(short(isTeam ? team.name : p.opponent))}</p>
    <p class="sub">${x.standing ? `${x.standing.position}e sur ${x.standing.teams} en ${esc(x.standing.competition)} · ${x.standing.points} pts` : "Classement N/A"}</p>
    <p style="margin:8px 0 4px">${seq(x.form_last5?.sequence)}</p>
    <p class="fine" style="margin-top:4px">${(isTeam ? p.home : !p.home) ? "À domicile" : "À l'extérieur"} ${seq(x.form_venue_last5?.sequence)}</p>
    <p class="fine">Buteurs : ${topScorers(x.scorers).map((s) => `${esc(s.player)} (${s.goals})`).join(", ") || "N/A"}</p></div>`;
  const fbNote = !fb ? "" : fb.available
    ? `<p class="note">Bilan de ${esc(short(p.opponent))} en ${esc(fb.league)} tiré de <a href="${safeLink(fb.source_url)}" target="_blank" rel="noopener noreferrer">${esc(fb.source)}</a>, d'après ${fb.matches_in_table} matchs saisis, page mise à jour le ${esc(fb.page_updated || "N/A")}. Fiabilité ${esc(fb.reliability)}.</p>
       <div class="chips" style="margin:10px 0">${(fb.scores_list || []).map((r) => `<span class="chip"><span class="res ${esc(r.result)}">${r.goals_for}-${r.goals_against}</span> ${r.home ? "dom." : "ext."} ${esc(short(r.opponent))}</span>`).join("")}</div>
       <p class="fine">Résultats de la saison, sans ordre chronologique (la source ne donne pas les dates).</p>`
    : `<p class="note">Aucune statistique trouvée pour ${esc(short(p.opponent))}, même dans la source de secours : ${esc(fb.reason || "N/A")}.</p>`;
  const oppEvents = o.events === null ? `<p class="note">${esc(o.events_note)}</p>` : (o.events.map(eventRow).join("") || `<p class="note">Aucune information notable trouvée dans la presse sur l'adversaire.</p>`);
  const peek = m.available ? `Les deux marquent ${fr(m.both_score, 0)} % · ${openness(m.both_score)}` : "estimation N/A";
  const n = p.narrative;
  return `${breakingBanner(f.breaking, i)}<section class="card" id="m-${esc(p.key)}" style="--i:${i}">${head}
    <details class="more fold" ${open ? "open" : ""}><summary><span>${open ? "Analyse du match" : "Ouvrir l'analyse"}</span><small>${esc(peek)}</small></summary>
    ${sec("Les deux marquent ?", bttsSection(p, team), true)}
    ${sec("Probabilités, forme et face à face", `<h3>.</h3><h3 style="margin-top:0">Probabilités</h3>${probsHtml}
        ${t.profile ? `<h3>Forme et motivation des deux équipes</h3>` + duel(p, team).replace(/^\s*<h3>[\s\S]*?<\/h3>/, "") : ""}
        <h3>Face à face chiffré ${pill("fait", "Fait")}</h3>${cmp}<div class="row" style="align-items:flex-start;margin-top:18px">${side(t, true)}${side(o, false)}</div>
        ${t.profile ? history(p, team) : ""}`, true)}
    ${sec("Conclusion et analyse", narrative(n, "conclusion_fr", [["enjeux_fr", "Enjeux"], ["rapport_de_force_fr", "Rapport de force"], ["adversaire_fr", "L'adversaire"], ["scenario_fr", "Scénario probable"], ["pourquoi_confiance_fr", "Pourquoi ce niveau de confiance"]])
      + (n?.joueurs_cles?.length ? `<h3>Joueurs clés</h3><div class="chips">${n.joueurs_cles.map((x) => `<span class="chip">${esc(x)}</span>`).join("")}</div>` : ""))}
    ${sec("Buts attendus et scores probables", indic || `<p class="note">N/A : pas de modèle chiffré pour ce match.</p>`)}
    ${sec("Absents et composition officielle", "<h3>.</h3>" + absencesBlock(p, team) + lineupBlock(p, team))}
    ${sec("Infos sur l'adversaire", fbNote + oppEvents)}
    </details></section>`;
}

function renderMatchs(d) {
  const list = (d.upcoming || []).filter((p) => new Date(p.kickoff) > Date.now() - 3 * 3600e3);
  // Match demandé depuis le calendrier : c'est lui qu'on déplie, et on y amène l'écran.
  const want = state.focus, found = want && list.some((p) => p.key === want.key);
  const missing = want && !found ? `<section class="card in" id="m-focus"><div class="eyebrow">${esc(want.competition || "")} · ${dateTime(want.kickoff)}</div>
      <div class="vs">${esc(short(want.home))} <span>–</span> ${esc(short(want.away))}</div>
      <p class="note" style="margin-top:12px">L'analyse détaillée de ce match n'est pas encore produite : seuls les 3 prochains matchs de chaque équipe sont analysés. Elle apparaîtra ici dès qu'il en fera partie.</p></section>` : "";
  return missing + list.map((p, i) => renderMatch(p, d.team, i, found ? p.key === want.key : i === 0)).join("") || `<section class="card"><p class="note">Aucun match à venir dans les 14 jours.</p></section>`;
}

// ---------- Joueurs ----------
const SHORT = { 1: "Agressivité déf.", 2: "Agressivité off.", 3: "Vision", 4: "Passes", 5: "Joga bonito", 6: "Envie", 7: "Ouvertures", 8: "Frappes", 9: "Tacles",
  10: "Placement off.", 11: "Placement déf.", 12: "Plac. gardien", 13: "Envie gardien", 14: "Entraîneur", 15: "Adjoint", 16: "Possession" };
const POS = { G: "Gardien", D: "Défenseur", M: "Milieu", F: "Attaquant" };
const tone = (v) => (v === null || v === undefined ? "var(--gray)" : v >= 60 ? "var(--green)" : v >= 40 ? "var(--blue)" : "var(--orange)");

const norm = (s) => String(s || "").normalize("NFKD").replace(/[̀-ͯ]/g, "").toLowerCase().replace(/[^a-z0-9]+/g, " ").trim();
const pkey = (name) => { const p = norm(name).split(" "); return p[p.length - 1] + "|" + (p[0] || "")[0]; };
const POSMAP = (p) => (/keeper/i.test(p || "") ? "G" : /def|back/i.test(p || "") ? "D" : /mid/i.test(p || "") ? "M" : /off|forw|wing|strik|attack/i.test(p || "") ? "F" : null);

function renderJoueurs(d) {
  const season = state.seasonYear, label = `${season}-${String(Number(season) + 1).slice(2)}`;
  const r = d.ratings, rated = r?.players_by_season?.[season] || [], crits = r?.method?.criteria || [];
  const seasonMatches = (r?.matches || []).filter((m) => String(m.season) === season);
  const byKey = {}; rated.forEach((p) => { byKey[pkey(p.name)] = p; });
  const sc = {}; (d.diagnosis?.facts?.scorers || []).forEach((s) => { const o = (sc[pkey(s.player)] ||= { goals: 0, assists: 0 }); o.goals += s.goals || 0; o.assists += s.assists || 0; });
  // L'effectif vient de la source officielle ; on y accroche les buts, les passes et les notes disponibles.
  const squad = (d.squad?.squad || []).map((p) => { const k = pkey(p.name), x = byKey[k]; return { key: k, name: p.name, position: POSMAP(p.position) || x?.position || null, born: p.born,
    goals: sc[k]?.goals ?? x?.goals ?? 0, assists: sc[k]?.assists ?? x?.assists ?? 0, rated: x || null }; });
  rated.forEach((x) => { if (!squad.some((p) => p.key === pkey(x.name))) squad.push({ key: pkey(x.name), name: x.name, position: x.position, born: null, goals: x.goals, assists: x.assists, rated: x }); });
  if (!squad.length) return `<section class="card in"><p class="note">Effectif pas encore disponible.</p></section>`;
  const val = { minutes: (p) => -(p.rated?.minutes ?? -1), forme: (p) => -(p.rated?.form_overall ?? -1), buts: (p) => -p.goals, passes: (p) => -p.assists, saison: (p) => -(p.rated?.season_overall ?? -1) };
  const players = squad.filter((p) => state.pos === "all" || p.position === state.pos).sort((a, b) => val[state.sort](a) - val[state.sort](b) || b.goals + b.assists - a.goals - a.assists);
  const sel = players.find((p) => p.key === state.player) || players[0] || squad[0];
  state.player = sel.key;
  const series = (id) => seasonMatches.map((m) => m.players.find((x) => x.id === id)).filter(Boolean).map((p) => p.overall.value ?? null);
  const age = (b) => (b ? Math.floor((Date.now() - new Date(b)) / 31557600e3) + " ans" : "");
  const x = sel.rated;
  let detail;
  if (x) {
    const axes = crits.map((c) => { const v = x.form_criteria[String(c.id)] ?? null; return { label: SHORT[c.id] || c.name, value: v, tip: `${c.id}. ${c.name} : ${v ?? "N/A"}${v === null ? "" : "/100"} · ${c.definition}` }; });
    const rows = seasonMatches.map((m) => ({ m, p: m.players.find((q) => q.id === x.id) })).filter((q) => q.p);
    const evo = rows.map(({ m, p }) => ({ label: day(m.date), value: p.overall.value ?? null,
      tip: `${day(m.date)} · ${m.home ? "dom." : "ext."} ${short(m.opponent)} ${m.goals_for}-${m.goals_against} · ${p.minutes} min · note ${p.overall.value ?? "N/A"} · fournisseur ${p.provider_rating ?? "N/A"}` }));
    detail = `<section class="card c6" id="player-detail" style="--i:1"><div class="eyebrow">${esc(POS[sel.position] || "")} · saison ${label}</div>
      <div class="row" style="justify-content:space-between"><div class="grow"><h2 style="font-size:1.7rem">${esc(sel.name)}</h2>
        <p class="sub num">${x.matches} match(s) noté(s) · ${x.minutes} min · ${sel.goals} buts · ${sel.assists} passes déc.</p></div>
        ${ring(x.form_overall ?? null, { size: 108, stroke: 12, sub: "forme", color: tone(x.form_overall), tipText: `Moyenne des ${x.form_matches} derniers matchs notés. Note du fournisseur : ${x.form_provider_rating ?? "N/A"}` })}</div>
      <h3>Les 16 critères, moyenne des ${x.form_matches} derniers matchs notés</h3>${radar(axes)}
      <p class="fine">Le trait pointillé marque 50, la médiane du poste. Un critère N/A n'est pas tracé.</p></section>
    <section class="card c6" style="--i:2"><div class="eyebrow">Évolution ${pill("", "Estimation")}</div><h2>Note globale, match après match</h2>
      ${areaChart(evo, { max: 100, mid: 50, height: 200 })}
      <details class="more" open><summary>Détail des critères</summary>
      ${hbars(crits.map((c) => { const v = x.form_criteria[String(c.id)] ?? null; return { label: `${c.id}. ${SHORT[c.id] || c.name}`, sub: v === null ? "non mesuré" : `${c.kind} · confiance ${c.confidence}`,
        value: v === null ? "N/A" : String(v), tip: `${c.name} · ${c.definition}`, parts: v === null ? [] : [{ value: v, color: tone(v) }] }; }), { max: 100, median: true })}</details>
      <p class="fine">Critères 14 et 15 : voir l'onglet Diagnostic. Le repère vertical marque la médiane.</p></section>`;
  } else {
    detail = `<section class="card" id="player-detail" style="--i:1"><div class="eyebrow">${esc(POS[sel.position] || "Poste N/A")} · saison ${label}</div>
      <h2 style="font-size:1.7rem">${esc(sel.name)}</h2><p class="sub num">${age(sel.born)}${sel.born ? " · " : ""}${sel.goals} buts · ${sel.assists} passes déc. cette saison</p>
      <p class="note" style="margin-top:14px">Pas encore de match noté pour ce joueur cette saison. Les 16 critères se remplissent après chaque match auquel il participe, à partir de la mise en route du système.</p></section>`;
  }
  return `
  <section class="card" style="--i:0"><div class="eyebrow">Effectif · saison ${label}</div>
    <h2>Les joueurs en ce moment</h2>
    <p class="sub">${rated.length ? `${seasonMatches.length} match(s) noté(s) cette saison.` : "Aucun match de cette saison n'est encore noté : la forme apparaîtra après le prochain match."} Buts et passes : fait publié. Forme : estimation, de 0 à 100, 50 étant la médiane du poste.</p>
    <div class="filters"><div class="chips">${[["all", "Tous"], ["G", "Gardiens"], ["D", "Défenseurs"], ["M", "Milieux"], ["F", "Attaquants"]].map(([k, l]) => `<button class="chip pick ${state.pos === k ? "on" : ""}" data-pos="${k}">${l}</button>`).join("")}</div>
      <label>Trier par <select id="sort">${[["buts", "buts"], ["passes", "passes décisives"], ["forme", "forme"], ["minutes", "temps de jeu"], ["saison", "note de saison"]].map(([k, l]) => `<option value="${k}" ${state.sort === k ? "selected" : ""}>${l}</option>`).join("")}</select></label>
      <input id="search" type="search" placeholder="Chercher un joueur" aria-label="Chercher un joueur"></div>
    <div class="scroll" style="margin-top:6px"><table><tr><th>Joueur</th><th>Poste</th><th class="r">Buts</th><th class="r">Passes</th><th>Forme, 5 derniers</th><th>Tendance</th><th class="r">Min.</th></tr>
    ${players.map((p) => `<tr class="pick ${p.key === sel.key ? "sel" : ""}" data-player="${esc(p.key)}" data-name="${esc(p.name.toLowerCase())}"><td style="white-space:nowrap">${esc(p.name)}</td><td class="sub">${esc(POS[p.position] || "N/A")}</td>
      <td class="r">${p.goals}</td><td class="r">${p.assists}</td>
      <td style="white-space:nowrap">${p.rated ? `<span class="scorebar"><i style="width:${p.rated.form_overall ?? 0}%;background:${tone(p.rated.form_overall)}"></i></span><b class="num">${na(p.rated.form_overall)}</b>` : `<span class="sub">N/A</span>`}</td>
      <td>${p.rated ? sparkline(series(p.rated.id).slice(-12)) : ""}</td><td class="r">${p.rated ? p.rated.minutes : "N/A"}</td></tr>`).join("")}</table></div>
    <p class="fine">Effectif et buteurs : football-data.org. Notes : calcul maison d'après api-football.com.</p></section>
  ${detail}`;
}

// ---------- Presse ----------
function renderPresse(d) {
  const all = d.events?.events || [], list = all.filter((e) => !state.confirmedOnly || e.confirmed), okN = all.filter((e) => e.confirmed).length;
  return `<section class="card" style="--i:0"><div class="eyebrow">Presse et déclarations · 30 jours</div>
    <div class="row"><div class="rings" style="grid-template-columns:repeat(2,104px)">
      <div>${ring(all.length ? (100 * okN) / all.length : null, { size: 96, text: String(okN), sub: "confirmés", color: "var(--green)" })}</div>
      <div>${ring(all.length ? 100 : null, { size: 96, text: String(all.length), sub: "événements", color: "var(--gray)" })}</div></div>
      <div class="grow"><h2>Ce qui se dit autour de l'équipe</h2><p class="sub">${esc(d.events?.note || "")} Les titres sur la vie privée sont écartés.</p>
      <div class="filters"><label><input type="checkbox" id="confirmed" ${state.confirmedOnly ? "checked" : ""}> Seulement les informations confirmées</label></div></div></div>
    ${list.map(eventRow).join("") || `<p class="note">Aucun événement.</p>`}</section>`;
}

// ---------- Vérification ----------
const OUT = { home_win: "victoire à domicile", draw: "match nul", away_win: "victoire à l'extérieur" };
function verdictRow(m, teamName, teamId) {
  const home = m.home ? { n: teamName, id: teamId } : { n: m.opponent, id: m.opponent_fd_id }, away = m.home ? { n: m.opponent, id: m.opponent_fd_id } : { n: teamName, id: teamId };
  const p = m.predicted, res = m.score.home > m.score.away ? "home" : m.score.home < m.score.away ? "away" : "draw";
  return `<div class="fx ${m.slug ? "tap" : ""}" ${m.slug ? `data-past="${esc(m.slug)}"` : ""}>
    <div class="when"><b>${fmt(m.kickoff, { weekday: "short", day: "numeric", month: "short" })}</b><span>${esc(m.competition)}</span></div>
    <div class="who"><span>${crest(home.id, home.n, 26)}<em>${esc(short(home.n))}</em><b class="sc ${res === "home" ? "w" : ""}">${m.score.home}</b></span><span>${crest(away.id, away.n, 26)}<em>${esc(short(away.n))}</em><b class="sc ${res === "away" ? "w" : ""}">${m.score.away}</b></span></div>
    <div class="odds">${p ? `${m.favorite_correct ? pill("ok", "Analyse juste") : pill("no", "Analyse fausse")}<br><span>Favori annoncé : ${esc(OUT[m.favorite])} (${fr(p[m.favorite], 0)} %)</span><br><span>Score ${m.score_in_top5 ? "dans" : "hors de"} nos 5 scores probables</span>`
      : `${pill("", "Sans pronostic chiffré")}<br><span>${m.had_analysis === false ? "aucune analyse figée avant le match" : "adversaire hors des compétitions couvertes"}</span>`}</div></div>`;
}

function recordRings(s) {
  return `<div class="rings" style="margin:16px 0">
    <div>${ring(s.judged ? (100 * s.favorite_correct) / s.judged : null, { size: 112, stroke: 12, text: `${s.favorite_correct}/${s.judged}`, sub: "favoris justes", color: "var(--green)" })}<div class="lab">Le favori annoncé<br>a gagné</div></div>
    <div>${ring(s.judged ? (100 * (s.score_in_top5 ?? 0)) / s.judged : null, { size: 112, stroke: 12, text: `${s.score_in_top5 ?? 0}/${s.judged}`, sub: "scores vus", color: "var(--teal)" })}<div class="lab">Score exact parmi<br>nos 5 probables</div></div>
    <div>${ring(s.mean_brier === null || s.mean_brier === undefined ? null : Math.max(0, 100 * (1 - s.mean_brier / 0.667)), { size: 112, stroke: 12, text: fr(s.mean_brier, 2), sub: "Brier", tipText: "0 = parfait · 0,667 = hasard" })}<div class="lab">Précision des<br>probabilités</div></div>
    ${strongCell(s.strong)}</div>`;
}
// ---------- profondeur de l'analyse ----------
function depthLine(d) {
  if (!d || d.level === "complète") return "";
  const miss = d.checks.filter((c) => !c.ok).map((c) => `${c.label} (${c.detail})`).join(", ");
  return `<p class="fine" style="margin-top:8px">${pill(d.level === "partielle" ? "" : "no", "Analyse " + d.level)} Encore mince : ${esc(miss)}. Les notes s'appuient sur moins d'informations que pour une équipe suivie depuis longtemps.</p>`;
}
function depthCard(d, i = 0) {
  if (!d) return "";
  return `<section class="card" style="--i:${i}"><div class="eyebrow">Sur quoi repose cette analyse ${pill(d.level === "complète" ? "fait" : d.level === "partielle" ? "" : "no", "Analyse " + d.level)}</div>
    <table>${d.checks.map((c) => `<tr><td>${esc(c.label.charAt(0).toUpperCase() + c.label.slice(1))}</td><td class="r">${esc(c.detail)}</td><td class="r">${c.ok ? pill("fait", "Suffisant") : pill("no", "Insuffisant")}</td></tr>`).join("")}</table>
    <p class="fine">Seuils : 8 matchs joués, 8 matchs avec buts attendus, 3 feuilles de match par joueur, 50 articles analysés. « Complète » : les quatre. « Partielle » : au moins deux. Les feuilles de match par joueur ne couvrent pour l'instant que la Premier League, la Bundesliga et l'Écosse.</p></section>`;
}

// ---------- qualité des occasions, gardien, profondeur, style ----------
function qualityCard(q, style, name, i = 0) {
  if (!q && !style) return "";
  const sign = (v) => (v > 0 ? "+" : v < 0 ? "−" : "") + fr(Math.abs(v), 1);
  const has = q && q.xg_for != null;
  const verdictF = !has ? "" : q.finishing >= 3 ? "marque nettement plus que ses occasions ne le laissent attendre : en partie de la réussite, qui peut ne pas durer" : q.finishing <= -3 ? "marque moins que ses occasions ne le laissent attendre : manque de réussite, qui peut tourner" : "marque à peu près ce que ses occasions valent";
  const verdictG = !has ? "" : q.goals_prevented >= 3 ? "le gardien et la défense sauvent des buts" : q.goals_prevented <= -3 ? "encaisse plus que les occasions subies ne le laissent attendre" : "encaisse à peu près ce que les occasions subies valent";
  return `<section class="card" style="--i:${i}"><div class="eyebrow">Jeu réel · ${esc(short(name))} ${pill("fait", "Fait")}</div><h2>Occasions, gardien et style</h2>
    ${style ? `<p class="sub" style="margin-top:6px"><b>Style : ${esc(style.label)}.</b> ${esc(style.text.charAt(0).toUpperCase() + style.text.slice(1))}. ${style.close_pct} % de ses ${style.matches} derniers matchs se sont joués à un but ou moins, ${fr(style.goals_per_match)} buts par match au total. ${pill("estimation", "Estimation")}</p>` : ""}
    ${has ? `<table style="margin-top:12px">
      <tr><td>Buts attendus créés par match (qualité des occasions)</td><td class="r"><b>${fr(q.xg_for, 2)}</b></td><td class="r sub">buts réels ${fr(q.goals_for, 2)}</td></tr>
      <tr><td>Buts attendus subis par match</td><td class="r"><b>${fr(q.xg_against, 2)}</b></td><td class="r sub">buts réels ${fr(q.goals_against, 2)}</td></tr>
      <tr><td>Tirs par match (dont cadrés)</td><td class="r"><b>${fr(q.shots_for, 1)}</b> (${fr(q.on_target_for, 1)})</td><td class="r sub">subis ${fr(q.shots_against, 1)} (${fr(q.on_target_against, 1)})</td></tr>
      <tr><td>Efficacité devant le but, sur la saison</td><td class="r"><b>${sign(q.finishing)} but(s)</b></td><td class="r sub">par rapport aux occasions</td></tr>
      <tr><td>Gardien et défense : buts évités</td><td class="r"><b>${sign(q.goals_prevented)} but(s)</b></td><td class="r sub">${q.save_pct != null ? `${fr(q.save_pct)} % de tirs cadrés arrêtés` : ""}</td></tr></table>
      <p class="fine">Sur ${q.matches} matchs de championnat. Lecture : ${esc(verdictF)} ; ${esc(verdictG)}. Les buts attendus entrent pour moitié dans le calcul des probabilités. Source : football-data.co.uk.</p>` : `<p class="note" style="margin-top:12px">Buts attendus et tirs : N/A (${q ? q.matches : 0} match(s) connus, il en faut 4 ; les coupes d'Europe et la Belgique ne sont pas couvertes).</p>`}
    ${q && q.depth ? `<p class="sub" style="margin-top:12px"><b>Profondeur de l'attaque.</b> ${esc(q.depth.top_scorer)} a marqué ${q.depth.top1_pct} % des buts connus, les trois meilleurs buteurs ${q.depth.top3_pct} %, ${q.depth.scorers} buteurs différents. ${q.depth.top1_pct >= 35 ? "Équipe très dépendante de son meilleur buteur." : q.depth.top3_pct <= 55 ? "Buts bien répartis." : "Dépendance moyenne."}</p><p class="fine">Valeur marchande de l'effectif : N/A, aucune source autorisée.</p>` : ""}</section>`;
}

// ---------- nous contre le marché ----------
function seasonReplay() {
  const b = state.backtest, v = b?.versus_market;
  if (!v) return "";
  const max = Math.max(v.ours, v.market, 0.667);
  const bar = (label, val, color, fav) => `<div class="db"><div class="dh"><span>${label}</span><b class="num">${fr(val, 3)}</b></div><div class="dt"><i style="width:${(100 * val) / max}%;background:${color}"></i></div><div class="fine">Favori juste : ${fr(fav, 0)} % des matchs</div></div>`;
  return `<div class="duel"><div class="row" style="justify-content:space-between;align-items:baseline"><h3 style="margin:0">Sur toute la saison rejouée</h3>${pill(v.ours < v.market ? "fait" : "no", v.ours < v.market ? "Nous faisons mieux" : "Le marché fait mieux")}</div>
    <p class="sub" style="margin:6px 0 10px">Pour chacun des ${v.matches} matchs déjà joués, ce que le cœur de notre calcul aurait annoncé avec les seules données d'avant le match, face aux cotes de fermeture. Plus la barre est courte, plus c'est précis.</p>
    <div class="dbs">${bar("Notre modèle", v.ours, "var(--blue)", v.ours_favorite_pct)}${bar("Marché", v.market, "var(--orange)", v.market_favorite_pct)}<div class="db"><div class="dh"><span>Pur hasard</span><b class="num">0,667</b></div><div class="dt"><i style="width:${(100 * 0.667) / max}%;background:var(--gray)"></i></div></div></div>
    <p class="fine">Le marché est plus précis, et c'est normal : il connaît les compositions, l'état des joueurs et l'argent misé. Notre but réaliste est de nous en rapprocher. Ce rejeu juge le cœur du calcul, sans absents, forme, motivation ni style. Nuls annoncés ${fr(b.draw_predicted_pct)} %, réels ${fr(b.draw_actual_pct)} %.</p></div>`;
}
function marketDuel(k, waiting) {
  if (!k) return `<div class="duel"><div class="row" style="justify-content:space-between;align-items:baseline"><h3 style="margin:0">Faisons-nous mieux que le marché ?</h3>${pill("", "En attente")}</div>
    <p class="sub" style="margin-top:6px">Pas encore de match terminé avec une cote Winamax connue au moment du gel.${waiting ? ` ${waiting} match${waiting > 1 ? "s" : ""} à venir ${waiting > 1 ? "ont déjà leur cote" : "a déjà sa cote"} : le premier résultat arrivera après le prochain coup de sifflet final.` : ""}</p></div>`;
  const better = k.ours < k.market, tie = Math.abs(k.ours - k.market) < 0.005, max = Math.max(k.ours, k.market, 0.667);
  const bar = (label, v, color, fav) => `<div class="db"><div class="dh"><span>${label}</span><b class="num">${fr(v, 3)}</b></div><div class="dt"><i style="width:${Math.max(3, (100 * v) / max)}%;background:${color}"></i></div><div class="fine">Favori juste : ${fav} sur ${k.matches}</div></div>`;
  return `<div class="duel"><div class="row" style="justify-content:space-between;align-items:baseline"><h3 style="margin:0">Faisons-nous mieux que le marché ?</h3>
      ${pill(tie ? "" : better ? "fait" : "no", tie ? "Égalité" : better ? "Oui, pour l'instant" : "Non, pour l'instant")}</div>
    <p class="sub" style="margin:6px 0 10px">Erreur moyenne des probabilités sur ${k.matches} match${k.matches > 1 ? "s" : ""} où une cote Winamax était connue au gel. Plus la barre est courte, plus c'est précis.</p>
    <div class="dbs">${bar("Notre analyse", k.ours, "var(--blue)", k.ours_favorite)}${bar("Marché (Winamax)", k.market, "var(--orange)", k.market_favorite)}</div>
    <p class="fine">${k.matches < 30 ? "Trop peu de matchs pour conclure : il en faut une trentaine. " : ""}Battre le marché sur la durée est très difficile : faire jeu égal serait déjà un bon résultat.</p></div>`;
}

// ---------- comment la probabilité est obtenue ----------
function stepsBlock(m, homeName, awayName) {
  const last = m.steps.length - 1;
  const moved = (i, k) => { if (!i) return ""; const d = m.steps[i][k] - m.steps[i - 1][k];
    return Math.abs(d) < 0.5 ? "" : ` <span class="dl ${d > 0 ? "up" : "down"}">${d > 0 ? "+" : "−"}${fr(Math.abs(d), 0)}</span>`; };
  return `<details class="more fold"><summary><span>Comment ce chiffre est obtenu</span><small>${m.steps.length} étapes</small></summary>
    <table class="steps"><tr><th>Étape</th><th class="r">${esc(short(homeName))}</th><th class="r">Nul</th><th class="r">${esc(short(awayName))}</th></tr>
      ${m.steps.map((st, i) => `<tr class="${i === last ? "final" : ""}"><td><b>${i + 1}. ${esc(st.label)}</b><br><span class="fine">${esc(st.detail)}</span></td>
        <td class="r num">${fr(st.home_win, 0)} %${moved(i, "home_win")}</td><td class="r num">${fr(st.draw, 0)} %${moved(i, "draw")}</td><td class="r num">${fr(st.away_win, 0)} %${moved(i, "away_win")}</td></tr>`).join("")}</table>
    <p class="fine">Chaque ligne part de la précédente : on voit ce que chaque élément ajoute ou retire. La dernière ligne est le chiffre affiché plus haut.
      ${m.levels ? ` Match entre championnats différents : la force de chaque équipe est ramenée au niveau de son championnat (${esc(m.levels.home.league)} ${fr(m.levels.home.level, 2)}, ${esc(m.levels.away.league)} ${fr(m.levels.away.level, 2)}).` : ""}
      ${m.xg_coverage && !m.xg_coverage.with_xg ? " Qualité des occasions non disponible pour cette compétition : seuls les buts comptent." : ""}</p></details>`;
}
function legacyNotes(m, homeName, awayName, p, team) {
  return `${m.context ? `<div class="note" style="margin-top:12px"><b>Ce qui entre dans ces probabilités.</b> Modèle de buts seul : ${esc(short(homeName))} ${fr(m.base.home_win)} %, nul ${fr(m.base.draw)} %, ${esc(short(awayName))} ${fr(m.base.away_win)} %.
      Puis écart de forme ${m.context.form_gap === null ? "N/A" : signed(p.home ? m.context.form_gap : m.context.form_gap) + " pts"} et de motivation ${m.context.motivation_gap === null ? "N/A" : signed(m.context.motivation_gap) + " pts"} en faveur de ${esc(short(team.name))} :
      buts attendus de ${esc(short(team.name))} ${m.context.goal_shift_pct >= 0 ? "+" : "−"}${fr(Math.abs(m.context.goal_shift_pct))} %, ceux de l'adversaire dans l'autre sens. L'enjeu est compris dans la motivation.
      ${m.style ? `<br><b>Style de jeu.</b> ${esc(short(homeName))} : ${esc(m.style.home.label)} (${esc(m.style.home.text)}, ${m.style.home.close_pct} % de matchs serrés). ${esc(short(awayName))} : ${esc(m.style.away.label)} (${esc(m.style.away.text)}, ${m.style.away.close_pct} %). Effet : ${esc(m.style.effect)}. Avant cet effet : ${fr(m.style.before.home_win)} %, ${fr(m.style.before.draw)} %, ${fr(m.style.before.away_win)} %.` : ""}
      ${m.levels ? `<br><b>Niveau des championnats.</b> Peu de matchs européens ont été joués : la force de chaque équipe dans son championnat est ajoutée, ramenée au niveau de ce championnat (${esc(m.levels.home.league)} ${fr(m.levels.home.level, 2)}, ${esc(m.levels.away.league)} ${fr(m.levels.away.level, 2)} ; Premier League = 1). Les matchs européens comptent pour ${m.levels.home.european_weight_pct} %. Ces coefficients sont une estimation de départ.` : ""}
      ${m.context.level_note ? `<br><b>Forme.</b> ${esc(m.context.level_note.charAt(0).toUpperCase() + m.context.level_note.slice(1))}.` : ""}</div>` : ""}
    ${m.adjustment ? `<p class="note" style="margin-top:12px"><b>Probabilités corrigées après la composition officielle.</b> Avant correction : ${esc(short(homeName))} ${fr(m.adjustment.before.home_win)} %, nul ${fr(m.adjustment.before.draw)} %, ${esc(short(awayName))} ${fr(m.adjustment.before.away_win)} %. ${esc(m.adjustment.reason)}.</p>` : ""}`;
}

// ---------- cotes du bookmaker ----------
const odd = (x) => (x == null ? "N/A" : Number(x).toLocaleString("fr-FR", { minimumFractionDigits: 2, maximumFractionDigits: 2 }));
function marketBlock(k, homeName, awayName) {
  if (!k || !k.odds) return "";
  const cols = [["home", short(homeName)], ["draw", "Match nul"], ["away", short(awayName)]];
  const move = (key) => { const o = k.open?.odds?.[key], n = k.odds[key];   // une cote qui baisse = le marché y croit davantage
    return o == null || o === n ? "" : `<span class="dl ${n < o ? "up" : "down"}" data-tip="Première cote vue : ${odd(o)}, le ${dateTime(k.open.at)}. Une cote qui baisse signifie que le marché y croit davantage.">${n < o ? "▼" : "▲"} ${odd(o)}</span>`; };
  const big = k.gap ? cols.map(([key, name]) => [Math.abs(k.gap[key]), key, name]).sort((a, b) => b[0] - a[0])[0] : null;
  return `<div class="market"><div class="row" style="justify-content:space-between;align-items:baseline"><h3 style="margin:0">Cotes ${esc(k.bookmaker || "Winamax")} ${pill("fait", "Fait")}</h3>
      <span class="fine">${k.stale ? "dernière cote connue, " : "relevées "}${dateTime(k.seen_at)}</span></div>
    <div class="mk">${cols.map(([key, name]) => `<div><span class="n">${esc(name)}</span><b>${odd(k.odds[key])}</b>${move(key)}
      <span class="s">marché ${fr(k.implied[key], 0)} %${k.model ? ` · nous ${fr(k.model[key], 0)} %` : ""}</span>
      ${k.gap ? `<span class="g ${Math.abs(k.gap[key]) < 3 ? "" : k.gap[key] > 0 ? "plus" : "moins"}">${k.gap[key] > 0 ? "+" : "−"}${fr(Math.abs(k.gap[key]), 0)} pts</span>` : ""}</div>`).join("")}</div>
    <p class="fine">${pill("estimation", "Estimation")} « Marché » : la probabilité que la cote sous-entend, une fois retirée la marge du bookmaker (${fr(k.margin_pct)} % ici). « Nous » : notre estimation.
      ${big ? (big[0] < 5 ? "Les deux sont proches : notre analyse et le marché disent la même chose." : `Plus gros écart : ${esc(big[2])}, ${fr(big[0], 0)} points. Un grand écart veut souvent dire que le marché sait quelque chose que nos données n'ont pas (ou l'inverse) : c'est un signal à vérifier, pas un conseil.`) : ""}</p>
    <p class="fine">Information seulement, pas un conseil de pari. Les jeux d'argent comportent des risques : joueurs-info-service.fr, 09 74 75 13 13.</p></div>`;
}

// Quatrième anneau, aligné avec les trois autres : quand une équipe est annoncée gagnante à X % ou plus, gagne-t-elle ?
// Le seuil se règle sous l'anneau, de 50 à 80 %.
const STRONG_STEPS = [50, 55, 60, 65, 70, 75, 80];
function strongRing(list, th) {
  const hit = (list || []).filter((x) => x[0] >= th), won = hit.filter((x) => x[1]).length;
  return `${ring(hit.length ? (100 * won) / hit.length : null, { size: 112, stroke: 12, text: hit.length ? `${won}/${hit.length}` : "–", sub: hit.length ? "ont gagné" : "aucun match", color: "var(--orange)",
    tipText: hit.length ? `${won} équipe(s) sur ${hit.length} annoncées à ${th} % ou plus ont gagné. Si les probabilités sont justes, au moins ${th} % d'entre elles doivent gagner.${hit.length < 20 ? " Trop peu de matchs pour conclure." : ""}` : `Aucune analyse figée n'a encore annoncé une équipe à ${th} % ou plus.` })}
    <div class="lab">Annoncées gagnantes<br>à ${th} % ou plus</div>`;
}
function strongCell(list) {
  if (!list) return "";
  const th = state.strongTh || 55;
  return `<div class="strong" data-strong='${esc(JSON.stringify(list))}'><div class="strong-out">${strongRing(list, th)}</div>
    <div class="ring-pick" role="group" aria-label="Seuil de probabilité de victoire">
      <button class="chip" data-step="-5" aria-label="Baisser le seuil de 5 points" ${th <= 50 ? "disabled" : ""}>−</button>
      <output aria-live="polite">${th} %</output>
      <button class="chip" data-step="5" aria-label="Monter le seuil de 5 points" ${th >= 80 ? "disabled" : ""}>+</button></div></div>`;
}

function renderVerification(d) {
  const v = d.verdicts || { matches: [], summary: {} }, rows = [...v.matches].reverse(), judged = rows.filter((m) => m.predicted);
  const s = { judged: judged.length, favorite_correct: judged.filter((m) => m.favorite_correct).length, score_in_top5: judged.filter((m) => m.score_in_top5).length, mean_brier: v.summary?.mean_brier ?? null, strong: judged.map((m) => { const k = m.predicted.home_win >= m.predicted.away_win ? "home_win" : "away_win"; return [m.predicted[k], m.actual === k]; }) };
  const keys = new Set(rows.map((m) => m.kickoff.slice(0, 10)));
  const others = seasonRows(d.matches, d.team.fd_id).reverse().filter((r) => !keys.has(r.date.slice(0, 10))).slice(0, 12);
  return `<section class="card" style="--i:0"><div class="eyebrow">Réussite des analyses · ${esc(d.team.name)}</div>
    <h2>${s.judged ? `${s.favorite_correct} analyse(s) juste(s) sur ${s.judged}` : "Aucun pronostic vérifié pour l'instant"}</h2>
    <p class="sub">Chaque analyse est figée 30 minutes avant le match, puis comparée au résultat. Rien n'est retouché après coup.</p>
    ${s.judged ? recordRings(s) : ""}
    <div class="fxs">${rows.map((m) => verdictRow(m, d.team.name, d.team.fd_id)).join("") || `<p class="note">Le premier match figé apparaîtra ici dès qu'il sera terminé.</p>`}</div>
    ${v.summary?.with_base ? `<p class="note">Le contexte aide-t-il ? Sur ${v.summary.with_base} match(s), précision avec forme et motivation : ${fr(v.summary.mean_brier_same_matches, 3)} ; modèle de buts seul : ${fr(v.summary.mean_base_brier, 3)}. Plus le chiffre est bas, mieux c'est.</p>` : ""}
    <p class="fine">${esc(v.note || "")}</p></section>
  <section class="card" style="--i:1"><div class="eyebrow">Matchs passés ${pill("fait", "Fait")}</div><h2>Résultats antérieurs de la saison</h2>
    <p class="sub">Joués avant la mise en route du suivi : pas d'analyse figée à comparer.</p>
    <div class="chips" style="margin-top:12px">${others.map((r) => `<span class="chip" data-tip="${esc(r.comp)} · ${r.home ? "domicile" : "extérieur"}">${day(r.date)} · <span class="res ${r.res}">${r.gf}-${r.ga}</span> ${esc(short(r.opp))}</span>`).join("") || `<span class="sub">N/A</span>`}</div></section>`;
}

function pastCard(i) {
  const past = state.past || [], s = state.record || { judged: 0 };
  if (!past.length) return "";
  return `<section class="card" style="--i:${i}" id="past-card"><div class="eyebrow">Matchs passés · toutes équipes</div>
    <h2>${s.judged ? `${s.favorite_correct} analyse(s) juste(s) sur ${s.judged}` : "Réussite des analyses"}</h2>
    <p class="sub">Les derniers matchs terminés, avec ce que l'analyse figée annonçait.</p>
    ${marketDuel(s.market, (state.next || []).filter((m) => m.odds).length)}
    ${seasonReplay()}
    <details class="more"><summary>Voir le bilan et les ${past.length} derniers matchs</summary>${s.judged ? recordRings(s) : ""}<div class="fxs">${past.map((m) => verdictRow(m, m.team, m.team_fd_id)).join("")}</div></details></section>`;
}

// ---------- alertes de dernière minute ----------
function breakingBanner(items, i = 0) {
  if (!items || !items.length) return "";
  const sure = items.filter((b) => b.confirmed).length;
  return `<section class="card live" style="--i:${i}"><details><summary><span class="flash"><i></i>Live</span>
      <b>${items.length} nouvelle${items.length > 1 ? "s" : ""}</b><small>${sure} confirmée${sure > 1 ? "s" : ""}</small></summary>
    ${items.map((b) => `<div class="alert ${b.confirmed ? "" : "unsure"}">
      <div class="h">${b.confirmed ? pill("frozen", "Confirmé") : pill("", "Non confirmé")} ${pill("", b.kind === "composition" ? "Composition officielle" : b.kind === "absent" ? "Absent officiel" : "Presse")} ${b.team ? pill("", short(b.team)) : ""} <span>${dateTime(b.time)}</span></div>
      <h2>${esc(b.title)}</h2><p class="d">${esc(b.detail)}</p><p class="e">${esc(b.effect)}</p>
      ${(b.sources || []).filter((x) => x.media).length ? `<p class="e">Sources : ${b.sources.filter((x) => x.media).map((x) => (x.link ? `<a href="${safeLink(x.link)}" target="_blank" rel="noopener noreferrer">${esc(x.media)}</a>` : esc(x.media)) + ` (${esc(x.reliability)})`).join(" · ")}</p>` : ""}
    </div>`).join("")}</details></section>`;
}

function absencesBlock(p, team) {
  const a = p.facts.absences;
  if (!a) return `<h3 style="margin-top:0">Blessés et suspendus</h3><p class="note">Aucune liste officielle n'est disponible pour ce match pour l'instant. Elle paraît la veille ou le jour du match, et certains championnats ne sont pas couverts par la source. Cela ne veut pas dire qu'il n'y a aucun absent : les blessures connues par la presse figurent dans les informations de l'équipe.</p>`;
  const side = (x, name, color) => `<div class="grow"><p class="sub" style="font-weight:600;color:${color}">${esc(short(name))} · ${x.absent} absent(s), ${x.doubtful} incertain(s)</p>
    ${x.list.length ? `<table>${x.list.map((r) => `<tr><td>${esc(r.player)}${r.weight ? " " + pill(r.weight === "fort" || r.weight === "moyen" ? "no" : "", "poids : " + r.weight) : r.key ? " " + pill("no", "joueur décisif") : ""}<br><span class="sub">${esc(reasonFr(r.reason))}${r.goals + r.assists ? ` · ${r.goals} buts, ${r.assists} passes` : ""}${r.chances_created != null ? ` · ${r.chances_created} occasion${r.chances_created > 1 ? "s" : ""} créée${r.chances_created > 1 ? "s" : ""} en ${r.chance_matches} matchs observés (${fr(r.chance_share_pct)} % de l'équipe)` : ""}</span>${r.why ? `<br><span class="fine">${esc(commaFr(r.why))}</span>` : ""}</td>
      <td style="text-align:right">${r.status === "absent" ? pill("no", "Absent") : pill("", "Incertain")}</td></tr>`).join("")}</table>` : `<p class="fine">Aucun absent annoncé.</p>`}
    <p class="fine">Disponibilité : ${x.availability}/100${x.goal_share_missing_pct ? ` · ${fr(x.goal_share_missing_pct)} % des buts de l'équipe manquants` : ""}.</p></div>`;
  return `<h3 style="margin-top:0">Blessés et suspendus ${a.press ? pill("estimation", "Presse, une source") : pill("fait", "Fait")}</h3><div class="row" style="align-items:flex-start">${side(a.team, team.name, "var(--blue)")}${side(a.opponent, p.opponent, "var(--orange)")}</div>
    <p class="fine">Liste relevée ${dateTime(a.fetched_at)}. Source : ${esc(a.source)}.${a.link ? ` <a href="${esc(a.link)}" target="_blank" rel="noopener">Lire l'article</a>` : ""}</p>
    ${a.method ? `<p class="fine">${pill("estimation", "Estimation")} Poids de chaque absent : ${esc(a.method)}. Un joueur déjà absent depuis longtemps, ou bien remplacé, pèse peu ; un joueur sans but dont l'absence fait encaisser davantage pèse quand même. Le constat « sans lui » s'appuie sur peu de matchs au début : il gagne en poids avec le temps.</p>` : ""}`;
}

// Onze dessiné sur un demi-terrain : gardien en bas, attaquants en haut. « lines » = joueurs par ligne (ex. 1-4-2-3-1).
function pitch(names, lines, color, label) {
  const ok = Array.isArray(lines) && lines.length >= 3 && lines[0] === 1 && lines.reduce((a, b) => a + b, 0) === names.length && names.length === 11;
  if (!ok) return `<div class="chips" style="margin:8px 0">${names.map((n) => `<span class="chip">${esc(n)}</span>`).join("")}</div>`;
  let k = 0;
  const rows = lines.map((n) => names.slice(k, (k += n)));
  const system = lines.slice(1).join("-");
  return `<div class="pitch" style="--kit:${color}" role="img" aria-label="${esc(label)} en ${system} : ${esc(names.join(", "))}">
    <span class="pitch-sys">${system}</span>
    ${rows.reverse().map((r) => `<div class="pitch-row">${r.map((n) => `<div class="pl"><i></i><span>${esc(n)}</span></div>`).join("")}</div>`).join("")}</div>`;
}
const formationLines = (f) => (/^\d(-\d){1,4}$/.test(f || "") ? [1, ...f.split("-").map(Number)] : null);

function lineupBlock(p, team) {
  const lu = p.facts.lineup;
  if (!lu) {
    const pr = p.facts.probable;
    const xi = (x, color) => `<div class="grow"><p class="sub" style="font-weight:600;color:${color}">${esc(short(x.name))}</p>
      ${pitch(x.xi, x.lines, color, "Onze probable de " + short(x.name))}</div>`;
    return (pr ? `<h3>Onze probable ${pill("estimation", "Estimation")}</h3><div class="row" style="align-items:flex-start">${xi(pr.team, "var(--blue)")}${xi(pr.opponent, "var(--orange)")}</div>
      <p class="fine">Onze imaginé par la rédaction de Sports Mole, pas la composition officielle. Il ne change aucune probabilité. Relevé ${dateTime(pr.fetched_at)}. <a href="${esc(pr.link)}" target="_blank" rel="noopener">Lire l'article</a></p>` : "")
      + `<h3>Composition officielle</h3><p class="note">Pas encore publiée. Elle paraît environ une heure avant le coup d'envoi et sera analysée automatiquement.</p>`;
  }
  const side = (x, color) => (!x ? `<div class="grow"><p class="note">N/A</p></div>` : `<div class="grow"><p class="sub" style="font-weight:600;color:${color}">${esc(short(x.team))} · ${na(x.formation)}</p>
    ${pitch(x.starters, formationLines(x.formation), color, "Composition de " + short(x.team))}
    ${x.key_players.length ? `<table>${x.key_players.map((k) => `<tr><td>${esc(k.name)}<br><span class="sub">${k.goals} buts · ${k.assists} passes déc.</span></td><td style="text-align:right">${k.status === "titulaire" ? pill("ok", "Titulaire") : pill("no", k.status === "remplaçant" ? "Remplaçant" : "Absent")}</td></tr>`).join("")}</table>` : `<p class="fine">Joueurs décisifs : N/A.</p>`}
    ${x.usual_starters_in_xi != null ? `<p class="fine">${x.usual_starters_in_xi} titulaires habituels sur 11.</p>` : ""}</div>`);
  return `<h3>Composition officielle ${pill("fait", "Fait")}</h3><div class="row" style="align-items:flex-start">${side(lu.team, "var(--blue)")}${side(lu.opponent, "var(--orange)")}</div>
    <p class="fine">Publiée ${dateTime((lu.team || lu.opponent || {}).captured_at)}. Source : composition officielle via api-football.com.</p>`;
}

// ---------- changements depuis la dernière collecte ----------
function changesCard(d, i) {
  const e = (d.changes?.entries || [])[0];
  if (!e) return `<section class="card" style="--i:${i}"><div class="eyebrow">Depuis la dernière collecte</div><p class="note">Aucun changement enregistré pour l'instant. Ce bloc se remplit dès qu'un chiffre bouge entre deux collectes.</p></section>`;
  const fav = e.items.filter((x) => x.favorable === true).length, unf = e.items.filter((x) => x.favorable === false).length;
  const row = (x) => { const cls = x.favorable === true ? "up" : x.favorable === false ? "down" : "flat";
    const val = x.before === null || x.before === undefined ? esc(x.after ?? "") + (typeof x.after === "number" ? esc(x.unit) : "")
      : `<span class="sub">${esc(x.before)}${esc(x.unit)}</span> → <b>${esc(x.after)}${esc(x.unit)}</b>`;
    return `<div class="chg ${cls}"><i></i><div><div class="l">${esc(x.label)}</div><div class="v">${val}</div></div>
      <span class="pill ${x.cause ? "estimation" : x.favorable === true ? "ok" : x.favorable === false ? "no" : ""}">${x.cause ? "Réglage du calcul" : x.favorable === true ? "Favorable" : x.favorable === false ? "Défavorable" : "Neutre"}</span></div>`; };
  const group = (scope, title) => { const it = e.items.filter((x) => x.scope === scope); return it.length ? `<h3>${title}</h3>${it.map(row).join("")}` : ""; };
  const older = (d.changes.entries || []).slice(1, 6);
  return `<section class="card" style="--i:${i}"><div class="eyebrow">Depuis la dernière collecte ${pill("fait", "Fait")}</div>
    <h2>${e.items.some((x) => x.cause) ? "Calcul réglé : écarts non comparables" : fav > unf ? "Évolution plutôt favorable" : unf > fav ? "Évolution plutôt défavorable" : "Évolution équilibrée"}</h2>
    <p class="sub">${fav} changement(s) favorable(s), ${unf} défavorable(s), ${e.items.length - fav - unf} neutre(s). Entre ${dateTime(e.since)} et ${dateTime(e.at)}.</p>
    ${group("réglage", "Réglage du calcul")}${group("match", "Pour les matchs à venir")}${group("forme", "Pour la forme générale")}${group("info", "Informations")}
    ${older.length ? `<details class="more"><summary>Voir les changements précédents</summary>${older.map((o) => `<h3>${dateTime(o.at)}</h3>${o.items.map(row).join("")}`).join("")}</details>` : ""}
    <p class="fine">${esc(d.changes.note || "")}</p></section>`;
}

// ---------- objectifs de fin de saison ----------
function outlookCard(o, i) {
  const comps = Object.values(o || {}).filter((x) => x.goals && x.goals.length);
  if (!comps.length) return "";
  return `<section class="card" style="--i:${i}"><div class="eyebrow">Objectifs de fin de saison ${pill("", "Estimation")}</div>
    <h2>Ce que l'équipe joue vraiment</h2><p class="sub">Chances d'atteindre chaque objectif, d'après 2 500 simulations des matchs restants. C'est ce calcul qui fixe l'enjeu de chaque match.</p>
    <div class="duo" style="margin-top:14px">${comps.map((x) => `<div><h3 style="margin-top:0">${esc(x.competition)}</h3>${hbars(x.goals.map((g) => ({ label: g.label, value: fr(g.probability, 0) + " %", tip: `${g.label} : ${fr(g.probability)} % des simulations`,
      parts: [{ value: g.probability, color: g.probability >= 66 ? "var(--green)" : g.probability >= 33 ? "var(--blue)" : "var(--gray)" }] })), { max: 100 })}</div>`).join("")}</div>
    <p class="fine">Modèle fondé sur les buts marqués et encaissés. Il ignore les blessures, le mercato et les règles de départage détaillées.</p></section>`;
}

// ---------- notes de synthèse : forme, motivation, victoires ----------
function delta(now, before, label = "depuis hier") {
  if (now === null || now === undefined || before === null || before === undefined) return "";
  const d = now - before;
  return d === 0 ? pill("", "stable " + label) : pill(d > 0 ? "ok" : "no", `${d > 0 ? "+" : "−"}${Math.abs(d)} ${label}`);
}

function components(score, prevParts) {
  return (score?.components || []).map((c) => { const p = prevParts ? prevParts[c.key] : null, has = c.value !== null, col = tone(c.value);
    const bar = !has ? "" : (p === null || p === undefined)
      ? `<i style="width:${c.value}%;background:${col}"></i>`
      : `<i style="width:${Math.min(c.value, p)}%;background:color-mix(in srgb, ${col} 58%, #000);border-radius:99px 0 0 99px"></i>`
        + (c.value > p ? `<i style="width:${c.value - p}%;background:${col};border-radius:0 99px 99px 0"></i>` : "")
        + (p > c.value ? `<i style="width:${p - c.value}%;background:${col};opacity:0.25;border-radius:0 99px 99px 0"></i>` : "");
    return `<div class="comp">
    <div class="top2"><span>${esc(c.label)}<small>poids ${c.weight} %</small></span><span>${has ? (prevParts && (p === null || p === undefined) ? pill("fait", "nouveau") : delta(c.value, p, "")) : ""} <b>${has ? c.value : "N/A"}</b></span></div>
    <div class="t" style="display:flex">${bar}</div>
    <p>${esc(c.raw || "Donnée non disponible : cette composante est sortie du calcul, elle ne compte pas pour zéro.")}</p><p>${esc(c.definition)}</p></div>`; }).join("");
}

function scoreBlock(score, { eyebrow, title, sub = "", size = 132, prev = null, prevParts = null, trend = null, prevLabel = null }) {
  const v = score?.value ?? null, was = prevLabel || "hier";
  return `<div class="eyebrow">${esc(eyebrow)} ${pill("", "Estimation")} ${conf(score?.confidence)}</div>
    <div class="row" style="flex-wrap:nowrap">${ring(v, { size, stroke: 14, sub: "/100", color: tone(v), prev, tipText: prev === null ? "" : `${prevLabel ? "Avant le dernier match" : "Hier"} : ${prev}/100. Foncé : niveau ${prevLabel ? "d'avant" : "d'hier"}. Vif : gain. Clair : perte.` })}
      <div class="grow"><h2>${esc(title)}</h2><p style="margin:4px 0 6px">${delta(v, prev)}</p><p class="sub">${esc(sub)}</p>
      ${v === null ? `<p class="fine">${esc(score?.reason || "N/A")}</p>` : score.coverage_pct < 100 ? `<p class="fine">Calculée sur ${score.coverage_pct} % des composantes, les autres sont N/A.</p>` : ""}</div></div>
    ${prev !== null ? `<p class="fine"><span class="swatch" style="background:color-mix(in srgb, ${tone(v)} 58%, #000)"></span>niveau ${esc(was)} <span class="swatch" style="background:${tone(v)};margin-left:10px"></span>gain <span class="swatch" style="background:${tone(v)};opacity:0.25;margin-left:10px"></span>perte</p>` : `<p class="fine">La comparaison avec la veille apparaîtra demain : il faut deux jours calculés avec la même formule.</p>`}
    ${trend && trend.filter((x) => x.value !== null).length >= 3 ? `<h3>Évolution jour après jour</h3>${areaChart(trend, { max: 100, mid: 50, height: 110 })}` : ""}
    <details class="more"><summary>Voir le détail du calcul</summary>${components(score, prevParts)}</details>`;
}

// La fiche « les deux marquent » d'un match : la chance de chaque équipe de marquer, puis les faits des deux côtés.
function bttsSection(p, team) {
  const f = p.facts, m = f.model, t = f.team, o = f.opponent;
  const a = short(team.name), b = short(p.opponent);
  const wsT = t.profile?.win_stats?.btts, wsO = (o.profile?.win_stats || o.fallback?.win_stats)?.btts;
  const venT = wsT?.[p.home ? "home" : "away"], venO = wsO?.[p.home ? "away" : "home"];
  const scoreT = m.available ? 100 - (p.home ? m.away_clean_sheet : m.home_clean_sheet) : null;
  const scoreO = m.available ? 100 - (p.home ? m.home_clean_sheet : m.away_clean_sheet) : null;
  const ratio = (x, k) => (x ? `${x[k]}/${x.played} · ${fr(x[k + "_pct"], 0)} %` : "N/A");
  const q = (x, k, d = 1) => (x.quality?.[k] === undefined || x.quality?.[k] === null ? "N/A" : fr(x.quality[k], d));
  const rows = [
    ["Marque au moins un but", ratio(wsT?.overall, "scored"), ratio(wsO?.overall, "scored")],
    ["Encaisse au moins un but", ratio(wsT?.overall, "conceded"), ratio(wsO?.overall, "conceded")],
    ["Les deux ont marqué", ratio(wsT?.overall, "both"), ratio(wsO?.overall, "both")],
    [`Les deux ont marqué, ${p.home ? "à domicile" : "à l'extérieur"} / ${p.home ? "à l'extérieur" : "à domicile"}`, ratio(venT, "both"), ratio(venO, "both")],
    ["Marque dès la 1re mi-temps", wsT?.overall?.first_half_scored_pct != null ? fr(wsT.overall.first_half_scored_pct, 0) + " %" : "N/A", wsO?.overall?.first_half_scored_pct != null ? fr(wsO.overall.first_half_scored_pct, 0) + " %" : "N/A"],
    ["Tirs cadrés par match (créés · concédés)", `${q(t, "on_target_for")} · ${q(t, "on_target_against")}`, `${q(o, "on_target_for")} · ${q(o, "on_target_against")}`],
    ["Buts attendus par match (créés · concédés)", `${q(t, "xg_for", 2)} · ${q(t, "xg_against", 2)}`, `${q(o, "xg_for", 2)} · ${q(o, "xg_against", 2)}`],
    ["Buts au-dessus (+) ou en dessous (−) de ses occasions", t.quality?.finishing != null ? (t.quality.finishing > 0 ? "+" : "") + fr(t.quality.finishing, 1) : "N/A", o.quality?.finishing != null ? (o.quality.finishing > 0 ? "+" : "") + fr(o.quality.finishing, 1) : "N/A"],
    ["Jours de repos", t.profile?.rest_days != null ? fr(t.profile.rest_days, 0) : "N/A", o.profile?.rest_days != null ? fr(o.profile.rest_days, 0) : "N/A"],
    ["Motivation (sur 100)", t.profile?.motivation?.value ?? "N/A", o.profile?.motivation?.value ?? "N/A"],
  ];
  // Qui peut bloquer le match : l'équipe qui a le moins de chances de marquer.
  const weak = m.available ? (scoreT <= scoreO ? [a, scoreT, b] : [b, scoreO, a]) : null;
  const who = (x) => `équipe ${x.tier}, ${x.style}`, mu = m.matchup;
  const muHtml = mu ? `<p class="note"><b>L'affiche :</b> ${esc(a)} (${esc(who(p.home ? mu.home : mu.away))}) contre ${esc(b)} (${esc(who(p.home ? mu.away : mu.home))}). ${mu.past ? `Entre 2021 et 2026, sur ${mu.past.matches} matchs de ce type, les deux ont marqué ${fr(mu.past.both_pct, 0)} % du temps.` : "Trop peu de matchs de ce type depuis 2021 pour donner un chiffre."} Modèle de buts seul : ${fr(mu.model_pct, 0)} %, corrigé par les profils : ${fr(m.both_score, 0)} %.
      <br><span class="fine">Niveau : points par match (grosse dès 1,8, petite sous 1,1). Style : ouverte (attaque et encaisse beaucoup), dominatrice (attaque, encaisse peu), fragile (attaque peu, encaisse beaucoup), fermée (peu des deux).</span></p>` : "";
  const head = m.available ? `<p style="margin-bottom:10px">${pill("", "Estimation")} ${conf(m.confidence)}</p>
    <div class="rings" style="grid-template-columns:repeat(3,1fr)">
      <div>${ring(m.both_score, { size: 108, stroke: 12, text: Math.round(m.both_score) + "%", color: "var(--green)" })}<div class="lab">Les deux<br>marquent</div></div>
      <div>${ring(scoreT, { size: 96, stroke: 11, text: Math.round(scoreT) + "%" })}<div class="lab">${esc(a)}<br>marque</div></div>
      <div>${ring(scoreO, { size: 96, stroke: 11, text: Math.round(scoreO) + "%", color: "var(--orange)" })}<div class="lab">${esc(b)}<br>marque</div></div></div>
    <p class="note"><b>${openness(m.both_score)[0].toUpperCase() + openness(m.both_score).slice(1)}.</b> Ce qui peut le bloquer : ${esc(weak[0])} ne marque pas (${fr(100 - weak[1], 0)} % de chances), face à ${esc(weak[2])}.</p>${muHtml}`
    : `<p class="note">Estimation : N/A. ${esc(m.reason)}.</p>`;
  return `${head}
    <table style="width:100%;margin-top:12px"><tr><th></th><th class="r">${esc(a)}</th><th class="r">${esc(b)}</th></tr>${rows.map((r) => `<tr><td>${esc(r[0])}</td><td class="r num">${esc(String(r[1]))}</td><td class="r num">${esc(String(r[2]))}</td></tr>`).join("")}</table>
    <p class="fine">Résultats : toutes les compétitions suivies. Tirs et buts attendus : championnat seul. La chance vient du modèle de buts (force des attaques et des défenses, adversaires, domicile, absents annoncés, forme et motivation), corrigé en championnat par le niveau et le style des deux équipes (réglé sur 16 000 matchs, gain faible). Le tableau sert à comprendre le match. Ce n'est pas un conseil de pari.</p>`;
}

function bttsCard(w, name, i) {
  const s = w?.btts, o = s?.overall;
  if (!o) return "";
  const one = (x, label, color) => `<div>${ring(x ? x.both_pct : null, { size: 108, stroke: 12, text: x ? Math.round(x.both_pct) + "%" : null, color })}<div class="lab">${label}<br>${x ? `${x.both} sur ${x.played}` : ""}</div></div>`;
  return `<section class="card" style="--i:${i}"><div class="eyebrow">Les deux marquent ${pill("fait", "Fait")}</div>
    <h2>${o.both} fois sur ${o.played}, les deux équipes ont marqué</h2><p class="sub num">${esc(short(name))} marque dans ${fr(o.scored_pct, 0)} % de ses matchs et encaisse dans ${fr(o.conceded_pct, 0)} %.</p>
    <div class="rings" style="margin-top:18px;grid-template-columns:repeat(3,1fr)">${one(o, "En général", "var(--green)")}${one(s.home, "À domicile", "var(--blue)")}${one(s.away, "À l'extérieur", "var(--teal)")}</div>
    <p style="margin-top:12px">5 derniers : ${seqB(s.last5)}</p></section>`;
}

function winCard(w, name, i) {
  if (!w) return `<section class="card" style="--i:${i}"><div class="eyebrow">Statistiques de victoire</div><p class="note">Aucun match terminé dans les compétitions couvertes.</p></section>`;
  const o = w.overall, st = w.streaks || {}, pct = (r) => (r ? r.win_pct : null);
  const names = { SA: "Serie A", CL: "Ligue des champions", PL: "Premier League", PD: "Liga", BL1: "Bundesliga", FL1: "Ligue 1" };
  const rows = [
    ...Object.entries(w.by_competition || {}).map(([k, r]) => [names[k] || k, r]),
    ["Contre le haut du classement", w.vs_top_half], ["Contre le bas du classement", w.vs_bottom_half],
    ["10 derniers matchs", w.last10], ["5 derniers matchs", w.last5]].filter(([, r]) => r);
  return `<section class="card" style="--i:${i}"><div class="eyebrow">Statistiques de victoire ${pill("fait", "Fait")}</div>
    <h2>${esc(short(name))} gagne ${fr(o.win_pct)} % de ses matchs</h2><p class="sub num">${o.won} victoires, ${o.draw} nuls, ${o.lost} défaites en ${o.played} matchs · ${fr(o.points_per_game, 2)} point par match</p>
    <div class="rings" style="margin-top:18px">
      <div>${ring(o.win_pct, { size: 108, stroke: 12, text: Math.round(o.win_pct) + "%", color: "var(--green)" })}<div class="lab">Victoires<br>en général</div></div>
      <div>${ring(pct(w.home), { size: 108, stroke: 12, text: w.home ? Math.round(w.home.win_pct) + "%" : null, color: "var(--blue)" })}<div class="lab">Victoires<br>à domicile</div></div>
      <div>${ring(pct(w.away), { size: 108, stroke: 12, text: w.away ? Math.round(w.away.win_pct) + "%" : null, color: "var(--teal)" })}<div class="lab">Victoires<br>à l'extérieur</div></div>
      <div>${ring(o.unbeaten_pct, { size: 108, stroke: 12, text: Math.round(o.unbeaten_pct) + "%", color: "var(--gray)" })}<div class="lab">Matchs<br>sans défaite</div></div></div>
    <h3>Taux de victoire selon le contexte</h3>
    ${hbars(rows.map(([label, r]) => ({ label, sub: `${r.won} V · ${r.draw} N · ${r.lost} D`, value: fr(r.win_pct, 0) + " %", tip: `${label} : ${r.won} victoires sur ${r.played} matchs`, parts: [{ value: r.win_pct, color: "var(--green)" }] })), { max: 100 })}
    <div class="stat3">
      <div><b>${st.current_wins || 0}</b>victoires de suite, en cours</div>
      <div><b>${st.current_unbeaten || 0}</b>matchs sans défaite, en cours</div>
      <div><b>${st.longest_wins || 0}</b>plus longue série de victoires</div>
      <div><b>${fr(o.clean_sheet_pct, 0)} %</b>matchs sans encaisser</div>
      <div><b>${fr(o.scored_2_plus_pct, 0)} %</b>matchs avec 2 buts ou plus</div>
      <div><b>${fr(o.failed_to_score_pct, 0)} %</b>matchs sans marquer</div></div>
    <p class="fine">Compétitions couvertes par la source gratuite uniquement, hors coupe nationale.</p></section>`;
}

function duel(p, team) {
  const t = p.facts.team.profile, o = p.facts.opponent.profile, a = short(team.name), b = short(p.opponent);
  if (!t) return "";
  const ym = ydayOf(state.data[state.slug])?.matches?.[p.key] || {};
  const pair = (label, x, y, pv0) => { const pv = pv0 || [null, null]; return `<div><div class="rings" style="grid-template-columns:1fr 1fr">
      <div>${ring(x?.value ?? null, { size: 100, stroke: 11, color: "var(--blue)", sub: "/100", prev: pv[0] })}<div class="lab">${esc(a)} ${trendMark(x?.value, pv[0], 0)}</div></div>
      <div>${ring(y?.value ?? null, { size: 100, stroke: 11, color: "var(--orange)", sub: "/100", prev: pv[1] })}<div class="lab">${esc(b)} ${trendMark(y?.value, pv[1], 0)}</div></div></div>
    <p style="text-align:center;font-weight:600;margin-top:8px">${esc(label)}</p>
    <details class="more"><summary>Détail ${esc(a)}</summary>${components(x)}</details>
    ${y ? `<details class="more" style="margin-top:0"><summary>Détail ${esc(b)}</summary>${components(y)}</details>` : `<p class="fine" style="text-align:center">${esc(b)} : N/A, équipe hors des compétitions couvertes.</p>`}</div>`; };
  return `<h3>Forme et motivation ${pill("", "Estimation")}</h3><div class="duo">${pair("Note de forme globale", t.form_score, o?.form_score, ym.form)}${pair("Motivation pour ce match", t.motivation, o?.motivation, ym.motivation)}</div>
    ${fairNote(p, a, b)}
    <p class="fine">La motivation ne se mesure pas : cette note additionne ce qui la rend probable (enjeu, déclarations, série, fraîcheur). Confiance toujours faible.</p>`;
}

function fairNote(p, a, b) {
  const c = p.facts.comparable || {}, line = (x, name) => (!x ? "" : `<div class="comp"><div class="top2"><span>${name}, à armes égales</span><span><b style="color:var(--blue)">${x.team}</b> – <b style="color:var(--orange)">${x.opponent}</b></span></div>
    <p>Comparé sur : ${esc(x.on.join(", ").toLowerCase())}.</p>${x.left_out.length ? `<p>Laissé de côté, car connu pour une seule des deux équipes : ${esc(x.left_out.join(", ").toLowerCase())}.</p>` : ""}</div>`);
  const body = line(c.form, "Forme") + line(c.motivation, "Motivation");
  return body ? `<div class="note" style="margin-top:14px"><b>Comparaison équitable.</b> Les anneaux montrent la note complète de chaque équipe. Ci-dessous, les deux équipes sont notées sur les seuls critères disponibles pour les deux, ${esc(a)} en bleu et ${esc(b)} en orange.${body}</div>` : "";
}

function compareRows(p) {
  const t = p.facts.team, o = p.facts.opponent, tp = t.profile || {}, op = o.profile || {}, tw = tp.win_stats || {}, ow = op.win_stats || {};
  const cf = p.facts.comparable?.form, cm = p.facts.comparable?.motivation;
  const ym = ydayOf(state.data[state.slug])?.matches?.[p.key] || {}, pv = (k, i) => (ym[k] ? ym[k][i] : null);
  const venueT = p.home ? tw.home : tw.away, venueO = p.home ? ow.away : ow.home, g = (r, k) => (r ? r[k] : null);
  return [
    { label: "Forme, sur les mêmes critères des deux côtés", teamPrev: pv("cmp_form", 0), oppPrev: pv("cmp_form", 1), lower: false, team: cf?.team ?? tp.form_score?.value ?? null, opp: cf?.opponent ?? op.form_score?.value ?? null },
    { label: "Motivation, sur les mêmes critères des deux côtés", teamPrev: pv("cmp_motivation", 0), oppPrev: pv("cmp_motivation", 1), lower: false, team: cm?.team ?? tp.motivation?.value ?? null, opp: cm?.opponent ?? op.motivation?.value ?? null },
    { label: "Victoires, en % des matchs", teamPrev: pv("win_pct", 0), oppPrev: pv("win_pct", 1), lower: false, team: g(tw.overall, "win_pct"), opp: g(ow.overall, "win_pct") },
    { label: `Victoires ${p.home ? "à domicile" : "à l'extérieur"} pour ${short(t.name)}, ${p.home ? "à l'extérieur" : "à domicile"} pour l'adversaire, en %`, team: g(venueT, "win_pct"), opp: g(venueO, "win_pct") },
    { label: "Points par match", team: g(tw.overall, "points_per_game"), opp: g(ow.overall, "points_per_game") },
    { label: "Points sur les 5 derniers matchs", teamPrev: pv("last5", 0), oppPrev: pv("last5", 1), lower: false, team: t.form_last5?.points ?? null, opp: o.form_last5?.points ?? null },
    { label: "Buts marqués par match", team: g(tw.overall, "goals_for_per_game"), opp: g(ow.overall, "goals_for_per_game") },
    { label: "Buts encaissés par match (moins = mieux)", teamPrev: pv("ga", 0), oppPrev: pv("ga", 1), lower: true, team: g(tw.overall, "goals_against_per_game"), opp: g(ow.overall, "goals_against_per_game") },
    { label: "Matchs sans encaisser, en %", team: g(tw.overall, "clean_sheet_pct"), opp: g(ow.overall, "clean_sheet_pct") },
    { label: "Matchs avec 2 buts ou plus, en %", team: g(tw.overall, "scored_2_plus_pct"), opp: g(ow.overall, "scored_2_plus_pct") },
    { label: "Victoires contre la 1re moitié du classement, en %", team: g(tw.vs_top_half, "win_pct"), opp: g(ow.vs_top_half, "win_pct") },
    { label: "Victoires de suite, en cours", team: tw.streaks?.current_wins ?? null, opp: ow.streaks?.current_wins ?? null },
    { label: "Jours de repos avant le match", team: tp.rest_days ?? null, opp: op.rest_days ?? null },
  ];
}

function history(p, team) {
  const h = p.facts.head_to_head, c = p.facts.common_opponents, a = short(team.name), b = short(p.opponent);
  const res = (r) => `<span class="res ${esc(r.result)}">${r.goals_for}-${r.goals_against}</span> <span class="sub">${r.home ? "dom." : "ext."}</span>`;
  const h2h = h === null ? "" : `<h3>Confrontations directes cette saison ${pill("fait", "Fait")}</h3>` + (h.length
    ? `<div class="chips">${h.map((r) => `<span class="chip">${day(r.date)} · ${res(r)} ${esc(r.competition)}</span>`).join("")}</div>`
    : `<p class="note">Les deux équipes ne se sont pas encore rencontrées cette saison dans les compétitions couvertes.</p>`);
  const common = !c ? "" : `<h3>Contre les mêmes adversaires ${pill("fait", "Fait")}</h3>
    <p class="sub">Sur ${c.count} match(s) comparables : ${esc(a)} prend ${fr(c.team_points_per_game, 2)} point par match, ${esc(b)} ${fr(c.opp_points_per_game, 2)}.</p>
    <div class="scroll"><table><tr><th>Adversaire commun</th><th>${esc(a)}</th><th>${esc(b)}</th></tr>
    ${c.matches.map((m) => `<tr><td>${esc(short(m.opponent))}</td><td>${res(m.team)}</td><td>${res(m.opp)}</td></tr>`).join("")}</table></div>`;
  return h2h + common;
}

// ---------- écussons et couleurs de club ----------
const COLORS = { "sky blue": "#5aa9e6", "light blue": "#5aa9e6", "royal blue": "#1d4ed8", "navy blue": "#14213d", navy: "#14213d", blue: "#0a5cff",
  red: "#d70015", claret: "#7b1e3c", maroon: "#7a1f2b", garnet: "#7a1f2b", burgundy: "#7b1e3c", crimson: "#b3122d", yellow: "#f5c400", gold: "#c9a227",
  amber: "#f5a300", orange: "#ff7a00", green: "#1f9d55", purple: "#6e3fc4", violet: "#6e3fc4", pink: "#e75480", black: "#1c1c1e", white: "#f2f2f7", grey: "#8e8e93", gray: "#8e8e93" };
function teamColor(text) {
  const found = String(text || "").toLowerCase().split("/").map((p) => p.trim()).map((p) => COLORS[p] || COLORS[Object.keys(COLORS).find((k) => p.includes(k))]).filter(Boolean);
  return found.find((c) => c !== COLORS.white && c !== COLORS.black) || found[0] || "#636366";
}
function band(text) {
  const c = teamColor(text), n = parseInt(c.slice(1), 16), lum = (0.299 * (n >> 16) + 0.587 * ((n >> 8) & 255) + 0.114 * (n & 255)) / 255;
  return `background:radial-gradient(130% 150% at 0% 0%, color-mix(in srgb, ${c} 82%, #fff) 0%, ${c} 46%, color-mix(in srgb, ${c} 62%, #000) 100%);color:${lum > 0.68 ? "#1c1c1e" : "#fff"}`;
}
// Écussons absents de la source habituelle : image publique d'une autre banque, vérifiée à la main.
const CREST_URL = { 866773: "https://media.api-sports.io/football/teams/1393.png" };
function crest(id, name, size = 28) {
  // L'écusson s'affiche seul. Les initiales ne servent que de secours, si l'image est absente ou introuvable.
  const ini = short(name).split(/\s+/).map((w) => w[0]).join("").slice(0, 2).toUpperCase();
  return `<span class="crest ${id ? "" : "none"}" style="--s:${size}px" aria-hidden="true">${id ? `<img src="${CREST_URL[Number(id)] ? CREST_URL[Number(id)] : Number(id) >= 900000 ? `https://cdn.sportmonks.com/images/soccer/teams/${(Number(id) - 900000) % 32}/${Number(id) - 900000}.png` : `https://crests.football-data.org/${Number(id)}.png`}" alt="" loading="lazy" decoding="async" onerror="this.parentNode.classList.add('none');this.remove()">` : ""}<b>${esc(ini)}</b></span>`;
}

// ---------- filtre des matchs à venir ----------
// Quatre réglages. À leur valeur de départ, ils ne filtrent rien.
const FILTER0 = { days: 14, win: 40, draw: 40, odd: 1, both: 40 };
const PERIODS = [[1, "Aujourd'hui et demain"], [3, "3 jours"], [7, "7 jours"], [14, "2 semaines"]];
// Le favori = l'équipe à qui le modèle donne le plus de chances de gagner.
function favOf(m) {
  if (!m.probs) return null;
  const side = m.probs.home >= m.probs.away ? "home" : "away";
  return { side, name: short(m[side].name), prob: m.probs[side], odd: m.odds ? m.odds[side] : null };
}
function filterActive() { const f = state.filter || FILTER0; return f.days < FILTER0.days || f.win > FILTER0.win || f.draw < FILTER0.draw || f.odd > FILTER0.odd || f.both > FILTER0.both; }
function passes(m) {
  const f = state.filter || FILTER0, v = favOf(m);
  if (f.days < FILTER0.days) {   // jusqu'à la fin du dernier jour de la période
    const end = new Date(); end.setHours(23, 59, 59, 999); end.setDate(end.getDate() + f.days);
    if (new Date(m.kickoff) > end) return false;
  }
  if (f.win > FILTER0.win && (!v || v.prob < f.win)) return false;
  if (f.draw < FILTER0.draw && (!m.probs || m.probs.draw > f.draw)) return false;
  if (f.odd > FILTER0.odd && (!v || v.odd == null || v.odd < f.odd)) return false;
  if (f.both > FILTER0.both && (!m.btts || m.btts.both < f.both)) return false;
  return true;
}
function filterLabels() {
  const f = state.filter || FILTER0;
  return { win: f.win > FILTER0.win ? `${f.win} % ou plus` : "sans limite", draw: f.draw < FILTER0.draw ? `${f.draw} % ou moins` : "sans limite",
    odd: f.odd > FILTER0.odd ? `${odd(f.odd)} ou plus` : "sans limite", both: f.both > FILTER0.both ? `${f.both} % ou plus` : "sans limite" };
}
function filterButton() {
  const n = filterActive() ? (state.fxAll || []).filter(passes).length : null;
  return `<button class="chip ${filterActive() || state.filterOpen ? "on" : ""}" id="fx-toggle" aria-expanded="${Boolean(state.filterOpen)}" aria-controls="fx-filter">Filtres${n === null ? "" : ` · ${n}`}</button>`;
}
function filterPanel() {
  const f = state.filter || FILTER0, l = filterLabels();
  const line = (key, title, min, max, step, value, label, hint, off) => `<label class="flt"><span class="t">${title}<b data-out="${key}">${label}</b></span>
    <input type="range" data-flt="${key}" min="${min}" max="${max}" step="${step}" value="${value}" aria-label="${title}"${off ? " disabled" : ""}><span class="fine">${hint}</span></label>`;
  const noOdds = !(state.fxAll || []).some((m) => m.odds);
  return `<div id="fx-filter" class="fltbox" ${state.filterOpen ? "" : "hidden"}>
    <div class="flt"><span class="t">Période</span>
      <div class="chips" role="group" aria-label="Période" style="margin-top:8px">${PERIODS.map(([d, name]) => `<button class="chip ${f.days === d ? "on" : ""}" data-days="${d}" aria-pressed="${f.days === d}">${name}</button>`).join("")}</div></div>
    <p class="fine flt-titre">Victoire et cote</p>
    <div class="flts">
      ${line("win", "Chances de victoire du favori", 40, 90, 5, f.win, l.win, "Le favori est l'équipe à qui notre analyse donne le plus de chances de gagner.")}
      ${line("draw", "Chances de match nul", 10, 40, 1, f.draw, l.draw, "Pour écarter les matchs que l'analyse juge serrés.")}
      ${line("odd", "Cote du favori", 1, 3, 0.05, f.odd, l.odd, noOdds ? "Aucune cote disponible en ce moment : ce réglage est bloqué." : "Cote du bookmaker pour la victoire du favori. Un match sans cote connue est écarté dès que ce critère est réglé.", noOdds)}
    </div>
    <p class="fine flt-titre">Les deux marquent</p>
    <div class="flts">
      ${line("both", "Chance que les deux marquent", 40, 75, 5, f.both, l.both, "Un match sans estimation est écarté dès que ce critère est réglé.")}
    </div>
    <div class="row" style="justify-content:space-between;margin-top:14px;gap:12px"><span class="sub" id="fx-count">${filterActive() ? "" : "Aucun critère réglé : tous les matchs sont affichés."}</span><button class="chip" id="fx-reset">Tout remettre à zéro</button></div>
    <p class="fine">Les matchs retenus s'affichent dans le calendrier juste en dessous. Outil de tri, pas un conseil de pari : les probabilités sont des estimations.</p></div>`;
}
function fxList() {
  const all = state.fxAll || [], row = state.fxRow;
  if (!all.length) return `<p class="note">Aucun match à venir connu.</p>`;
  if (!filterActive()) {
    const first = all.slice(0, 15), later = all.slice(15);
    return `<div class="fxs">${first.map(row).join("")}</div>
      ${later.length ? `<details class="more fold"><summary><span>${later.length > 1 ? `Les ${later.length} matchs suivants` : "Le match suivant"}</span><small>jusqu'au ${fmt(later[later.length - 1].kickoff, { day: "numeric", month: "long" })}</small></summary>
        <div class="fxs">${later.map(row).join("")}</div></details>` : ""}`;
  }
  const hit = all.filter(passes), f = state.filter || FILTER0;
  // Rappel du favori et de sa cote, seulement quand un filtre de victoire ou de cote est réglé.
  const fav = f.win > FILTER0.win || f.draw < FILTER0.draw || f.odd > FILTER0.odd;
  const note = (m) => { const v = fav && favOf(m); return v ? `<div class="fav">Favori : <b>${esc(v.name)}</b> · ${fr(v.prob, 0)} %${v.odd != null ? ` · cote ${odd(v.odd)}` : " · cote inconnue"} · nul ${fr(m.probs.draw, 0)} %</div>` : ""; };
  return `<p class="sub" style="margin:12px 0 4px"><b>${hit.length}</b> match${hit.length > 1 ? "s retenus" : " retenu"} par le filtre, sur ${all.length}.</p>
    ${hit.length ? `<div class="fxs">${hit.map((m) => row(m).replace(/<\/div>\s*$/, note(m) + "</div>")).join("")}</div>` : `<p class="note">Aucun match ne remplit ces critères. Desserre un réglage.</p>`}`;
}
function bindMatchRows(root) {
  root.querySelectorAll("[data-open]").forEach((el) => {
    el.addEventListener("click", () => openTeam(el.dataset.open, "matchs", { key: el.dataset.key, kickoff: el.dataset.kickoff, home: el.dataset.home, away: el.dataset.away, competition: el.dataset.comp }));
    el.addEventListener("pointerenter", () => loadTeam(el.dataset.open), { once: true });
    el.addEventListener("touchstart", () => loadTeam(el.dataset.open), { once: true, passive: true });
  });
  bindTips(root);
}
function bindFilter() {
  const box = $("#fx-filter"), list = $("#fx-list"), btn = $("#fx-toggle");
  if (!box || !list || !btn) return;
  const refresh = () => { const l = filterLabels(), f = state.filter || FILTER0, on = filterActive();
    Object.keys(l).forEach((k) => { const o = box.querySelector(`[data-out="${k}"]`); if (o) o.textContent = l[k]; });
    box.querySelectorAll("[data-days]").forEach((b) => { const hit = Number(b.dataset.days) === f.days; b.classList.toggle("on", hit); b.setAttribute("aria-pressed", String(hit)); });
    const n = (state.fxAll || []).filter(passes).length;
    $("#fx-count").textContent = on ? `${n} match${n > 1 ? "s retenus" : " retenu"} sur ${(state.fxAll || []).length}` : "Aucun critère réglé : tous les matchs sont affichés.";
    btn.textContent = "Filtres" + (on ? ` · ${n}` : ""); btn.classList.toggle("on", on || state.filterOpen);
    list.innerHTML = fxList(); bindMatchRows(list);
    const card = $("#next-card"); if (card) card.hidden = false; };
  btn.addEventListener("click", () => { state.filterOpen = !state.filterOpen; box.hidden = !state.filterOpen;
    btn.setAttribute("aria-expanded", String(state.filterOpen)); btn.classList.toggle("on", filterActive() || state.filterOpen); });
  box.querySelectorAll("[data-flt]").forEach((inp) => inp.addEventListener("input", () => {
    state.filter = { ...(state.filter || FILTER0), [inp.dataset.flt]: Number(inp.value) }; refresh(); }));
  box.querySelectorAll("[data-days]").forEach((b) => b.addEventListener("click", () => {
    state.filter = { ...(state.filter || FILTER0), days: Number(b.dataset.days) }; refresh(); }));
  $("#fx-reset").addEventListener("click", () => { state.filter = { ...FILTER0 };
    box.querySelectorAll("[data-flt]").forEach((inp) => { inp.value = FILTER0[inp.dataset.flt]; }); refresh(); });
}

// ---------- Mes équipes ----------
function renderEquipes() {
  const next = (state.next || []).filter((m) => new Date(m.kickoff) > Date.now() - 2 * 3600e3);
  state.fxAll = next;
  const row = (m) => { const b = m.btts, w = m.probs;
    // Chance de victoire à côté de chaque équipe, puis le nul (estimation du modèle, à 90 minutes).
    const dot = (c) => `<i class="wdot" style="background:var(--${c})"></i>`;
    const cote = (key) => (m.odds?.[key] != null ? `<span class="ct">cote <b>${odd(m.odds[key])}</b></span>` : "");
    const side = (t, v, c, key) => `<span>${crest(t.id, t.name, 26)}<span class="nom">${esc(short(t.name))}</span>${w ? `<b class="wp">${dot(c)}${fr(v, 0)} %</b>` : ""}${cote(key)}</span>`;
    // D'où vient la cote, quand ce n'est pas Winamax.
    const autre = m.odds && m.book && m.book !== "Winamax" ? `<span class="ct">(${esc(m.book)})</span>` : "";
    return `<div class="fx tap" data-open="${esc(m.slug)}" data-key="${esc(m.key || "")}" data-kickoff="${esc(m.kickoff)}" data-home="${esc(m.home.name)}" data-away="${esc(m.away.name)}" data-comp="${esc(m.competition)}" data-tip="${esc(m.competition)} · ouvre l'analyse de ce match">
      <div class="when"><b>${fmt(m.kickoff, { weekday: "short", day: "numeric", month: "short" })}</b><span>${fmt(m.kickoff, { hour: "2-digit", minute: "2-digit" })}</span></div>
      <div class="who">${side(m.home, w?.home, "blue", "home")}${side(m.away, w?.away, "orange", "away")}${w ? `<span class="nul">Match nul<b class="wp">${dot("gray")}${fr(w.draw, 0)} %</b>${cote("draw")}${autre}</span>` : ""}${m.odds ? "" : `<span class="nul">Cote pas encore connue</span>`}</div>
      <div class="odds bars2"><div>${w ? `${winBar(w)}<span class="num">Victoire</span>` : ""}</div><div>${b ? `${bttsBar(b.both)}<span class="num">Les deux marquent <b>${fr(b.both, 0)} %</b></span><span class="num cote">${openness(b.both)}</span>` : `<span class="sub">estimation N/A</span>`}
        ${m.frozen ? pill("frozen", "Figée", LOCK) : ""}</div></div></div>`; };
  state.fxRow = row;
  const first = next.slice(0, 15), later = next.slice(15), rows = first.map(row).join("");
  const cards = state.teams.map((t, i) => {
    const s = t.summary || {};
    return `<section class="card c6 tap teamcard" style="--i:${i + 2}" data-team="${esc(t.slug)}" data-name="${esc(norm(t.name + " " + (s.short || "")))}">
      <div class="band" style="${band(s.colors)}">${crest(t.fd_id, t.name, 52)}<div><h2>${esc(s.short || t.name)} ${s.breaking ? `<span class="pill" style="background:#fff;color:#d70015;vertical-align:3px">${s.breaking} alerte${s.breaking > 1 ? "s" : ""}</span>` : ""}</h2>
        <p>${s.standing ? `${esc(s.standing.competition)} · ${s.standing.position}e sur ${s.standing.teams} · ${s.standing.points} pts` : "Classement national N/A"}${s.style ? ` · style ${esc(s.style)}` : ""}</p></div></div>
      <p class="sub" style="margin-top:14px">${s.next ? `Prochain match : ${esc(short(s.next.opponent))}, ${dateTime(s.next.kickoff)} (${s.next.home ? "domicile" : "extérieur"})` : "Aucun match à venir connu"}</p>
      <div class="rings" style="margin:16px 0 6px;grid-template-columns:repeat(3,1fr)">
        <div>${ring(s.form?.value ?? null, { size: 96, stroke: 11, sub: "/100", color: tone(s.form?.value), prev: s.form?.before_last?.value ?? undefined, tipText: s.form?.before_last ? `Avant le dernier match (${s.form.before_last.match}) : ${s.form.before_last.value}/100. Foncé : niveau d'avant. Vif : gain. Clair : perte.` : "" })}<div class="lab">Forme<br>globale ${trendMark(s.form?.value, s.form?.before_last?.value, 0)}</div></div>
        <div>${ring(s.motivation?.value ?? null, { size: 96, stroke: 11, sub: "/100", color: tone(s.motivation?.value), prev: s.prev?.motivation ?? undefined })}<div class="lab">Motivation<br>prochain match ${trendMark(s.motivation?.value, s.prev?.motivation, 0)}</div></div>
        <div>${ring(s.btts?.overall?.both_pct ?? null, { size: 96, stroke: 11, text: s.btts?.overall ? Math.round(s.btts.overall.both_pct) + "%" : null, color: "var(--green)", prev: s.btts?.before_last ?? undefined })}<div class="lab">Les deux marquent<br>${s.btts?.overall ? `${s.btts.overall.both} sur ${s.btts.overall.played}` : ""} ${trendMark(s.btts?.overall?.both_pct, s.btts?.before_last, 0)}</div></div></div>
      ${s.form?.before_last ? `<p class="fine">Forme : écart dû au dernier match (${esc(s.form.before_last.match)}).${s.prev?.method_changed ? " Motivation : écart visible à partir de demain, le calcul ayant changé aujourd'hui." : ""}</p>` : s.prev?.method_changed ? `<p class="fine">Écarts de forme et de motivation : visibles à partir de demain, la méthode de calcul ayant changé aujourd'hui.</p>` : ""}
      ${depthLine(s.depth)}
      <div class="row" style="justify-content:space-between;margin-top:10px">${seqB(s.btts?.last5)}<span class="pill fait">Voir l'analyse</span></div></section>`;
  }).join("");
  const url = state.repo ? `https://github.com/${esc(state.repo)}/actions/workflows/add-team.yml` : null;
  return `<section class="card" style="--i:0"><div class="row" style="justify-content:space-between"><div class="grow"><div class="eyebrow">${state.teams.length} équipes suivies</div><h2>Trouver une équipe</h2></div>
      <div class="row" style="flex:1 1 300px;gap:8px;flex-wrap:nowrap"><input id="team-search" type="search" placeholder="Chercher une équipe" aria-label="Chercher une équipe" style="flex:1 1 160px;min-width:0;font-size:1rem;padding:10px 14px">${filterButton()}</div></div>
      ${filterPanel()}${state.db ? `<p class="fine" style="margin-top:10px">Base de données : ${state.db.teams} équipes déjà observées (suivies, adversaires et clubs de leurs championnats), ${state.db.sheets} feuilles de match détaillées depuis le ${day(state.db.first)}. Elle grossit à chaque collecte et sert dès qu'une de ces équipes devient un adversaire.</p>` : ""}</section>
    <section class="card" style="--i:1" id="next-card"><div class="eyebrow">Calendrier ${pill("fait", "Fait")}</div><h2>${first.length > 1 ? `Les ${first.length} prochains matchs` : "Prochain match"}</h2>
      <p class="sub">Toutes équipes confondues, du plus proche au plus lointain. À côté de chaque équipe : sa chance de gagner (estimation), puis sa cote Winamax quand elle est connue. Barre de gauche : victoire (bleu à domicile, gris nul, orange à l'extérieur). Barre de droite : en vert la chance que les deux marquent, en rouge qu'une seule ou aucune.</p>
      <div id="fx-list">${fxList()}</div></section>
    ${pastCard(2)}
    ${cards}
    <section class="card c6" style="--i:${state.teams.length + 2}" data-name="ajouter"><div class="eyebrow">Ajouter une équipe</div><h2>Suivre une nouvelle équipe</h2>
    <p class="sub">Il suffit de donner son nom. Le système la retrouve, puis la collecte s'en occupe toute seule.</p>
    <div class="prose"><h3>Comment faire</h3><p>1. Ouvre ${url ? `<a href="${url}" target="_blank" rel="noopener noreferrer">la page « Ajouter une équipe »</a>` : "l'onglet Actions du dépôt GitHub, puis « Ajouter une équipe »"}.<br>
      2. Clique sur « Run workflow », écris le nom (par exemple Bologna) et valide.<br>3. L'équipe apparaît ici après le passage suivant.</p>
      <h3>Championnats possibles</h3><p>Serie A, Premier League, Liga, Bundesliga, Ligue 1, Eredivisie, Primeira Liga, Championship, Série A brésilienne.</p></div></section>`;
}

// ---------- mise en page ----------
const RENDER = { equipes: renderEquipes, diagnostic: renderDiagnostic, matchs: renderMatchs, joueurs: renderJoueurs, presse: renderPresse, verification: renderVerification };
let observer;

function reveal(quiet) {
  // Les graphiques s'animent une seule fois, à l'ouverture d'un onglet. Rien ne se rejoue en faisant défiler
  // la page, ni quand on filtre, trie ou choisit un joueur.
  const cards = main.querySelectorAll(".card");
  if (quiet) { main.classList.add("still"); cards.forEach((c) => c.classList.add("in")); return; }
  main.classList.remove("still");
  requestAnimationFrame(() => requestAnimationFrame(() => cards.forEach((c) => c.classList.add("in"))));
}

function moveThumb() {
  const b = $('#tabs button[aria-selected="true"]'), t = $("#thumb");
  if (!b) return;
  t.style.width = b.offsetWidth + "px"; t.style.transform = `translateX(${b.offsetLeft}px)`;
}

function setTab(tab) {
  state.focus = null; state.tab = tab;
  document.querySelectorAll("#tabs button").forEach((x) => x.setAttribute("aria-selected", String(x.dataset.tab === tab)));
  moveThumb(); render(); window.scrollTo({ top: 0 });
}

function render(quiet = false) {
  const d = state.data[state.slug];
  if (!d) { main.innerHTML = `<section class="card in"><p class="note">Données indisponibles.</p></section>`; return; }
  $("#team-name").textContent = state.tab === "equipes" ? "Mes équipes" : d.team.name;
  try { main.innerHTML = RENDER[state.tab](d); } catch (e) {
    console.error(e);
    main.innerHTML = `<section class="card in"><h2>Cet écran n'a pas pu s'afficher</h2><p class="sub">Une donnée inattendue a bloqué l'affichage. Le reste du site fonctionne.</p>
      <p class="fine">Détail technique : ${esc(e.message)}</p><p style="margin-top:12px"><button class="chip on" onclick="location.reload()">Recharger la page</button></p></section>`;
    return;
  }
  main.querySelectorAll("[data-team]").forEach((el) => {
    el.addEventListener("click", () => openTeam(el.dataset.team, "diagnostic"));
    el.addEventListener("pointerenter", () => loadTeam(el.dataset.team), { once: true });   // on prend de l'avance dès le survol
    el.addEventListener("touchstart", () => loadTeam(el.dataset.team), { once: true, passive: true });
  });
  main.querySelectorAll(".strong").forEach((box) => box.querySelectorAll("[data-step]").forEach((b) => b.addEventListener("click", (e) => {
    e.stopPropagation();   // on ne recharge pas la page : seul l'anneau change
    const th = state.strongTh = Math.max(50, Math.min(80, (state.strongTh || 55) + Number(b.dataset.step)));
    box.querySelector("output").textContent = th + " %";
    box.querySelector('[data-step="-5"]').disabled = th <= 50; box.querySelector('[data-step="5"]').disabled = th >= 80;
    const out = box.querySelector(".strong-out"); out.innerHTML = strongRing(JSON.parse(box.dataset.strong), th); bindTips(out);
  })));
  bindTips(main); reveal(quiet);
  bindFilter();
  main.querySelectorAll("[data-past]").forEach((el) => el.addEventListener("click", () => openTeam(el.dataset.past, "verification")));
  main.querySelectorAll("[data-open]").forEach((el) => {
    el.addEventListener("click", () => openTeam(el.dataset.open, "matchs", { key: el.dataset.key, kickoff: el.dataset.kickoff, home: el.dataset.home, away: el.dataset.away, competition: el.dataset.comp }));
    el.addEventListener("pointerenter", () => loadTeam(el.dataset.open), { once: true });
    el.addEventListener("touchstart", () => loadTeam(el.dataset.open), { once: true, passive: true });
  });
  $("#team-search")?.addEventListener("input", (e) => { const q = norm(e.target.value);
    main.querySelectorAll(".teamcard").forEach((c) => { c.hidden = q !== "" && !c.dataset.name.includes(q); });
    ["#next-card", "#past-card"].forEach((id) => { const el = $(id); if (el) el.hidden = q !== ""; }); });
  main.querySelectorAll("[data-player]").forEach((tr) => tr.addEventListener("click", () => {
    state.player = tr.dataset.player; render(true); $("#player-detail")?.scrollIntoView({ behavior: "smooth", block: "start" });
  }));
  main.querySelectorAll("[data-goto]").forEach((el) => el.addEventListener("click", () => setTab(el.dataset.goto)));
  $("#season")?.addEventListener("change", (e) => { state.season = e.target.value; state.player = null; render(); });
  $("#sort")?.addEventListener("change", (e) => { state.sort = e.target.value; render(true); });
  main.querySelectorAll("[data-pos]").forEach((b) => b.addEventListener("click", () => { state.pos = b.dataset.pos; render(true); }));
  $("#search")?.addEventListener("input", (e) => { const q = e.target.value.trim().toLowerCase();
    main.querySelectorAll("tr[data-name]").forEach((tr) => { tr.hidden = q !== "" && !tr.dataset.name.includes(q); }); });
  $("#confirmed")?.addEventListener("change", (e) => { state.confirmedOnly = e.target.checked; render(true); });
}

const pending = {};
// Une seule lecture par équipe, même si on clique plusieurs fois : les clics suivants attendent la même réponse.
function loadTeam(slug) {
  if (state.data[slug]) return Promise.resolve(true);
  return (pending[slug] ||= getJSON(`data/${slug}/all.json`).then((j) => {
    delete pending[slug];
    if (j) state.data[slug] = { team: state.teams.find((t) => t.slug === slug), ...j };
    return Boolean(j);
  }));
}

// Ouvre une équipe : l'écran réagit tout de suite, puis se remplit dès que les données arrivent.
async function openTeam(slug, tab, focus = null) {
  state.focus = focus; state.slug = slug; state.tab = tab; state.player = null; state.season = null; state.opening = slug;
  $("#team-select").value = slug;
  document.querySelectorAll("#tabs button").forEach((x) => x.setAttribute("aria-selected", String(x.dataset.tab === tab)));
  moveThumb(); window.scrollTo({ top: 0 });
  const t = state.teams.find((x) => x.slug === slug) || {};
  $("#team-name").textContent = t.name || "";
  if (!state.data[slug]) main.innerHTML = `<section class="card in loading"><div class="row">${crest(t.fd_id, t.name || "", 44)}<div><h2>${esc(t.name || "")}</h2><p class="sub">Chargement de l'analyse…</p></div></div><div class="skel"></div><div class="skel short"></div></section>`;
  const ok = await loadTeam(slug);
  if (state.opening !== slug) return;  // entre-temps, on a demandé une autre équipe
  if (!ok) { main.innerHTML = `<section class="card in"><h2>Analyse indisponible pour l'instant</h2><p class="sub">Les données de ${esc(t.name || "cette équipe")} n'ont pas répondu à temps.</p><p style="margin-top:12px"><button class="chip on" id="retry">Réessayer</button></p></section>`;
    $("#retry").addEventListener("click", () => openTeam(slug, tab)); return; }
  render();
  if (focus) requestAnimationFrame(() => { (document.getElementById("m-" + focus.key) || document.getElementById("m-focus"))?.scrollIntoView({ block: "start" }); window.scrollBy(0, -150); });
}

function stamp(meta) {
  const age = meta.updated_at ? (Date.now() - new Date(meta.updated_at)) / 3600e3 : null;
  // La collecte tourne de 14 h à 1 h, heure de Paris. Le matin, des données de la nuit sont normales : pas d'alerte.
  const h = Number(new Intl.DateTimeFormat("en-GB", { timeZone: "Europe/Paris", hour: "2-digit", hourCycle: "h23" }).format(new Date()));
  const active = h >= 14 || h < 1, late = active && age !== null && age > 3 && !(h === 14 && age < 16);
  $("#updated").innerHTML = `<i class="dot ${late || age === null ? "stale" : active ? "" : "idle"}"></i>Dernière collecte ${dateTime(meta.updated_at)}`
    + (late ? ` <span class="err">· données vieilles de ${Math.round(age)} h, la collecte semble arrêtée</span>` : "")
    + (!active ? ` <span>· prochaine collecte à 14 h</span>` : "")
    + ((meta.errors || []).length ? ` <button type="button" class="err errbtn" aria-expanded="false">· ${meta.errors.length} incident${meta.errors.length > 1 ? "s" : ""} au dernier passage · voir le détail</button>
      <ul class="errlist" hidden>${meta.errors.slice(0, 8).map((e) => `<li>${esc(String(e).slice(0, 300))}</li>`).join("")}</ul>` : "");
  const eb = $("#updated .errbtn");
  if (eb) eb.onclick = () => { const l = $("#updated .errlist"); l.hidden = !l.hidden; eb.setAttribute("aria-expanded", String(!l.hidden)); };
}

async function start() {
  const index = await getJSON("data/index.json");
  if (!index || !index.teams?.length) { $("#updated").textContent = "Aucune donnée publiée pour l'instant."; return; }
  state.teams = index.teams; state.repo = index.repo;
  index.teams.forEach((t) => { if (t.summary?.short) SHORTS[t.name] = t.summary.short; }); state.seasonYear = index.season; state.next = index.next; state.db = index.db; state.backtest = index.backtest; state.past = index.past; state.record = index.record;
  const meta = index.meta || {};
  stamp(meta);
  const select = $("#team-select");   select.innerHTML = state.teams.map((t) => `<option value="${esc(t.slug)}">${esc(t.name)}</option>`).join("");
  select.hidden = state.teams.length < 2;
  select.addEventListener("change", () => openTeam(select.value, state.tab === "equipes" ? "diagnostic" : state.tab));
  $("#tabs").addEventListener("click", (e) => { const b = e.target.closest("button[data-tab]"); if (b) setTab(b.dataset.tab); });
  window.addEventListener("resize", moveThumb);
  state.slug = state.teams[0].slug;
  await loadTeam(state.slug);
  moveThumb(); render();
  // Le site se met à jour tout seul : toutes les 3 minutes, on regarde si une nouvelle collecte est arrivée.
  let seen = meta.updated_at;
  setInterval(async () => {
    if (document.hidden) return;
    const fresh = await getJSON("data/index.json");
    if (!fresh || !fresh.meta || fresh.meta.updated_at === seen) return;
    // Nouvelle collecte : on recharge en arrière-plan, et on ne redessine que si l'utilisateur n'est pas en train d'ouvrir une équipe.
    seen = fresh.meta.updated_at; state.teams = fresh.teams;
    state.next = fresh.next; state.past = fresh.past; state.record = fresh.record;
    const cur = state.slug, j = await getJSON(`data/${cur}/all.json`);
    Object.keys(state.data).forEach((k) => { if (k !== cur) delete state.data[k]; });
    if (j) state.data[cur] = { team: state.teams.find((t) => t.slug === cur), ...j };
    stamp(fresh.meta); if (state.slug === cur && !pending[cur]) render(true);
  }, 180e3);
}

start();

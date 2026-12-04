// Petit serveur Cloudflare (gratuit) qui fait deux choses :
//
// 1. Il sert le site. Les pages et les données sont lues dans le dossier public/
//    du dépôt GitHub privé, donc le site est à jour dès que la collecte a écrit.
// 2. Il déclenche la collecte : toutes les 45 minutes en temps normal, toutes les
//    15 minutes autour d'un match (voir WINDOWS). Plage et rythme : START_HOUR, END_HOUR, BASE_MINUTES.
//
// Réglages (wrangler.toml) : GH_REPO = "compte/depot", GATE = "closed" tant que
// l'accès privé Cloudflare Access n'est pas activé. Secret : GH_TOKEN.

const TYPES = { html: "text/html; charset=utf-8", js: "text/javascript; charset=utf-8", css: "text/css; charset=utf-8",
  json: "application/json; charset=utf-8", txt: "text/plain; charset=utf-8", svg: "image/svg+xml",
  png: "image/png", ico: "image/x-icon", webmanifest: "application/manifest+json; charset=utf-8" };
const MIN = 60e3, FRESH = 45e3, FRESH_CODE = 20e3, STALE_OK = 10 * 60e3;
// Autour d'un match : toutes les 15 minutes de 1 h 45 avant à 30 minutes après le coup d'envoi
// (composition, alertes, gel), puis de nouveau de 1 h 45 à 2 h 45 après (stats du match terminé).
const WINDOWS = [[-105 * MIN, 30 * MIN], [105 * MIN, 165 * MIN]];

function github(env, path, init = {}) {
  return fetch(`https://api.github.com/repos/${env.GH_REPO}/${path}`, {
    ...init,
    headers: { Authorization: `Bearer ${env.GH_TOKEN}`, "User-Agent": "foot-analyse-worker",
      "X-GitHub-Api-Version": "2022-11-28", Accept: "application/vnd.github.raw+json", ...(init.headers || {}) },
  });
}

async function serve(request, env, ctx) {
  if (env.GATE !== "open") {
    return new Response("Site privé : l'accès n'est pas encore activé.", { status: 403, headers: { "content-type": TYPES.txt } });
  }
  if (request.method !== "GET" && request.method !== "HEAD") return new Response("Méthode refusée", { status: 405 });
  let path = decodeURIComponent(new URL(request.url).pathname);
  if (path.endsWith("/")) path += "index.html";
  if (!/^\/[A-Za-z0-9_\-./]+$/.test(path) || path.includes("..")) return new Response("Introuvable", { status: 404 });

  // Le code du site (pages, scripts, styles) doit toujours être à jour : on ne sert jamais une vieille version.
  // Les données, elles, peuvent être servies depuis une copie récente pendant qu'on les rafraîchit.
  const url = new URL(request.url), code = /\.(html|js|css)$/.test(path);
  const cache = caches.default, key = new Request(new URL(path + url.search, request.url).toString());
  const hit = await cache.match(key);
  const age = hit ? Date.now() - Number(hit.headers.get("x-fetched") || 0) : Infinity;
  if (hit && age <= (code ? FRESH_CODE : FRESH)) return forBrowser(hit);
  if (hit && !code && age <= STALE_OK) {  // copie de données encore acceptable : servie tout de suite, rafraîchie derrière
    ctx.waitUntil(load(env, path, false).then((r) => (r.ok ? cache.put(key, stamp(r, path)) : null)).catch(() => null));
    return forBrowser(hit);
  }
  let r;
  try { r = await load(env, path, code); } catch { r = null; }
  if (!r || (!r.ok && r.status !== 404)) return hit ? forBrowser(hit) : new Response("Données momentanément indisponibles", { status: 502 });
  if (r.status === 404) return new Response("Introuvable", { status: 404 });
  const response = stamp(r, path);
  ctx.waitUntil(cache.put(key, response.clone()));
  return forBrowser(response);
}

// La copie du serveur dure une heure, mais le navigateur, lui, redemande à chaque fois :
// une mise à jour du site ou des données est visible dès le rechargement de la page.
function forBrowser(r) {
  const out = new Response(r.body, r);
  out.headers.set("cache-control", "no-cache");
  return out;
}

// Code du site : lu par l'API de GitHub, qui renvoie toujours la dernière version, sans délai.
// Données : lues sur la copie brute publique, plus rapide (jusqu'à 5 minutes de retard), puis l'API en secours.
async function load(env, path, exact) {
  if (!exact) {
    try {
      const raw = await fetch(`https://raw.githubusercontent.com/${env.GH_REPO}/main/public${path}`, { headers: { "User-Agent": "foot-analyse-worker" } });
      if (raw.ok || raw.status === 404) return raw;
    } catch { /* on tente l'API */ }
  }
  return github(env, `contents/public${path}?ref=main`);
}

function stamp(r, path) {
  const ext = path.split(".").pop();
  return new Response(r.body, { headers: {
    "content-type": TYPES[ext] || "application/octet-stream",
    "cache-control": "public, max-age=3600", "x-fetched": String(Date.now()),
    "x-robots-tag": "noindex, nofollow", "x-content-type-options": "nosniff", "referrer-policy": "no-referrer",
  } });
}

async function schedule(event, env) {
  const now = event.scheduledTime;
  let near = false;
  try {
    const r = await github(env, "contents/public/data/schedule.json?ref=main");
    if (r.ok) near = ((await r.json()).kickoffs || []).some((k) => { const d = now - Date.parse(k); return WINDOWS.some(([a, b]) => d >= a && d <= b); });
  } catch { /* sans calendrier, on garde le rythme normal */ }
  // Rythme normal : toutes les BASE_MINUTES entre START_HOUR et END_HOUR, heure de Paris (été comme hiver).
  // En dehors de cette plage, aucune collecte, sauf autour d'un match.
  const parts = new Intl.DateTimeFormat("en-GB", { timeZone: "Europe/Paris", hour: "2-digit", minute: "2-digit", hourCycle: "h23" }).formatToParts(new Date(now));
  const minutes = Number(parts.find((p) => p.type === "hour").value) * 60 + Number(parts.find((p) => p.type === "minute").value);
  const start = Number(env.START_HOUR || 14) * 60, end = Number(env.END_HOUR || 1) * 60, base = Number(env.BASE_MINUTES || 90);
  const sinceStart = (minutes - start + 1440) % 1440, span = (end - start + 1440) % 1440;
  const due = sinceStart <= span && sinceStart % base < 15;
  if (!near && !due) return;
  const r = await github(env, "actions/workflows/collect.yml/dispatches", {
    method: "POST", headers: { Accept: "application/vnd.github+json", "content-type": "application/json" },
    body: JSON.stringify({ ref: "main" }),
  });
  if (!r.ok) console.log("déclenchement refusé", r.status, await r.text());
}

export default {
  fetch: (request, env, ctx) => serve(request, env, ctx),
  scheduled: (event, env, ctx) => ctx.waitUntil(schedule(event, env)),
};

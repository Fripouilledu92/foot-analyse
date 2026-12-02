// Petit serveur Cloudflare (gratuit) qui fait deux choses :
//
// 1. Il sert le site. Les pages et les données sont lues dans le dossier public/
//    du dépôt GitHub privé, donc le site est à jour dès que la collecte a écrit.
// 2. Il déclenche la collecte : toutes les 45 minutes en temps normal, toutes les
//    15 minutes autour d'un match (de 2 h 15 avant à 3 h 15 après le coup d'envoi).
//
// Réglages (wrangler.toml) : GH_REPO = "compte/depot", GATE = "closed" tant que
// l'accès privé Cloudflare Access n'est pas activé. Secret : GH_TOKEN.

const TYPES = { html: "text/html; charset=utf-8", js: "text/javascript; charset=utf-8", css: "text/css; charset=utf-8",
  json: "application/json; charset=utf-8", txt: "text/plain; charset=utf-8", svg: "image/svg+xml" };
const BEFORE = 135 * 60e3, AFTER = 195 * 60e3;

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

  const cache = caches.default, key = new Request(new URL(path, request.url).toString());
  const hit = await cache.match(key);
  if (hit) return hit;

  const r = await github(env, `contents/public${path}?ref=main`);
  if (r.status === 404) return new Response("Introuvable", { status: 404 });
  if (!r.ok) return new Response("Données momentanément indisponibles", { status: 502 });
  const ext = path.split(".").pop();
  const response = new Response(r.body, { headers: {
    "content-type": TYPES[ext] || "application/octet-stream",
    "cache-control": "private, max-age=0, must-revalidate",
    "x-robots-tag": "noindex, nofollow", "x-content-type-options": "nosniff", "referrer-policy": "no-referrer",
  } });
  // Copie gardée une minute côté serveur, pour ne pas interroger GitHub à chaque clic.
  const copy = new Response(response.clone().body, response);
  copy.headers.set("cache-control", "public, max-age=60");
  ctx.waitUntil(cache.put(key, copy));
  return response;
}

async function schedule(event, env) {
  const now = event.scheduledTime, slot = Math.floor(now / (15 * 60e3));
  let near = false;
  try {
    const r = await github(env, "contents/public/data/schedule.json?ref=main");
    if (r.ok) near = ((await r.json()).kickoffs || []).some((k) => { const t = Date.parse(k); return now >= t - BEFORE && now <= t + AFTER; });
  } catch { /* sans calendrier, on garde le rythme normal */ }
  if (!near && slot % 3 !== 0) return; // rythme normal : un passage sur trois, soit toutes les 45 minutes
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

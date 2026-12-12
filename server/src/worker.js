// The Dead Air club: a Cloudflare Worker with a D1 database.
//
// Ladder, ghost decks (your deck fights challengers while you're away, played
// by the same rival AI as on the Pi), live duels (taking turns, polled; a
// player who doesn't move in LIVE_TURN_S forfeits), trades held by the club,
// and an inbox for cards and news. Every duel is decided here, by engine.js,
// the same rules as the Pi's engine.py.
//
// Auth: POST /v1/join gives a secret token; send it as "Authorization: Bearer <token>".

import table from "./cards.json";
import { Illegal, Match, RivalDuel, validateDeck } from "./engine.js";

const LIVE_TURN_S = 180;
const QUEUE_S = 120;
const INVITE_S = 600;
const START_RATING = 1000;
const NAME_RE = /^[A-Za-z0-9][A-Za-z0-9 _.\-]{1,14}[A-Za-z0-9.]$/;
const PRINTS = ["clear", "static", "broadcast", "misprint", "halftone", "negative", "ghost", "night"];
const CARDS = Object.fromEntries(Object.entries(table).map(([k, v]) => [Number(k), v]));
const CARD_IDS = Object.keys(CARDS).map(Number);

// -- little helpers ----------------------------------------------------------------------------------------
const now = () => Math.floor(Date.now() / 1000);
const json = (obj, status = 200) => new Response(JSON.stringify(obj), {
  status, headers: { "content-type": "application/json; charset=utf-8", "cache-control": "no-store" },
});
class HttpError extends Error {
  constructor(status, message) { super(message); this.status = status; }
}
const fail = (status, message) => { throw new HttpError(status, message); };

function hex(bytes) {
  return [...new Uint8Array(bytes)].map((b) => b.toString(16).padStart(2, "0")).join("");
}
function randomId(n = 12) {
  return hex(crypto.getRandomValues(new Uint8Array(n / 2)));
}
async function sha256(text) {
  return hex(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(text)));
}
function randInt(n) {
  return crypto.getRandomValues(new Uint32Array(1))[0] % n;
}

async function body(request) {
  const text = await request.text();
  if (text.length > 4096) fail(413, "Too much.");
  if (!text) return {};
  try {
    const v = JSON.parse(text);
    if (!v || typeof v !== "object" || Array.isArray(v)) fail(400, "Send a JSON object.");
    return v;
  } catch (e) {
    if (e instanceof HttpError) throw e;
    fail(400, "That isn't JSON.");
  }
}

async function limit(env, key, max, windowS) {
  const t = now();
  const row = await env.DB.prepare("SELECT n, until FROM limits WHERE key = ?").bind(key).first();
  if (!row || row.until < t) {
    await env.DB.prepare("INSERT OR REPLACE INTO limits (key, n, until) VALUES (?, 1, ?)").bind(key, t + windowS).run();
    return;
  }
  if (row.n >= max) fail(429, "Slow down a little.");
  await env.DB.prepare("UPDATE limits SET n = n + 1 WHERE key = ?").bind(key).run();
}

async function auth(request, env) {
  const h = request.headers.get("authorization") || "";
  const m = h.match(/^Bearer ([0-9a-f]{64})$/);
  if (!m) fail(401, "Join the club first.");
  const me = await env.DB.prepare("SELECT * FROM players WHERE token_hash = ?").bind(await sha256(m[1])).first();
  if (!me) fail(401, "That club card isn't recognised.");
  const t = now();
  if (t - me.seen > 60) await env.DB.prepare("UPDATE players SET seen = ? WHERE id = ?").bind(t, me.id).run();
  return me;
}

function card(c) {
  if (!Array.isArray(c) || c.length !== 2) fail(400, "A card is [id, print].");
  const cid = Number(c[0]);
  if (!Number.isInteger(cid) || !(cid in CARDS)) fail(400, `Card ${c[0]} isn't on the club's air.`);
  if (!PRINTS.includes(c[1])) fail(400, "No such print.");
  return [cid, c[1]];
}

const cardName = ([cid, pr]) => CARDS[cid].n + (pr === "clear" ? "" : ` (${pr[0].toUpperCase()}${pr.slice(1)})`);

async function inbox(env, player, kind, text, c = null) {
  await env.DB.prepare("INSERT INTO inbox (id, player, kind, card, text, created) VALUES (?, ?, ?, ?, ?, ?)")
    .bind(randomId(), player, kind, c ? JSON.stringify(c) : null, text, now()).run();
}

function publicPlayer(p) {
  return { id: p.id, name: p.name, rating: p.rating, wins: p.wins, losses: p.losses, ghost_wins: p.ghost_wins,
    ghost_losses: p.ghost_losses, has_deck: !!p.deck };
}

// -- weekly ladder prizes: paid lazily, the first time someone looks in a new week ---------------------------------
function weekId(t = Date.now()) {
  const d = new Date(t);
  const day = (d.getUTCDay() + 6) % 7;
  d.setUTCDate(d.getUTCDate() - day + 3);
  const firstThursday = new Date(Date.UTC(d.getUTCFullYear(), 0, 4));
  const week = 1 + Math.round(((d - firstThursday) / 86400000 - 3 + ((firstThursday.getUTCDay() + 6) % 7)) / 7);
  return `${d.getUTCFullYear()}-W${String(week).padStart(2, "0")}`;
}

async function payWeek(env) {
  const wk = weekId();
  await env.DB.prepare("INSERT OR IGNORE INTO meta (key, value) VALUES ('paid_week', ?)").bind(wk).run();
  const upd = await env.DB.prepare("UPDATE meta SET value = ? WHERE key = 'paid_week' AND value != ?").bind(wk, wk).run();
  if (!upd.meta || !upd.meta.changes) return;
  const { results } = await env.DB.prepare(
    "SELECT id FROM players WHERE wins + losses > 0 ORDER BY rating DESC, wins DESC LIMIT 10").all();
  for (let i = 0; i < results.length; i++) {
    const pr = i === 0 ? "night" : i < 3 ? (i === 1 ? "negative" : "ghost") : "halftone";
    const c = [CARD_IDS[randInt(CARD_IDS.length)], pr];
    await inbox(env, results[i].id, "card", `The week's ladder: you finished #${i + 1}. Prize: ${cardName(c)}.`, c);
  }
}

// -- matches ------------------------------------------------------------------------------------------------
function load(row) {
  const state = JSON.parse(row.state);
  return row.kind === "ghost" ? new RivalDuel(null, null, CARDS, { state }) : new Match(null, null, CARDS, { state });
}

function winnerOf(row, game) {
  if (row.kind === "ghost") return game.result === null ? null : (game.result ? 0 : 1);
  return game.result;
}

async function names(env, ids) {
  const out = {};
  for (const id of ids) {
    const p = await env.DB.prepare("SELECT name FROM players WHERE id = ?").bind(id).first();
    out[id] = p ? p.name : "someone";
  }
  return out;
}

async function view(env, row, me, game = null) {
  game = game || load(row);
  const you = row.a === me.id ? 0 : 1;
  const other = you === 0 ? row.b : row.a;
  const nm = (await names(env, [other]))[other];
  const winner = row.status === "done" ? row.winner : winnerOf(row, game);
  const out = { id: row.id, kind: row.kind, you, turn: row.turn, status: row.status, foe_name: nm, last: game.last,
    over: winner !== null && winner !== undefined, won: winner === null || winner === undefined ? null : winner === you,
    change: row.status === "done" ? (you === 0 ? row.change_a : row.change_b) : null };
  if (row.kind === "ghost") {
    out.foe_name = `${nm}'s ghost`;
    out.me = game.player.state();
    out.foe = game.enemy.state();
    out.intent = game.over ? null : game.intent;
    out.intent_text = game.over ? "" : game.intentText();
    out.my_turn = !out.over;
  } else {
    out.me = game.sides[you].state();
    out.foe = game.sides[1 - you].state();
    out.my_turn = !out.over && game.to_move === you;
    out.deadline = row.deadline;
  }
  return out;
}

function elo(ra, rb, k, scoreA) {
  const expected = 1 / (1 + Math.pow(10, (rb - ra) / 400));
  return Math.round(k * (scoreA - expected));
}

async function finish(env, row, game) {
  const winner = winnerOf(row, game);
  if (winner === null) return row;
  const pa = await env.DB.prepare("SELECT * FROM players WHERE id = ?").bind(row.a).first();
  const pb = await env.DB.prepare("SELECT * FROM players WHERE id = ?").bind(row.b).first();
  const kA = row.kind === "ghost" ? 24 : 32;
  const kB = row.kind === "ghost" ? 12 : 32;
  const ca = elo(pa.rating, pb.rating, kA, winner === 0 ? 1 : 0);
  const cb = elo(pb.rating, pa.rating, kB, winner === 1 ? 1 : 0);
  const t = now();
  const done = await env.DB.prepare(
    "UPDATE matches SET status = 'done', winner = ?, change_a = ?, change_b = ?, state = ?, updated = ? WHERE id = ? AND status = 'on'")
    .bind(winner, ca, cb, JSON.stringify(game.state()), t, row.id).run();
  if (!done.meta || !done.meta.changes) return await env.DB.prepare("SELECT * FROM matches WHERE id = ?").bind(row.id).first();
  await env.DB.prepare("UPDATE players SET rating = MAX(100, rating + ?), wins = wins + ?, losses = losses + ? WHERE id = ?")
    .bind(ca, winner === 0 ? 1 : 0, winner === 0 ? 0 : 1, row.a).run();
  if (row.kind === "ghost") {
    await env.DB.prepare("UPDATE players SET rating = MAX(100, rating + ?), ghost_wins = ghost_wins + ?, ghost_losses = ghost_losses + ? WHERE id = ?")
      .bind(cb, winner === 1 ? 1 : 0, winner === 1 ? 0 : 1, row.b).run();
    const sign = cb >= 0 ? `+${cb}` : `${cb}`;
    await inbox(env, row.b, "note", winner === 1
      ? `Your ghost deck beat ${pa.name} (${sign}).` : `${pa.name} beat your ghost deck (${sign}).`);
  } else {
    await env.DB.prepare("UPDATE players SET rating = MAX(100, rating + ?), wins = wins + ?, losses = losses + ? WHERE id = ?")
      .bind(cb, winner === 1 ? 1 : 0, winner === 1 ? 0 : 1, row.b).run();
  }
  return await env.DB.prepare("SELECT * FROM matches WHERE id = ?").bind(row.id).first();
}

async function getMatch(env, id, me) {
  let row = await env.DB.prepare("SELECT * FROM matches WHERE id = ?").bind(id).first();
  if (!row || (row.a !== me.id && !(row.kind === "live" && row.b === me.id))) fail(404, "No such duel.");
  if (row.kind === "live" && row.status === "on" && row.deadline && now() > row.deadline) {
    const game = load(row);
    game.forfeit(game.to_move);
    game.last = "Time ran out.";
    row = await finish(env, row, game);
  }
  return row;
}

async function newMatch(env, kind, a, b, game) {
  const id = randomId(16);
  const t = now();
  await env.DB.prepare(
    "INSERT INTO matches (id, kind, a, b, state, status, turn, deadline, created, updated) VALUES (?, ?, ?, ?, ?, 'on', 0, ?, ?, ?)")
    .bind(id, kind, a, b, JSON.stringify(game.state()), kind === "live" ? t + LIVE_TURN_S : null, t, t).run();
  return await env.DB.prepare("SELECT * FROM matches WHERE id = ?").bind(id).first();
}

function deckOf(p) {
  if (!p.deck) fail(409, "Send your deck to the club first.");
  return JSON.parse(p.deck);
}

async function startLive(env, a, b) {
  const game = new Match(deckOf(a), deckOf(b), CARDS, { first: randInt(2) });
  return await newMatch(env, "live", a.id, b.id, game);
}

// -- routes ----------------------------------------------------------------------------------------------------
async function route(request, env) {
  const url = new URL(request.url);
  const path = url.pathname.replace(/\/+$/, "");
  const method = request.method;
  const ip = request.headers.get("cf-connecting-ip") || "local";

  if (path === "" || path === "/v1") {
    return json({ club: "Dead Air Trading Club", cards: CARD_IDS.length, week: weekId() });
  }

  if (path === "/v1/join" && method === "POST") {
    await limit(env, `join:${ip}`, 5, 86400);
    const b = await body(request);
    const name = String(b.name || "").trim().replace(/\s+/g, " ");
    if (!NAME_RE.test(name)) fail(400, "A name is 3 to 16 letters, digits, spaces, dots, dashes or underscores.");
    const key = name.toLowerCase();
    if (await env.DB.prepare("SELECT 1 FROM players WHERE name_key = ?").bind(key).first()) fail(409, "That name's taken.");
    const id = randomId(12);
    const token = randomId(64);
    const t = now();
    await env.DB.prepare(
      "INSERT INTO players (id, name, name_key, token_hash, rating, created, seen) VALUES (?, ?, ?, ?, ?, ?, ?)")
      .bind(id, name, key, await sha256(token), START_RATING, t, t).run();
    await inbox(env, id, "note", "Welcome to the club. Send a deck to put your ghost on the air.");
    return json({ id, name, token, rating: START_RATING });
  }

  if (path === "/v1/ladder" && method === "GET") {
    await payWeek(env);
    const n = Math.min(100, Math.max(1, Number(url.searchParams.get("n")) || 50));
    const { results } = await env.DB.prepare(
      "SELECT * FROM players WHERE wins + losses + ghost_wins + ghost_losses > 0 OR deck IS NOT NULL ORDER BY rating DESC, wins DESC LIMIT ?").bind(n).all();
    return json({ week: weekId(), ladder: results.map((p, i) => ({ rank: i + 1, ...publicPlayer(p) })) });
  }

  const me = await auth(request, env);

  if (path === "/v1/me" && method === "GET") {
    await payWeek(env);
    const rank = (await env.DB.prepare("SELECT COUNT(*) AS n FROM players WHERE rating > ?").bind(me.rating).first()).n + 1;
    const { results: box } = await env.DB.prepare(
      "SELECT id, kind, card, text, created FROM inbox WHERE player = ? AND claimed IS NULL ORDER BY created LIMIT 20").bind(me.id).all();
    const { results: inv } = await env.DB.prepare(
      "SELECT invites.id, players.name AS from_name, invites.created FROM invites JOIN players ON players.id = invites.from_id WHERE to_id = ? AND match IS NULL AND invites.created > ? ORDER BY invites.created DESC LIMIT 10")
      .bind(me.id, now() - INVITE_S).all();
    const { results: on } = await env.DB.prepare(
      "SELECT id, kind FROM matches WHERE status = 'on' AND (a = ? OR (kind = 'live' AND b = ?)) ORDER BY updated DESC LIMIT 5").bind(me.id, me.id).all();
    return json({ ...publicPlayer(me), rank, deck: me.deck ? JSON.parse(me.deck) : null, week: weekId(),
      inbox: box.map((x) => ({ ...x, card: x.card ? JSON.parse(x.card) : null })), invites: inv, matches: on });
  }

  if (path === "/v1/deck" && method === "PUT") {
    const b = await body(request);
    let deck;
    try {
      deck = validateDeck(b.deck, CARDS);
    } catch (e) {
      if (e instanceof Illegal) fail(400, e.message);
      throw e;
    }
    await env.DB.prepare("UPDATE players SET deck = ? WHERE id = ?").bind(JSON.stringify(deck), me.id).run();
    return json({ ok: true, deck });
  }

  if (path === "/v1/inbox/claim" && method === "POST") {
    const b = await body(request);
    const ids = Array.isArray(b.ids) ? b.ids.slice(0, 20).map(String) : [];
    const out = [];
    for (const id of ids) {
      const row = await env.DB.prepare("SELECT * FROM inbox WHERE id = ? AND player = ? AND claimed IS NULL").bind(id, me.id).first();
      if (!row) continue;
      const upd = await env.DB.prepare("UPDATE inbox SET claimed = ? WHERE id = ? AND claimed IS NULL").bind(now(), id).run();
      if (upd.meta && upd.meta.changes) out.push({ id, kind: row.kind, text: row.text, card: row.card ? JSON.parse(row.card) : null });
    }
    return json({ claimed: out });
  }

  if (path === "/v1/ghost" && method === "POST") {
    await limit(env, `ghost:${me.id}`, 60, 3600);
    const b = await body(request);
    const mine = deckOf(me);
    const open = await env.DB.prepare("SELECT * FROM matches WHERE a = ? AND kind = 'ghost' AND status = 'on' ORDER BY updated DESC LIMIT 1").bind(me.id).first();
    if (open) return json(await view(env, open, me));
    let foe;
    if (b.opponent) {
      foe = await env.DB.prepare("SELECT * FROM players WHERE name_key = ? AND deck IS NOT NULL AND id != ?")
        .bind(String(b.opponent).trim().toLowerCase(), me.id).first();
      if (!foe) fail(404, "No ghost deck by that name.");
    } else {
      const { results } = await env.DB.prepare(
        "SELECT * FROM players WHERE deck IS NOT NULL AND id != ? ORDER BY ABS(rating - ?) LIMIT 8").bind(me.id, me.rating).all();
      if (!results.length) fail(404, "No ghost decks on the air yet.");
      foe = results[randInt(results.length)];
    }
    const game = new RivalDuel(mine, JSON.parse(foe.deck), CARDS, { seed: crypto.getRandomValues(new Uint32Array(1))[0] });
    return json(await view(env, await newMatch(env, "ghost", me.id, foe.id, game), me, game));
  }

  let m = path.match(/^\/v1\/match\/([0-9a-f]{16})(\/act|\/forfeit)?$/);
  if (m) {
    const row = await getMatch(env, m[1], me);
    if (!m[2] && method === "GET") return json(await view(env, row, me));
    if (method !== "POST") fail(405, "Nope.");
    if (row.status !== "on") return json(await view(env, row, me));
    const game = load(row);
    const you = row.a === me.id ? 0 : 1;
    if (m[2] === "/forfeit") {
      if (row.kind === "ghost") game.forfeit();
      else game.forfeit(you);
      return json(await view(env, await finish(env, row, game), me));
    }
    const b = await body(request);
    if (b.turn !== row.turn) return json({ ...(await view(env, row, me, game)), stale: true }, 409);
    const action = b.action;
    if (!action || typeof action !== "object") fail(400, "Send an action.");
    try {
      if (row.kind === "ghost") game.act(action);
      else game.act(you, action);
    } catch (e) {
      if (e instanceof Illegal) fail(400, e.message);
      throw e;
    }
    const t = now();
    const upd = await env.DB.prepare(
      "UPDATE matches SET state = ?, turn = turn + 1, deadline = ?, updated = ? WHERE id = ? AND turn = ? AND status = 'on'")
      .bind(JSON.stringify(game.state()), row.kind === "live" ? t + LIVE_TURN_S : null, t, row.id, row.turn).run();
    if (!upd.meta || !upd.meta.changes) fail(409, "Someone moved first.");
    let fresh = await env.DB.prepare("SELECT * FROM matches WHERE id = ?").bind(row.id).first();
    if (winnerOf(fresh, game) !== null) fresh = await finish(env, fresh, game);
    return json(await view(env, fresh, me, game));
  }

  if (path === "/v1/live/queue") {
    const t = now();
    if (method === "DELETE") {
      await env.DB.prepare("DELETE FROM queue WHERE player = ?").bind(me.id).run();
      return json({ waiting: false });
    }
    const on = await env.DB.prepare("SELECT * FROM matches WHERE kind = 'live' AND status = 'on' AND (a = ? OR b = ?) LIMIT 1").bind(me.id, me.id).first();
    if (on) {
      await env.DB.prepare("DELETE FROM queue WHERE player = ?").bind(me.id).run();
      return json({ match: await view(env, on, me) });
    }
    const mine = await env.DB.prepare("SELECT * FROM queue WHERE player = ?").bind(me.id).first();
    if (method === "GET") {
      if (!mine) return json({ waiting: false });
      await env.DB.prepare("UPDATE queue SET since = ? WHERE player = ?").bind(t, me.id).run();
      return json({ waiting: true });
    }
    if (method !== "POST") fail(405, "Nope.");
    deckOf(me);
    await env.DB.prepare("DELETE FROM queue WHERE since < ? AND match IS NULL").bind(t - QUEUE_S).run();
    const other = await env.DB.prepare("SELECT * FROM queue WHERE player != ? AND match IS NULL ORDER BY since LIMIT 1").bind(me.id).first();
    if (other) {
      const them = await env.DB.prepare("SELECT * FROM players WHERE id = ?").bind(other.player).first();
      if (them && them.deck) {
        const row = await startLive(env, them, me);
        await env.DB.prepare("DELETE FROM queue WHERE player IN (?, ?)").bind(me.id, them.id).run();
        return json({ match: await view(env, row, me) });
      }
    }
    await env.DB.prepare("INSERT OR REPLACE INTO queue (player, since, match) VALUES (?, ?, NULL)").bind(me.id, t).run();
    return json({ waiting: true });
  }

  if (path === "/v1/live/challenge" && method === "POST") {
    await limit(env, `invite:${me.id}`, 30, 3600);
    const b = await body(request);
    deckOf(me);
    const them = await env.DB.prepare("SELECT * FROM players WHERE name_key = ?").bind(String(b.name || "").trim().toLowerCase()).first();
    if (!them || them.id === me.id) fail(404, "No one by that name.");
    const id = randomId(16);
    await env.DB.prepare("INSERT INTO invites (id, from_id, to_id, created) VALUES (?, ?, ?, ?)").bind(id, me.id, them.id, now()).run();
    return json({ ok: true, invite: id, to: them.name });
  }

  if (path === "/v1/live/accept" && method === "POST") {
    const b = await body(request);
    const inv = await env.DB.prepare("SELECT * FROM invites WHERE id = ? AND to_id = ? AND match IS NULL AND created > ?")
      .bind(String(b.id || ""), me.id, now() - INVITE_S).first();
    if (!inv) fail(404, "That invitation has gone cold.");
    const them = await env.DB.prepare("SELECT * FROM players WHERE id = ?").bind(inv.from_id).first();
    const row = await startLive(env, them, me);
    await env.DB.prepare("UPDATE invites SET match = ? WHERE id = ?").bind(row.id, inv.id).run();
    return json({ match: await view(env, row, me) });
  }

  if (path === "/v1/trades" && method === "GET") {
    const { results } = await env.DB.prepare(
      "SELECT trades.*, players.name AS owner_name FROM trades JOIN players ON players.id = trades.owner WHERE status = 'open' ORDER BY created DESC LIMIT 60").all();
    return json({ trades: results.map((x) => ({ id: x.id, owner: x.owner_name, mine: x.owner === me.id,
      give: JSON.parse(x.give), want: x.want ? JSON.parse(x.want) : null, note: x.note || "", created: x.created })) });
  }

  if (path === "/v1/trades" && method === "POST") {
    await limit(env, `trade:${me.id}`, 20, 86400);
    const b = await body(request);
    const give = card(b.give);
    let want = null;
    if (b.want) {
      const cid = Number(b.want.cid);
      if (!Number.isInteger(cid) || !(cid in CARDS)) fail(400, "Want a card that exists.");
      want = { cid };
      if (b.want.print) {
        if (!PRINTS.includes(b.want.print)) fail(400, "No such print.");
        want.print = b.want.print;
      }
    }
    const open = (await env.DB.prepare("SELECT COUNT(*) AS n FROM trades WHERE owner = ? AND status = 'open'").bind(me.id).first()).n;
    if (open >= 10) fail(409, "Ten open trades at a time.");
    const id = randomId(16);
    const t = now();
    await env.DB.prepare("INSERT INTO trades (id, owner, give, want, note, status, created, updated) VALUES (?, ?, ?, ?, ?, 'open', ?, ?)")
      .bind(id, me.id, JSON.stringify(give), want ? JSON.stringify(want) : null, String(b.note || "").slice(0, 60), t, t).run();
    return json({ ok: true, id });
  }

  m = path.match(/^\/v1\/trades\/([0-9a-f]{16})(\/accept)?$/);
  if (m) {
    const tr = await env.DB.prepare("SELECT * FROM trades WHERE id = ?").bind(m[1]).first();
    if (!tr || tr.status !== "open") fail(404, "That trade's gone.");
    const t = now();
    if (!m[2] && method === "DELETE") {
      if (tr.owner !== me.id) fail(403, "Not your trade.");
      const upd = await env.DB.prepare("UPDATE trades SET status = 'cancelled', updated = ? WHERE id = ? AND status = 'open'").bind(t, tr.id).run();
      if (upd.meta && upd.meta.changes) {
        const give = JSON.parse(tr.give);
        await inbox(env, me.id, "card", `Trade withdrawn: ${cardName(give)} comes back.`, give);
      }
      return json({ ok: true });
    }
    if (m[2] && method === "POST") {
      if (tr.owner === me.id) fail(409, "That's your own trade.");
      const b = await body(request);
      const got = card(b.give);
      const want = tr.want ? JSON.parse(tr.want) : null;
      if (want && (got[0] !== want.cid || (want.print && got[1] !== want.print))) fail(409, "That's not what they asked for.");
      const upd = await env.DB.prepare("UPDATE trades SET status = 'done', taker = ?, got = ?, updated = ? WHERE id = ? AND status = 'open'")
        .bind(me.id, JSON.stringify(got), t, tr.id).run();
      if (!upd.meta || !upd.meta.changes) fail(409, "Someone else got there first.");
      const give = JSON.parse(tr.give);
      await inbox(env, tr.owner, "card", `${me.name} took your trade: ${cardName(got)} for your ${cardName(give)}.`, got);
      return json({ ok: true, got: give });
    }
  }

  fail(404, "Nothing on this frequency.");
}

export default {
  async fetch(request, env) {
    try {
      return await route(request, env);
    } catch (e) {
      if (e instanceof HttpError) return json({ error: e.message }, e.status);
      console.error(e && e.stack || e);
      return json({ error: "Static on the line. Try again." }, 500);
    }
  },
};

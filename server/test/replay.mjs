// Replays duels written by tests/test_club_engine.py through engine.js and
// prints what happened at every step, for the Python side to compare.
// node server/test/replay.mjs vectors.json > results.json
import { readFileSync } from "node:fs";
import { Match, RivalDuel, legal } from "../src/engine.js";

const table = JSON.parse(readFileSync(new URL("../src/cards.json", import.meta.url), "utf8"));
const vectors = JSON.parse(readFileSync(process.argv[2], "utf8"));

function canon(v) {
  if (Array.isArray(v)) return v.map(canon);
  if (v && typeof v === "object") {
    const out = {};
    for (const k of Object.keys(v).sort()) out[k] = canon(v[k]);
    return out;
  }
  return v;
}

// Now and then the mover also names who Apogee should bring in.
function withPrefer(action, side, pick) {
  if ((pick >> 8) % 4 === 0 && side.reserve.length) return { ...action, prefer: side.reserve[(pick >> 10) % side.reserve.length] };
  return action;
}

const results = [];
for (const vec of vectors) {
  const steps = [];
  try {
    if (vec.mode === "rival") {
      const d = new RivalDuel(vec.decks[0], vec.decks[1], table, { seed: vec.seed, policy: vec.policy, bonus: vec.bonus });
      steps.push({ text: d.last, state: canon(d.state()), intent: d.intentText() });
      for (const pick of vec.picks) {
        if (d.over) break;
        const options = legal(d.player, d.enemy);
        const text = d.act(withPrefer(options[pick % options.length], d.player, pick));
        steps.push({ text, state: canon(d.state()), intent: d.over ? "" : d.intentText() });
      }
    } else {
      const m = new Match(vec.decks[0], vec.decks[1], table, { first: vec.first });
      steps.push({ text: m.last, state: canon(m.state()) });
      for (const pick of vec.picks) {
        if (m.result !== null) break;
        const side = m.to_move;
        const options = legal(m.sides[side], m.sides[1 - side]);
        const text = m.act(side, withPrefer(options[pick % options.length], m.sides[side], pick));
        steps.push({ text, state: canon(m.state()) });
      }
    }
  } catch (err) {
    steps.push({ error: String(err && err.stack || err) });
  }
  results.push(steps);
}
process.stdout.write(JSON.stringify(results));

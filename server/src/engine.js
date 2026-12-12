// The rules of Dead Air, in JavaScript, for the online club.
//
// A line-for-line port of ghostink/club/engine.py: same state, same words,
// same mulberry32, so a duel played here and one played on a Pi come out
// identical. tests/test_club_engine.py plays thousands of duels through both
// and compares every step. Change one, change the other.

export const ECHOES = ["Spark", "Shield", "Mend", "Recall", "Peek"];
export const PRINT_KEYS = ["clear", "static", "broadcast", "misprint", "halftone", "negative", "ghost", "night"];
export const DECK_MAX = 5;
export const SWAP_ABILITIES = ["checkout", "crosspatch", "claim", "tacet", "callout", "impress"];
export const SUBSTITUTES = ["checkout", "crosspatch", "tacet"];
export const MAX_MOVES = 200;

export class Illegal extends Error {}

export function validateDeck(deck, table) {
  if (!Array.isArray(deck) || deck.length < 1 || deck.length > DECK_MAX) throw new Illegal(`A deck is 1 to ${DECK_MAX} cards.`);
  const seen = new Set();
  const out = [];
  for (const item of deck) {
    if (!Array.isArray(item) || item.length !== 2) throw new Illegal("A deck is a list of [card, print].");
    const cid = Number(item[0]);
    const pr = item[1];
    if (!Number.isInteger(cid) || !(cid in table)) throw new Illegal(`Card ${item[0]} isn't on the club's air.`);
    if (!PRINT_KEYS.includes(pr)) throw new Illegal(`No print ${JSON.stringify(pr)}.`);
    if (seen.has(cid)) throw new Illegal("One copy of each card per deck.");
    seen.add(cid);
    out.push([cid, pr]);
  }
  return out;
}

export class Rng {
  constructor(seed) { this.state = Number(seed) >>> 0; }
  next() {
    const a = (this.state + 0x6D2B79F5) >>> 0;
    this.state = a;
    let t = Math.imul(a ^ (a >>> 15), a | 1) >>> 0;
    t = (((t + (Math.imul(t ^ (t >>> 7), t | 61) >>> 0)) >>> 0) ^ t) >>> 0;
    return (t ^ (t >>> 14)) >>> 0;
  }
  randrange(n) { return this.next() % n; }
}

const FIELDS = ["active", "reserve", "fallen", "hp", "ink", "guard", "appeal", "last_echo", "interfered", "struck",
  "used", "bonus", "risen", "rest", "wanted", "impress", "prefer"];

export class Side {
  constructor(deck, table, state = null, bonus = 0) {
    this.T = table;
    this.deck = deck.map(([c, p]) => [Number(c), p]);
    this.bonus = Number(bonus) | 0;
    const n = this.deck.length;
    this.active = 0;
    this.reserve = [];
    for (let i = 1; i < n; i++) this.reserve.push(i);
    this.fallen = [];
    this.hp = [];
    this.ink = [];
    for (let i = 0; i < n; i++) { this.hp.push(this.maxHp(i)); this.ink.push(this.card(i).s); }
    this.guard = false;
    this.appeal = false;
    this.last_echo = null;
    this.interfered = new Array(n).fill(false);
    this.struck = new Array(n).fill(false);
    this.used = new Array(n).fill(false);
    this.risen = null;
    this.rest = null;
    this.wanted = new Array(n).fill(false);
    this.impress = new Array(n).fill(null);
    this.prefer = null;
    if (state) {
      for (const k of FIELDS) {
        if (k in state) {
          const v = state[k];
          this[k] = Array.isArray(v) ? v.slice() : v;
        }
      }
    }
  }

  state() {
    const out = { deck: this.deck };
    for (const k of FIELDS) out[k] = this[k];
    return out;
  }

  cid(i) { return this.deck[i][0]; }
  pr(i) { return this.deck[i][1]; }
  card(i) { return this.T[this.deck[i][0]]; }
  name(i) { return this.card(i).n; }
  ability(i) { return this.card(i).x || ""; }
  maxHp(i) { return this.card(i).h + (this.pr(i) === "broadcast" ? 1 : 0) + this.bonus; }
  echo(i) {
    let e = this.card(i).e;
    if (this.pr(i) === "misprint") e = ECHOES[(ECHOES.indexOf(e) + 1) % ECHOES.length];
    return e;
  }
  setPrefer(p) {
    if (p !== null && p !== undefined && !this.reserve.includes(p)) throw new Illegal("Apogee can only point at a reserve ally.");
    this.prefer = p === undefined ? null : p;
  }

  _leave(i) {
    if (this.risen === i) this.risen = null;
    if (this.rest === i) this.rest = null;
    this.impress[i] = null;
  }

  law() {
    if (this.active !== null && this.ink[this.active] > 0) return this.card(this.active).o || null;
    return null;
  }

  hit(damage, enemy, ev, source = "strike") {
    if (this.guard) {
      this.guard = false;
      return "Guard absorbed the hit.";
    }
    const i = this.active;
    let dmg = damage;
    if (source === "strike" && this.rest === i) {
      dmg = Math.max(0, dmg - 1);
      this.rest = null;
    }
    dmg = Math.max(0, dmg - (this.cid(i) === 0 ? 1 : 0));
    if (dmg > 0 && this.pr(i) === "static" && !this.interfered[i]) {
      dmg -= 1;
      this.interfered[i] = true;
    }
    this.hp[i] -= dmg;
    if (this.hp[i] > 0) return `${this.name(i)} takes ${dmg}.`;
    this.hp[i] = 0;
    this.fallen.push(i);
    this._leave(i);
    const apogee = (source === "strike" || source === "spark") && this.ability(i) === "apogee" && !this.used[i]
      && this.prefer !== null && this.reserve.includes(this.prefer) && this.reserve[0] !== this.prefer;
    if (apogee) {
      this.reserve.splice(this.reserve.indexOf(this.prefer), 1);
      this.active = this.prefer;
      this.used[i] = true;
    } else {
      this.active = this.reserve.length ? this.reserve.shift() : null;
    }
    if (this.active !== null) this.wanted[this.active] = false;
    ev.push({ k: "ko", cid: this.cid(i), o: this.card(i).o });
    let text = `${this.name(i)} falls.`;
    if (apogee) text += ` Apogee: ${this.name(this.active)} comes in.`;
    if (this.active !== null) {
      if (this.pr(i) === "negative") text += " Afterimage: " + this._afterimage(i, enemy, ev);
      if (this.pr(i) === "ghost" && enemy.active !== null) text += " Haunt! " + enemy.hit(1, this, ev, "haunt");
    }
    return text;
  }

  _afterimage(i, enemy, ev) {
    const e = this.echo(i);
    if (e === "Spark") return enemy.active !== null ? enemy.hit(1, this, ev, "spark") : "Spark.";
    if (e === "Shield") {
      this.guard = true;
      return "Guard up.";
    }
    if (e === "Mend") {
      const a = this.active;
      this.hp[a] = Math.min(this.maxHp(a), this.hp[a] + 2);
      return `${this.name(a)} mended.`;
    }
    if (e === "Recall") {
      const back = this.fallen.filter((f) => f !== i);
      if (!back.length) return "Recall found no one.";
      const j = back[back.length - 1];
      this.fallen.splice(this.fallen.indexOf(j), 1);
      this.reserve.push(j);
      this.hp[j] = this.maxHp(j);
      return `${this.name(j)} returns.`;
    }
    this.appeal = true;
    return "Appeal ready.";
  }
}

const pyMax = (a, b) => (a > b ? a : b);

function stampLaw(foe, ev, law) {
  foe.ink[foe.active] -= 1;
  ev.push({ k: "stamp", law, left: foe.ink[foe.active] });
}

export function declared(me, slot, ability, stamp = false) {
  if (ability === "tacet") return null;
  if (stamp) return me.impress[me.active];
  if (ability === "checkout") return me.T[me.cid(me.fallen[me.fallen.length - 1])].e;
  if (ability === "crosspatch") return me.card(slot).e;
  return me.echo(me.active);
}

function alone(appeal, ability, stamp, what) {
  if (appeal || ability || stamp) throw new Illegal(`${what} stands alone.`);
}

export function act(me, foe, action, ev = []) {
  const kind = action.kind;
  const appeal = !!action.appeal;
  const ability = action.ability || null;
  const stamp = !!action.stamp;
  if (me.active === null || foe.active === null) throw new Illegal("The duel has ended.");
  let law = foe.law();
  const live = law;
  const a = me.active;
  let slot = null;
  if (kind === "contest") {
    alone(appeal, ability, stamp, "Contest");
    if (!law) throw new Illegal("Contest needs a live ordinance.");
    foe.ink[foe.active] -= 1;
    const left = foe.ink[foe.active];
    ev.push({ k: "contest", law, left });
    return `Contest: ${foe.name(foe.active)} loses a seal` + (left === 0 ? `, and its ${law} goes dark.` : ` (${left} left).`);
  }
  if (kind === "surface") {
    alone(appeal, ability, stamp, "Surface");
    if (me.ability(a) !== "surface" || me.used[a] || me.hp[a] >= me.maxHp(a)) {
      throw new Illegal("Surface needs a wounded Dream Aquarium card with its use left.");
    }
    me.used[a] = true;
    me.hp[a] += 1;
    ev.push({ k: "surface", cid: me.cid(a) });
    return `${me.name(a)} surfaces: ${me.hp[a]} HP.`;
  }
  if (kind === "proof") {
    alone(appeal, ability, stamp, "Proof");
    if (me.ability(a) !== "proof" || me.used[a]) throw new Illegal("Proof needs a Phantom Bakery card with its use left.");
    me.used[a] = true;
    me.risen = a;
    ev.push({ k: "proof", cid: me.cid(a) });
    return `${me.name(a)} rises: its next Strike deals 1 more.`;
  }
  if (kind === "wake") {
    alone(appeal, ability, stamp, "Wake-up Call");
    const t = action.target;
    if (me.ability(a) !== "wake" || me.used[a] || me.fallen.length < 2 || !me.fallen.slice(0, -1).includes(t)) {
      throw new Illegal("Wake-up Call needs two fallen allies, and an older one to move up.");
    }
    me.used[a] = true;
    me.fallen.splice(me.fallen.indexOf(t), 1);
    me.fallen.push(t);
    ev.push({ k: "wake", cid: me.cid(t) });
    return `Wake-up Call: ${me.name(t)} is next to come back.`;
  }
  if (kind === "passage") {
    alone(appeal, ability, stamp, "Dawn Passage");
    if (me.ability(a) !== "passage" || me.used[a] || me.hp[a] < 2 || !me.reserve.length) {
      throw new Illegal("Dawn Passage needs a Necropolis card with 2+ HP, its use, and a reserve ally.");
    }
    me.used[a] = true;
    me.hp[a] -= 1;
    const n = me.reserve.shift();
    me.reserve.push(a);
    me.active = n;
    me.guard = false;
    me._leave(a);
    me.wanted[n] = false;
    ev.push({ k: "passage", cid: me.cid(a) });
    return `Dawn Passage: ${me.name(a)} pays 1 HP and trades places with ${me.name(n)}.`;
  }
  if (kind === "swap") {
    slot = action.slot;
    if (!me.reserve.includes(slot)) throw new Illegal("That card isn't in reserve.");
    if (ability) {
      if (!SWAP_ABILITIES.includes(ability) || ability !== me.ability(a) || me.used[a]) {
        throw new Illegal("That ability isn't available.");
      }
      if (ability === "checkout" && !me.fallen.length) throw new Illegal("Check Out needs a fallen ally.");
      if (ability === "claim") {
        const after = me.reserve.filter((r) => r !== slot).concat([a]);
        if (!after.includes(action.claim) || action.claim === a) {
          throw new Illegal("Claim Tag moves a reserve ally, not the card leaving.");
        }
      }
      if (ability === "tacet" && appeal) throw new Illegal("Tacet and an Appeal can't go together.");
      if (ability === "callout") {
        const t = action.target;
        if (!foe.reserve.includes(t) || foe.wanted[t]) {
          throw new Illegal("Callout tags an enemy reserve card that isn't Wanted yet.");
        }
      }
      if (ability === "impress" && me.impress[slot]) throw new Illegal("That ally already carries an impression.");
    }
    if (stamp) {
      if (!me.impress[a]) throw new Illegal("No impression to declare.");
      if (SUBSTITUTES.includes(ability)) throw new Illegal("One Echo substitution at a time.");
    }
  } else if (kind === "strike") {
    if (ability || stamp) throw new Illegal("Strikes don't take an ability.");
  } else {
    throw new Illegal("Strike, swap, contest, or a card's own action.");
  }
  if (appeal) {
    if (!me.appeal || !law) throw new Illegal("Appeal needs a token and a live ordinance.");
    me.appeal = false;
    law = null;
  }
  if (kind === "strike") {
    const card = me.card(a);
    if (me.pr(a) === "night") law = null;
    let dmg = card.a + (me.pr(a) === "halftone" && !me.struck[a] ? 1 : 0);
    if (me.risen === a) {
      dmg += 1;
      me.risen = null;
    }
    me.struck[a] = true;
    const target = foe.active;
    const guarded = foe.guard;
    const capped = law === "Toll" && card.a >= 3 && !foe.guard;
    let text;
    if (capped) {
      stampLaw(foe, ev, law);
      text = "Toll capped the strike. " + foe.hit(1, me, ev, "strike");
    } else {
      text = foe.hit(dmg, me, ev, "strike");
    }
    ev.push({ k: "strike", cid: me.cid(a), attack: card.a, printed_echo: card.e, live, appeal, capped, guarded,
      target: foe.cid(target), target_o: foe.card(target).o, ko: foe.active !== target });
    return text;
  }
  const old = a;
  const e = declared(me, slot, ability, stamp);
  if (["checkout", "crosspatch", "tacet", "callout", "impress"].includes(ability)) me.used[old] = true;
  if (ability === "impress") me.impress[slot] = me.T[me.cid(old)].e;
  if (ability === "callout") foe.wanted[action.target] = true;
  const out = { k: "echo", echo: e, live, appeal, incoming: me.cid(slot), incoming_attack: me.card(slot).a,
    resolved: false, ability };
  ev.push(out);
  const intercepted = e !== null && law === "Precedent" && me.last_echo === e;
  if (e !== null) me.last_echo = e;
  me.reserve.splice(me.reserve.indexOf(slot), 1);
  me.reserve.push(old);
  me.active = slot;
  me.guard = false;
  me._leave(old);
  let lead = `${me.name(old)} out, ${me.name(slot)} in. `;
  if (ability === "checkout") lead += `Check Out: declares ${e}. `;
  else if (ability === "crosspatch") lead += `Crosspatch: declares ${e}. `;
  else if (ability === "claim") {
    const c = action.claim;
    if (me.reserve[0] !== c) {
      me.reserve.splice(me.reserve.indexOf(c), 1);
      me.reserve.unshift(c);
      me.used[old] = true;
      lead += `Claim Tag: ${me.name(c)} is next. `;
    }
  } else if (ability === "callout") lead += `Callout: ${foe.name(action.target)} is Wanted. `;
  else if (ability === "impress") lead += `Impress: ${me.name(slot)} carries ${me.impress[slot]}. `;
  if (stamp) lead += `Impression: declares ${e}. `;
  let text;
  if (ability === "tacet") {
    me.rest = slot;
    text = lead + `Tacet: no Echo, and ${me.name(slot)} rests.`;
  } else {
    text = lead + resolve(me, foe, slot, e, law, intercepted, ev, out);
  }
  return text + wantedEntry(me, foe, slot, ev);
}

function resolve(me, foe, slot, e, law, intercepted, ev, out) {
  if (intercepted) {
    stampLaw(foe, ev, law);
    return `Precedent canceled the repeated ${e}.`;
  }
  if (law === "Embargo" && e === "Mend" && me.hp[slot] < me.maxHp(slot)) {
    stampLaw(foe, ev, law);
    return "Embargo canceled the heal.";
  }
  if (law === "Redact" && e === "Spark" && !foe.guard) {
    stampLaw(foe, ev, law);
    return "Redact erased the Spark.";
  }
  if (law === "Latch" && e === "Shield" && me.card(slot).a >= 2) {
    stampLaw(foe, ev, law);
    return "Latch denied the Guard.";
  }
  out.resolved = true;
  if (e === "Recall") {
    if (!me.fallen.length) return "Recall found no one.";
    const i = me.fallen.pop();
    me.reserve.push(i);
    out.recalled = me.cid(i);
    if (law === "Probate" && me.maxHp(i) > 1) {
      stampLaw(foe, ev, law);
      me.hp[i] = 1;
      out.full = false;
      return `Probate: ${me.name(i)} returns at 1 HP.`;
    }
    me.hp[i] = me.maxHp(i);
    out.full = true;
    out.multi = me.maxHp(i) > 1;
    return `Recall: ${me.name(i)} returns to reserve.`;
  }
  if (e === "Shield") {
    me.guard = true;
    return "Shield: Guard up.";
  }
  if (e === "Spark") return "Spark! " + foe.hit(1, me, ev, "spark");
  if (e === "Mend") {
    me.hp[slot] = Math.min(me.maxHp(slot), me.hp[slot] + 2);
    return `Mend: ${me.name(slot)} at ${me.hp[slot]}.`;
  }
  me.appeal = true;
  const nxt = foe.reserve.length ? foe.name(foe.reserve[0]) : "none";
  return `Peek: Appeal ready. Their next reserve: ${nxt}.`;
}

function wantedEntry(me, foe, slot, ev) {
  if (!me.wanted[slot]) return "";
  me.wanted[slot] = false;
  if (me.active !== slot || foe.active === null) return "";
  return " Wanted! " + me.hit(1, foe, ev, "callout");
}

export function legal(me, foe) {
  if (me.active === null || foe.active === null) return [];
  const law = foe.law();
  const a = me.active;
  const ab = !me.used[a] ? me.ability(a) : "";
  const appeals = law && me.appeal ? [false, true] : [false];
  const out = appeals.map((ap) => ({ kind: "strike", appeal: ap }));
  for (const s of me.reserve) {
    for (const ap of appeals) {
      const variants = [{}];
      if (ab === "checkout" && me.fallen.length) variants.push({ ability: "checkout" });
      else if (ab === "crosspatch") variants.push({ ability: "crosspatch" });
      else if (ab === "claim") {
        const after = me.reserve.filter((r) => r !== s).concat([a]);
        for (const c of after.slice(1)) {
          if (c !== a) variants.push({ ability: "claim", claim: c });
        }
      } else if (ab === "tacet" && !ap) variants.push({ ability: "tacet" });
      else if (ab === "callout") {
        for (const t of foe.reserve) {
          if (!foe.wanted[t]) variants.push({ ability: "callout", target: t });
        }
      } else if (ab === "impress" && !me.impress[s]) variants.push({ ability: "impress" });
      for (const v of variants) {
        const m = { kind: "swap", slot: s, appeal: ap, ...v };
        out.push(m);
        if (me.impress[a] && !SUBSTITUTES.includes(v.ability)) out.push({ ...m, stamp: true });
      }
    }
  }
  if (law) out.push({ kind: "contest" });
  if (ab === "surface" && me.hp[a] < me.maxHp(a)) out.push({ kind: "surface" });
  if (ab === "proof") out.push({ kind: "proof" });
  if (ab === "wake" && me.fallen.length >= 2) {
    for (const t of me.fallen.slice(0, -1)) out.push({ kind: "wake", target: t });
  }
  if (ab === "passage" && me.hp[a] >= 2 && me.reserve.length) out.push({ kind: "passage" });
  return out;
}

const norm = (v) => (v === undefined || v === null || v === false || v === "" ? null : v);
const ACTION_KEYS = ["kind", "slot", "appeal", "ability", "claim", "target", "stamp"];

export function sameAction(x, y) {
  return ACTION_KEYS.every((k) => norm(x[k]) === norm(y[k]));
}

export function autoPrefer(side) {
  const a = side.active;
  if (a === null || side.ability(a) !== "apogee" || side.used[a] || !side.reserve.length) return null;
  let best = side.reserve[0];
  for (const r of side.reserve) {
    if (side.hp[r] > side.hp[best]) best = r;
  }
  return best;
}

function wouldCancel(me, foe, slot, law, e = null) {
  e = e || me.echo(me.active);
  if (law === "Precedent" && me.last_echo === e) return true;
  if (law === "Embargo" && e === "Mend" && me.hp[slot] < me.maxHp(slot)) return true;
  if (law === "Redact" && e === "Spark" && !foe.guard) return true;
  if (law === "Latch" && e === "Shield" && me.card(slot).a >= 2) return true;
  return false;
}

function strikeValue(me, foe, law) {
  const a = me.active;
  if (foe.guard) return 40;
  const atk = me.card(a).a;
  let dmg = atk + (me.pr(a) === "halftone" && !me.struck[a] ? 1 : 0) + (me.risen === a ? 1 : 0);
  if (me.pr(a) === "night") law = null;
  if (law === "Toll" && atk >= 3) dmg = 1;
  const t = foe.active;
  if (foe.rest === t) dmg = pyMax(0, dmg - 1);
  dmg = pyMax(0, dmg - (foe.cid(t) === 0 ? 1 : 0));
  if (dmg > 0 && foe.pr(t) === "static" && !foe.interfered[t]) dmg -= 1;
  if (dmg >= foe.hp[t]) return 320 + (foe.reserve.length ? 0 : 400);
  return 100 * dmg;
}

function rescue(me, foe, slot) {
  const a = me.active;
  const fa = foe.card(foe.active).a;
  return me.hp[a] <= fa && fa < me.hp[slot] ? 120 : 0;
}

function swapValue(me, foe, slot, law, e) {
  if (wouldCancel(me, foe, slot, law, e)) return 0;
  const t = foe.active;
  let v = 0;
  if (e === "Spark") v = foe.hp[t] <= 1 && !foe.guard ? 300 : 110;
  else if (e === "Shield") v = 70 + 25 * foe.card(t).a;
  else if (e === "Mend") v = 70 * Math.min(2, me.maxHp(slot) - me.hp[slot]);
  else if (e === "Recall") v = me.fallen.length ? 170 : 0;
  else if (e === "Peek") v = me.appeal ? 20 : 80;
  return v + rescue(me, foe, slot);
}

export function value(me, foe, action) {
  const law = foe.law();
  const k = action.kind;
  const ap = !!action.appeal;
  if (k === "strike") return strikeValue(me, foe, ap ? null : law) - (ap ? 30 : 0);
  if (k === "swap") {
    const slot = action.slot;
    const ab = action.ability || null;
    let v;
    if (ab === "tacet") v = 40 + rescue(me, foe, slot);
    else {
      const e = declared(me, slot, ab, !!action.stamp);
      v = swapValue(me, foe, slot, ap ? null : law, e) - (ap ? 30 : 0);
    }
    if (ab === "checkout" || ab === "crosspatch") v -= 25;
    else if (ab === "claim") v += me.hp[action.claim] > me.hp[slot] ? 40 : -10;
    else if (ab === "callout") v += 30;
    else if (ab === "impress") v += 20;
    if (me.wanted[slot]) v -= 40;
    return v;
  }
  if (k === "surface") {
    const a = me.active;
    const fa = foe.card(foe.active).a;
    return 45 + (me.hp[a] <= fa && fa < me.hp[a] + 1 ? 100 : 0);
  }
  if (k === "proof") return foe.guard ? 20 : 70;
  if (k === "wake") return me.maxHp(action.target) > me.maxHp(me.fallen[me.fallen.length - 1]) ? 30 : 5;
  if (k === "passage") return 15 + rescue(me, foe, me.reserve[0]);
  let v = foe.ink[foe.active] === 1 ? 170 : 60;
  if (foe.card(foe.active).a >= me.hp[me.active]) v -= 80;
  return v;
}

export function choose(me, foe, rng) {
  let best = -(1 << 30);
  let pick = { kind: "strike", appeal: false };
  for (const action of legal(me, foe)) {
    const v = value(me, foe, action) + rng.randrange(61);
    if (v > best) {
      best = v;
      pick = action;
    }
  }
  return pick;
}

export function chooseClassic(me, foe, rng) {
  if (me.reserve.length && rng.randrange(4) === 0) return { kind: "swap", slot: me.reserve[0], appeal: false };
  return { kind: "strike", appeal: false };
}

const POLICIES = { smart: choose, classic: chooseClassic };

const KIND_NAMES = { swap: "Swap", contest: "Contest", surface: "Surface", proof: "Proof", wake: "Wake-up Call",
  passage: "Dawn Passage" };
const ABILITY_NAMES = { checkout: "Check Out", crosspatch: "Crosspatch", claim: "Claim Tag", tacet: "Tacet",
  callout: "Callout", impress: "Impress" };

export function describe(action) {
  let s = KIND_NAMES[action.kind] || "Strike";
  if (action.ability) s += " + " + ABILITY_NAMES[action.ability];
  if (action.stamp) s += " + Impression";
  return s + (action.appeal ? " on Appeal" : "");
}

export class RivalDuel {
  constructor(playerDeck, rivalDeck, table, { seed = 1, policy = "smart", state = null, bonus = 0 } = {}) {
    this.T = table;
    this.events = [];
    this.mine = [];
    if (state) {
      this.player = new Side(state.player.deck, table, state.player);
      this.enemy = new Side(state.enemy.deck, table, state.enemy);
      this.rng = new Rng(0);
      this.rng.state = state.rng >>> 0;
      for (const k of ["policy", "intent", "acting", "turn", "result", "forfeited", "last", "streak"]) this[k] = state[k];
      return;
    }
    this.player = new Side(playerDeck, table);
    this.enemy = new Side(rivalDeck, table, null, bonus);
    this.rng = new Rng(seed);
    this.policy = policy;
    this.turn = 0;
    this.result = null;
    this.forfeited = false;
    this.last = this.player.cid(0) === 0 ? "Ghostie takes 1 less damage per hit." : "The broadcast begins.";
    this.streak = 0;
    this._telegraph();
  }

  state() {
    return { player: this.player.state(), enemy: this.enemy.state(), rng: this.rng.state, policy: this.policy,
      intent: this.intent, acting: this.acting, turn: this.turn, result: this.result, forfeited: this.forfeited,
      last: this.last, streak: this.streak };
  }

  _telegraph() {
    this.intent = POLICIES[this.policy](this.enemy, this.player, this.rng);
    this.acting = this.enemy.active;
    const p = autoPrefer(this.enemy);
    if (p !== null) this.enemy.prefer = p;
  }

  get over() { return this.result !== null; }

  intentText() {
    return describe(this.intent);
  }

  act(action) {
    if (this.over) throw new Illegal("The duel is over.");
    if ("prefer" in action) this.player.setPrefer(action.prefer);
    const ev = [];
    let text = act(this.player, this.enemy, action, ev);
    this.mine = ev.slice();
    this._countStreak(action, ev);
    this.turn += 1;
    if (this.enemy.active !== null && this.player.active !== null && this.enemy.active === this.acting) {
      let move = this.intent;
      if (!legal(this.enemy, this.player).some((x) => sameAction(move, x))) move = { kind: "strike" };
      text += " Rival: " + act(this.enemy, this.player, move, ev);
    }
    this.events = ev;
    this.last = text;
    this._settle();
    return text;
  }

  _countStreak(action, ev) {
    const echo = ev.filter((e) => e.k === "echo");
    if (action.kind === "swap" && !action.appeal && echo.length && echo[0].resolved && echo[0].live === "Precedent") {
      this.streak += 1;
    } else {
      this.streak = 0;
    }
  }

  _settle() {
    if (this.player.active === null || this.enemy.active === null) this.result = this.enemy.active === null;
    else this._telegraph();
  }

  forfeit() {
    this.forfeited = true;
    this.result = false;
  }
}

export class Match {
  constructor(deckA, deckB, table, { first = 0, state = null } = {}) {
    this.T = table;
    if (state) {
      this.sides = state.sides.map((s) => new Side(s.deck, table, s));
      for (const k of ["turn", "to_move", "result", "last", "moves"]) this[k] = state[k];
      return;
    }
    this.sides = [new Side(deckA, table), new Side(deckB, table)];
    this.turn = 0;
    this.to_move = first;
    this.result = null;
    this.last = "The broadcast begins.";
    this.moves = [];
  }

  state() {
    return { sides: this.sides.map((s) => s.state()), turn: this.turn, to_move: this.to_move, result: this.result,
      last: this.last, moves: this.moves };
  }

  act(side, action) {
    if (this.result !== null) throw new Illegal("The duel is over.");
    if (side !== this.to_move) throw new Illegal("Not your turn.");
    const me = this.sides[side];
    const foe = this.sides[1 - side];
    if ("prefer" in action) me.setPrefer(action.prefer);
    const text = act(me, foe, action, []);
    this.moves.push([side, action]);
    this.turn += 1;
    this.last = text;
    if (foe.active === null) this.result = side;
    else if (me.active === null) this.result = 1 - side;
    else if (this.turn >= MAX_MOVES) {
      const hp = this.sides.map((s) => [s.active].concat(s.reserve).reduce((t, i) => t + s.hp[i], 0));
      this.result = hp[0] > hp[1] ? 0 : hp[1] > hp[0] ? 1 : 1 - this.moves[0][0];
      this.last = text + ` The broadcast runs out after ${MAX_MOVES} moves: more HP standing wins.`;
    } else this.to_move = 1 - side;
    return text;
  }

  forfeit(side) {
    if (this.result === null) {
      this.result = 1 - side;
      this.last = "Forfeit.";
    }
  }
}

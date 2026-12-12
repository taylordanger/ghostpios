-- The Dead Air club's database (Cloudflare D1). Apply with:
--   npx wrangler d1 execute dead-air-club --remote --file=./schema.sql
CREATE TABLE IF NOT EXISTS players (
  id TEXT PRIMARY KEY,                 -- public
  name TEXT NOT NULL,
  name_key TEXT NOT NULL UNIQUE,       -- lower case, for "that name's taken"
  token_hash TEXT NOT NULL UNIQUE,     -- sha256 of the secret the Pi keeps
  rating INTEGER NOT NULL DEFAULT 1000,
  wins INTEGER NOT NULL DEFAULT 0,
  losses INTEGER NOT NULL DEFAULT 0,
  ghost_wins INTEGER NOT NULL DEFAULT 0,
  ghost_losses INTEGER NOT NULL DEFAULT 0,
  deck TEXT,                           -- JSON [[card, print], ...]: the ghost deck
  created INTEGER NOT NULL,
  seen INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS players_rating ON players (rating DESC);

CREATE TABLE IF NOT EXISTS matches (
  id TEXT PRIMARY KEY,
  kind TEXT NOT NULL,                  -- 'ghost' (a vs b's ghost deck) or 'live' (a vs b)
  a TEXT NOT NULL,
  b TEXT NOT NULL,
  state TEXT NOT NULL,                 -- the engine's state, JSON
  status TEXT NOT NULL,                -- 'on' or 'done'
  turn INTEGER NOT NULL DEFAULT 0,
  deadline INTEGER,                    -- live: the player to move forfeits after this
  winner INTEGER,                      -- 0 (a) or 1 (b)
  change_a INTEGER,
  change_b INTEGER,
  created INTEGER NOT NULL,
  updated INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS matches_a ON matches (a, status);
CREATE INDEX IF NOT EXISTS matches_b ON matches (b, status);

CREATE TABLE IF NOT EXISTS queue (player TEXT PRIMARY KEY, since INTEGER NOT NULL, match TEXT);

CREATE TABLE IF NOT EXISTS invites (
  id TEXT PRIMARY KEY, from_id TEXT NOT NULL, to_id TEXT NOT NULL, created INTEGER NOT NULL, match TEXT
);
CREATE INDEX IF NOT EXISTS invites_to ON invites (to_id, created);

CREATE TABLE IF NOT EXISTS trades (
  id TEXT PRIMARY KEY,
  owner TEXT NOT NULL,
  give TEXT NOT NULL,                  -- [card, print] on offer (held by the club)
  want TEXT,                           -- {"cid": n, "print": "..."} or null for anything
  note TEXT,
  status TEXT NOT NULL,                -- 'open', 'done', 'cancelled'
  taker TEXT,
  got TEXT,                            -- [card, print] the taker gave
  created INTEGER NOT NULL,
  updated INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS trades_open ON trades (status, created);

CREATE TABLE IF NOT EXISTS inbox (
  id TEXT PRIMARY KEY, player TEXT NOT NULL, kind TEXT NOT NULL, card TEXT, text TEXT NOT NULL,
  created INTEGER NOT NULL, claimed INTEGER
);
CREATE INDEX IF NOT EXISTS inbox_player ON inbox (player, claimed);

CREATE TABLE IF NOT EXISTS limits (key TEXT PRIMARY KEY, n INTEGER NOT NULL, until INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);

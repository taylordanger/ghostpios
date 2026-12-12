# The Dead Air club

The online side of Dead Air Trading Club: the ladder, ghost decks, live duels
and trades. It's a Cloudflare Worker (`src/worker.js`) with a D1 database
(`schema.sql`), and it decides every online duel with `src/engine.js`, the same
rules as the Pi's `ghostink/club/engine.py`.

It fits in Cloudflare's free plan. That plan allows 100,000 requests a day and
10 ms of CPU per request, so the club does one move per request and a
live duel asks for the other player's move every 5 seconds.

## Put it on the air

You need a free Cloudflare account and Node.js on any computer (your Mac is fine).

```sh
cd server
npm install
npx wrangler login                                   # sign in to Cloudflare in the browser it opens
npx wrangler d1 create dead-air-club                 # prints a database_id
```

Paste that `database_id` into `wrangler.toml` (replace `REPLACE-WITH-THE-ID-...`), then:

```sh
npx wrangler d1 execute dead-air-club --remote --file=./schema.sql
npx wrangler deploy                                  # prints https://dead-air-club.<you>.workers.dev
```

Point GhostPiOS at it by adding this line to `ghostink.txt` on the boot partition:

```ini
dead_air_club = https://dead-air-club.<you>.workers.dev
```

Or make it the default for everyone: put the address in `DEFAULT_URL` in
`ghostink/club/online.py`.

## When you add a card pack

The club only plays cards it knows. After adding a pack to `ghostink/art/dead_air/packs`:

```sh
python3 server/build_cards.py      # rewrites server/src/cards.json
cd server && npx wrangler deploy
```

## Trying it locally

```sh
cd server
npx wrangler d1 execute dead-air-club --local --file=./schema.sql
npx wrangler dev                    # http://127.0.0.1:8787
```

Then set `dead_air_club = http://127.0.0.1:8787` on a machine running ghostink.
`tests/test_club_online.py` does all of this on its own, and plays two players
against each other through the panel's screens.

## What it keeps

A name you choose, a rating, win and loss counts, your ghost deck, duels in
progress, open trades and your club mail. Your secret token is stored only as a
SHA-256 hash. Nothing about the Pi or its owner is sent.

## How it works

| | |
|---|---|
| `POST /v1/join {name}` | a name (3 to 16 characters) and a secret token |
| `GET /v1/me` | rating, rank, ghost record, mail, invitations, duels in progress |
| `GET /v1/ladder` | the top 50; each week the top 10 get a prize card in their mail |
| `PUT /v1/deck {deck}` | your ghost deck: up to 5 `[card, print]`, one copy of each card |
| `POST /v1/ghost {opponent?}` | a duel against a ghost deck near your rating (or a named one) |
| `POST /v1/match/:id/act {turn, action}` | a move; for ghost duels the ghost answers at once |
| `GET /v1/match/:id` | how a duel stands; a live player who doesn't move in 3 minutes forfeits |
| `POST /v1/live/queue` · `GET` · `DELETE` | find someone for a live duel |
| `POST /v1/live/challenge {name}` · `/v1/live/accept {id}` | challenge someone by name |
| `GET /v1/trades` · `POST {give, want?, note?}` | offers; the club holds the card on offer |
| `POST /v1/trades/:id/accept {give}` · `DELETE /v1/trades/:id` | take an offer, or withdraw yours |
| `POST /v1/inbox/claim {ids}` | collect cards and news from your mail |

Ratings are Elo: K=32 for live duels, 24 for the challenger and 12 for the
ghost's owner in ghost duels. A live duel that reaches 200 moves goes to the
side with more HP standing.

Collections live on each Pi, so the club takes a player's word for which cards
they own. It's built for friends, not for prize money.

"""The Dead Air club, end to end: the real Worker (server/) running locally
under wrangler, and two players on simulated 400x300 panels. Joining, the
ladder, ghost decks, a ghost duel and a live duel played through the duel
screens, trades (offer, take, withdraw) and the club's mail.

Needs node and `npm install` in server/. Run: python3 tests/test_club_online.py
"""

import os
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SERVER = os.path.join(ROOT, "server")
sys.path.insert(0, ROOT)

OUT = "/tmp/ghostink-club-online-test"
shutil.rmtree(OUT, ignore_errors=True)
os.makedirs(OUT)
ok = True


def check(label, cond):
    global ok
    print(("ok  " if cond else "FAIL"), label)
    ok = ok and cond


wrangler = os.path.join(SERVER, "node_modules", ".bin", "wrangler")
if not shutil.which("node") or not os.path.exists(wrangler):
    print("skip: needs node and `npm install` in server/")
    sys.exit(0)

subprocess.run([sys.executable, os.path.join(SERVER, "build_cards.py")], check=True, capture_output=True)
persist = tempfile.mkdtemp(prefix="club-d1-")
env = dict(os.environ, WRANGLER_SEND_METRICS="false", CI="1", NO_UPDATE_NOTIFIER="1")
r = subprocess.run([wrangler, "d1", "execute", "dead-air-club", "--local", "--persist-to", persist,
                    "--file=./schema.sql"], cwd=SERVER, env=env, capture_output=True, text=True, timeout=180)
check("the schema applies", r.returncode == 0)
s = socket.socket()
s.bind(("127.0.0.1", 0))
port = s.getsockname()[1]
s.close()
log = open(os.path.join(OUT, "wrangler.log"), "w")
dev = subprocess.Popen([wrangler, "dev", "--local", "--ip", "127.0.0.1", "--port", str(port), "--persist-to", persist],
                       cwd=SERVER, env=env, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
URL = f"http://127.0.0.1:{port}"


def stop():
    try:
        os.killpg(dev.pid, signal.SIGTERM)
        dev.wait(timeout=20)
    except Exception:  # noqa: BLE001
        pass


try:
    from ghostink import config as configmod
    from ghostink.club import engine as E
    from ghostink.club import online
    from ghostink.club.cards import registry
    from ghostink.shell import deadair as D
    from ghostink.shell import deadair_club as DC
    from ghostink.shell.keys import KeyEvent
    from ghostink.shell.ui import Shell

    deadline = time.time() + 90
    up = False
    while time.time() < deadline and not up:
        try:
            up = online.Club(URL).call("GET", "/v1").get("cards") == len(registry())
        except online.ClubError:
            time.sleep(1)
    check(f"the club comes up with all {len(registry())} cards", up)

    def player(name):
        home = tempfile.mkdtemp(prefix=f"club-{name}-")
        os.environ["HOME"] = home
        shell = Shell(configmod.Config(panel="mock", inbox="off", timezone="off", dead_air_club=URL), (400, 300))
        shell.open_app("deadair")
        app = shell.apps[shell.active]
        return shell, app

    def settle(app, shell=None, seconds=20):
        """Let the background calls finish (and the screens react)."""
        end = time.time() + seconds
        while time.time() < end:
            app.tick(time.monotonic())
            if not app.busy and not getattr(getattr(app.top, "session", None), "pending", False):
                app.tick(time.monotonic())
                if not app.busy:
                    break
            time.sleep(0.05)
        if shell is not None:
            shell.render()

    def key(shell, name, char=None):
        shell.handle(KeyEvent(30, name, char))

    def snap(shell, name):
        shell.render()
        shell.img.convert("L").save(f"{OUT}/{name}.png")

    # -- two players join ------------------------------------------------------------------------------------
    sa, a = player("ash")
    a.push(DC.ClubScreen(a))
    check("before joining: Join the club", a.top.options() == ["join", "back"])
    a.top.select("join")
    for ch in "Ash Tray":
        key(sa, ch, ch)
    snap(sa, "01-join")
    key(sa, "enter")
    settle(a, sa)
    card = a.col.data.get("club") or {}
    check("joining keeps a club card (id and token) in the collection", card.get("token") and card.get("name") ==
          "Ash Tray")
    check("...in a file only you can read", oct(os.stat(a.col.path).st_mode & 0o777) == "0o600")
    settle(a, sa)
    check("the club screen shows rating and rank", a.top.info and a.top.info["rating"] == 1000)
    check("...and the welcome mail was claimed", any("Welcome" in n for n in a.top.news))
    snap(sa, "02-club")

    sb, b = player("bee")
    b.push(DC.ClubScreen(b))
    b.top.select("join")
    for ch in "ash tray":
        key(sb, ch, ch)
    key(sb, "enter")
    settle(b, sb)
    check("names are unique, whatever the case", "taken" in b.top.error and not (b.col.data.get("club") or {}))
    b.top.box.text = "Bee Keeper"
    key(sb, "enter")
    settle(b, sb)
    settle(b, sb)
    check("the second player joins", (b.col.data.get("club") or {}).get("name") == "Bee Keeper")

    # -- ghost decks ---------------------------------------------------------------------------------------------
    clubA, clubB = a.club(), b.club()
    try:
        clubA.ghost()
        nodeck = False
    except online.ClubError as exc:
        nodeck = "deck" in str(exc).lower()
    check("no ghost duel before your deck is on the air", nodeck)
    for app, shell in ((a, sa), (b, sb)):
        app.home()
        app.push(DC.ClubScreen(app))
        settle(app, shell)
        app.top.select("deck")
        settle(app, shell)
        settle(app, shell)
    check("both decks are on the air", clubA.me()["deck"] == a.col.deck() and clubB.me()["has_deck"])
    try:
        clubA.send_deck([[0, "clear"], [0, "clear"]])
        dup = False
    except online.ClubError as exc:
        dup = "one copy" in str(exc).lower()
    check("the club checks decks (one copy of each card)", dup)
    try:
        clubA.send_deck([[999, "clear"]])
        unknown = False
    except online.ClubError as exc:
        unknown = "air" in str(exc)
    check("...and refuses cards it doesn't know", unknown)

    # A ghost duel, through the duel screens.
    a.home()
    a.push(DC.ClubScreen(a))
    settle(a, sa)
    a.top.select("ghost")
    settle(a, sa)
    check("Duel a ghost deck opens a duel against Bee's ghost",
          isinstance(a.top, D.DuelScreen) and a.top.session.foe_name() == "Bee Keeper's ghost")
    s = a.top.session
    check("...with the rival's next move shown, as offline", bool(s.intent()))
    snap(sa, "03-ghost-duel")
    turns = 0
    while isinstance(a.top, D.DuelScreen) and turns < 80:
        before = s.v["turn"]
        a.top.sel = 0
        key(sa, "enter")
        if isinstance(a.top, D.ConfirmScreen):
            key(sa, "enter")
        settle(a, sa)
        turns += 1
        if s.v["turn"] == before and not s.over:
            break
        a.tick(time.monotonic())
    snap(sa, "04-ghost-result")
    check(f"...played to the end ({turns} moves)", isinstance(a.top, D.ResultScreen) and s.over)
    meA, meB = clubA.me(), clubB.me()
    check("ratings move: the challenger by more, the ghost's owner by less",
          meA["rating"] != 1000 and meB["rating"] != 1000 and abs(meA["rating"] - 1000) >= abs(meB["rating"] - 1000))
    check("Bee hears how the ghost did", any("ghost" in x["text"] for x in meB["inbox"]))
    won_ghost = s.won
    check("a club win pays Signal" if won_ghost else "a club loss pays nothing",
          (a.col.data["today"].get("club", 0) == DC.CLUB_WIN_SIGNAL) == bool(won_ghost))
    key(sa, "enter")

    # -- a live duel: both queue, take turns ----------------------------------------------------------------------
    a.home()
    a.push(DC.ClubScreen(a))
    settle(a, sa)
    a.top.select("live")
    settle(a, sa)
    check("Ash waits in the live queue", isinstance(a.top, DC.QueueScreen) and "Waiting" in a.top.status)
    snap(sa, "05-queue")
    b.home()
    b.push(DC.ClubScreen(b))
    settle(b, sb)
    b.top.select("live")
    settle(b, sb)
    check("Bee queues and the duel starts", isinstance(b.top, D.DuelScreen))
    a.top.polled = 0
    a.tick(time.monotonic())
    settle(a, sa)
    check("...and Ash's waiting screen finds it", isinstance(a.top, D.DuelScreen))
    sA, sB = a.top.session, b.top.session
    check("exactly one of them has the move", sA.my_turn != sB.my_turn)
    snap(sa, "06-live-a")
    snap(sb, "06-live-b")
    moves = 0
    pick = E.Rng(7)
    while not (sA.over and sB.over) and moves < 240:
        mover, mshell, ms = (a, sa, sA) if sA.my_turn else (b, sb, sB)
        other, oshell, os_ = (b, sb, sB) if mover is a else (a, sa, sA)
        if moves % 2:                                   # every other move by the keys, the rest a sensible choice
            mover.top.sel = 0
            key(mshell, "enter")
            if isinstance(mover.top, D.ConfirmScreen):
                key(mshell, "enter")
        else:
            mover.top.do(E.choose(ms.me, ms.foe, pick))
        settle(mover, mshell)
        os_._polled = 0
        other.tick(time.monotonic())
        settle(other, oshell)
        moves += 1
        if not ms.my_turn and not os_.my_turn and not ms.over:
            os_._polled = 0
            other.tick(time.monotonic())
            settle(other, oshell)
    for app, shell in ((a, sa), (b, sb)):
        app.tick(time.monotonic())
        settle(app, shell)
    check(f"the live duel plays out, turn by turn ({moves} moves)", sA.over and sB.over)
    check("...with one winner", sA.won != sB.won)
    check("...and both see the result screen", isinstance(a.top, D.ResultScreen) and isinstance(b.top, D.ResultScreen))
    snap(sa, "07-live-result-a")
    snap(sb, "07-live-result-b")
    check("the rating change shows", "Rating" in " ".join(a.top.lines()))

    # A slow mover forfeits (the club gives each move 3 minutes): fake the clock by editing the deadline.
    rq = clubA.queue()
    rq = clubB.queue()
    mid = rq["match"]["id"]
    sqlite = shutil.which("sqlite3")
    dbs = [os.path.join(dp, f) for dp, _, fs in os.walk(persist) for f in fs if f.endswith(".sqlite")]
    if sqlite and dbs:
        for db in dbs:
            subprocess.run([sqlite, db, f"UPDATE matches SET deadline = 1 WHERE id = '{mid}'"], capture_output=True)
        v = clubA.match(mid)
        check("a player who lets the clock run out forfeits", v["over"] and "Time ran out" in v["last"])
    else:
        clubA.forfeit(mid)
        check("(no sqlite3 here; forfeit instead)", clubB.match(mid)["over"])

    # Challenge by name.
    inv = clubA.challenge("bee keeper")
    me_b = clubB.me()
    check("a challenge by name reaches Bee", any(i["id"] == inv["invite"] for i in me_b["invites"]))
    acc = clubB.accept(inv["invite"])
    check("...and accepting starts a live duel", acc["match"]["kind"] == "live")
    clubB.forfeit(acc["match"]["id"])

    # -- the ladder -------------------------------------------------------------------------------------------------
    a.home()
    a.push(DC.ClubScreen(a))
    settle(a, sa)
    a.top.select("ladder")
    settle(a, sa)
    rows = a.top.rows or []
    check("the ladder lists both, best first", [r["name"] for r in rows] and sorted(r["rating"] for r in rows)[::-1]
          == [r["rating"] for r in rows] and {"Ash Tray", "Bee Keeper"} <= {r["name"] for r in rows})
    snap(sa, "08-ladder")

    # -- trades ------------------------------------------------------------------------------------------------------
    for app in (a, b):
        app.col.data["signal"] = 500
        app.col.open_pack("Graveyard Shift")
        app.col.open_pack("Brine Banquet")
    spare = next(c for c in a.col.cards if c["uid"] not in a.col.deck_uids())
    give = [spare["cid"], spare["pr"]]
    a.home()
    a.push(D.CardScreen(a, spare["cid"]))
    a.top.view = a.top.copies().index(spare)
    check("a card you own can be offered in trade", "offer" in a.top.options())
    a.top.select("offer")
    check("...which asks what you want for it", isinstance(a.top, DC.OfferScreen))
    a.top.select("post")
    settle(a, sa)
    check("offering takes the card out of your collection", a.col.get(spare["uid"]) is None)
    snap(sa, "09-offered")
    b.home()
    b.push(DC.ClubScreen(b))
    settle(b, sb)
    b.top.select("trades")
    settle(b, sb)
    rows = b.top.rows or []
    i = next((k for k, t in enumerate(rows) if t["give"] == give and t["owner"] == "Ash Tray"), None)
    check("Bee sees Ash's offer", i is not None)
    snap(sb, "10-trades")
    b.top.select(i)
    check("...picks a card to give for it", isinstance(b.top, DC.TradeScreen) and len(b.top.options()) > 1)
    mine = b.top.options()[0]
    gave = b.col.get(mine)
    gave_card = [gave["cid"], gave["pr"]]
    n_before = len(b.col.cards)
    b.top.select(mine)
    settle(b, sb)
    check("...and the cards change hands", b.col.get(mine) is None and len(b.col.cards) == n_before
          and any(c["cid"] == give[0] and c["pr"] == give[1] and "trade" in c["from"] for c in b.col.cards))
    a.home()
    a.push(DC.ClubScreen(a))
    settle(a, sa)
    settle(a, sa)
    check("Ash's side arrives in the club's mail", any(c["cid"] == gave_card[0] and c["pr"] == gave_card[1]
                                                       and c["from"] == "the club" for c in a.col.cards))
    # Offer and withdraw: the card comes back.
    spare2 = next(c for c in a.col.cards if c["uid"] not in a.col.deck_uids() and c["from"] != "the club")
    r = clubA.offer([spare2["cid"], spare2["pr"]], {"cid": 0})
    a.col.remove(spare2["uid"])
    tid = r["id"]
    try:
        clubB.take(tid, [3, "clear"])
        wrong = False
    except online.ClubError as exc:
        wrong = "asked for" in str(exc)
    check("a trade asking for Ghostie won't take a Fog Hound", wrong)
    clubA.withdraw(tid)
    a.home()
    a.push(DC.ClubScreen(a))
    settle(a, sa)
    settle(a, sa)
    check("withdrawing brings the card back by mail", any(c["cid"] == spare2["cid"] and c["from"] == "the club"
                                                          for c in a.col.cards))

    # -- the same screens on a small panel -----------------------------------------------------------------------------
    os.environ["HOME"] = tempfile.mkdtemp()
    small = Shell(configmod.Config(panel="mock", inbox="off", timezone="off", dead_air_club=URL), (296, 128))
    small.open_app("deadair")
    sm = small.apps[small.active]
    sm.col.data["club"] = dict(a.col.data["club"])
    sm.push(DC.ClubScreen(sm))
    settle(sm, small)
    small.render()
    small.img.convert("L").save(f"{OUT}/11-club-296x128.png")
    check("the club works on a 296x128 panel too", sm.top.info is not None and sm.top.info["name"] == "Ash Tray")

    # -- no club set ---------------------------------------------------------------------------------------------------
    os.environ["HOME"] = tempfile.mkdtemp()
    plain = Shell(configmod.Config(panel="mock", inbox="off", timezone="off"), (400, 300))
    plain.open_app("deadair")
    p = plain.apps[plain.active]
    if not online.DEFAULT_URL:
        p.push(DC.ClubScreen(p))
        check("with no club set, the screen says how to set one", "dead_air_club" in " ".join(p.top.lines()))
    check("an http address that isn't this machine is refused (the token would travel in the clear)",
          online.club_url(configmod.Config(dead_air_club="http://example.com")) == "")
finally:
    stop()
    log.close()

print("\nALL PASSED" if ok else "\nFAILURES")
sys.exit(0 if ok else 1)

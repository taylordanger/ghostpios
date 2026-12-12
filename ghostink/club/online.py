"""Talking to the Dead Air club (server/, a Cloudflare Worker).

Plain HTTPS and JSON. Your club card (id and secret token) is kept in your
collection file, which is readable only by you. Every call can raise
ClubError, with a message fit to show on the panel.
"""

import json
import urllib.error
import urllib.request

DEFAULT_URL = ""           # set once the club is deployed; ghostink.txt's dead_air_club overrides it
UA = "ghostpios-dead-air (https://github.com/taylordanger/ghostpios)"


class ClubError(Exception):
    def __init__(self, message, status=0, data=None):
        super().__init__(message)
        self.status = status
        self.data = data or {}


def club_url(cfg=None):
    url = (getattr(cfg, "dead_air_club", "") or DEFAULT_URL or "").strip().rstrip("/")
    if url and not url.startswith(("https://", "http://127.0.0.1", "http://localhost")):
        return ""                              # an address the token mustn't be sent to in the clear
    return url


class Club:
    def __init__(self, url, token=None, timeout=15):
        self.url = url.rstrip("/")
        self.token = token
        self.timeout = timeout

    def call(self, method, path, body=None):
        data = None if body is None else json.dumps(body).encode()
        headers = {"User-Agent": UA, "Accept": "application/json"}
        if data is not None:
            headers["Content-Type"] = "application/json"
        if self.token:
            headers["Authorization"] = "Bearer " + self.token
        req = urllib.request.Request(self.url + path, data=data, method=method, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                return json.loads(r.read(1_000_000) or b"{}")
        except urllib.error.HTTPError as exc:
            try:
                payload = json.loads(exc.read(100_000) or b"{}")
            except ValueError:
                payload = {}
            raise ClubError(payload.get("error") or f"The club said {exc.code}.", exc.code, payload) from None
        except (urllib.error.URLError, OSError, ValueError) as exc:
            raise ClubError("Can't reach the club. Is the Pi online?") from exc

    # the calls
    def join(self, name):
        return self.call("POST", "/v1/join", {"name": name})

    def me(self):
        return self.call("GET", "/v1/me")

    def ladder(self, n=50):
        return self.call("GET", f"/v1/ladder?n={int(n)}")

    def send_deck(self, deck):
        return self.call("PUT", "/v1/deck", {"deck": deck})

    def ghost(self, opponent=None):
        return self.call("POST", "/v1/ghost", {"opponent": opponent} if opponent else {})

    def match(self, mid):
        return self.call("GET", f"/v1/match/{mid}")

    def act(self, mid, turn, action):
        try:
            return self.call("POST", f"/v1/match/{mid}/act", {"turn": turn, "action": action})
        except ClubError as exc:
            if exc.status == 409 and exc.data.get("id"):
                return exc.data                       # someone moved first: here's how things stand
            raise

    def forfeit(self, mid):
        return self.call("POST", f"/v1/match/{mid}/forfeit", {})

    def queue(self):
        return self.call("POST", "/v1/live/queue", {})

    def queue_poll(self):
        return self.call("GET", "/v1/live/queue")

    def queue_leave(self):
        return self.call("DELETE", "/v1/live/queue")

    def challenge(self, name):
        return self.call("POST", "/v1/live/challenge", {"name": name})

    def accept(self, invite):
        return self.call("POST", "/v1/live/accept", {"id": invite})

    def trades(self):
        return self.call("GET", "/v1/trades")

    def offer(self, give, want=None, note=""):
        return self.call("POST", "/v1/trades", {"give": give, "want": want, "note": note})

    def take(self, tid, give):
        return self.call("POST", f"/v1/trades/{tid}/accept", {"give": give})

    def withdraw(self, tid):
        return self.call("DELETE", f"/v1/trades/{tid}")

    def claim(self, ids):
        return self.call("POST", "/v1/inbox/claim", {"ids": list(ids)})

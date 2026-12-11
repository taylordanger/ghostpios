"""The Web app against a little local web server: articles pulled out of busy
pages, numbered links, back, bookmarks, history, search results, pictures and
Ghostie standing in for the ones that won't do, downloads (an EPUB lands in
~/books), and the whole page when the article guess is wrong.

Runs twice when readability-lxml is installed: with it, and with the
built-in guess (WEB_NO_READABILITY=1)."""

import http.server
import io
import os
import sys
import tempfile
import threading
import time
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
home = tempfile.mkdtemp(prefix="webhome-")
os.environ["HOME"] = home

from PIL import Image, ImageDraw  # noqa: E402

from ghostink import config as configmod  # noqa: E402
from ghostink.shell import keys as K  # noqa: E402
from ghostink.shell import web as webmod  # noqa: E402
from ghostink.shell.keys import KeyEvent  # noqa: E402
from ghostink.shell.ui import Shell  # noqa: E402

if os.environ.get("WEB_NO_READABILITY"):
    webmod._Readability = None
OUT = "/tmp/ghostink-web-test"
os.makedirs(OUT, exist_ok=True)
ok = True


def check(label, cond):
    global ok
    print(("ok  " if cond else "FAIL"), label)
    ok = ok and cond


def png(w, h, shade=90):
    im = Image.new("RGB", (w, h), (230, 230, 230))
    d = ImageDraw.Draw(im)
    d.ellipse((w // 6, h // 6, w * 5 // 6, h * 5 // 6), fill=(shade, shade, shade))
    for i in range(0, w, 12):
        d.line((i, 0, i, h), fill=(200, 60, 120))
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue()


SMALL = png(320, 200)
BIG = os.urandom(2_500_000)                   # "a picture" too big to fetch without asking

ARTICLE = """<!doctype html><html><head><title>Haunted Panels | Spooky Hardware Weekly</title>
<style>body{color:red}</style><script>var x = "<p>not text</p>";</script></head>
<body>
<header><a href="/">Spooky Hardware Weekly</a></header>
<nav><a href="/news">News</a> <a href="/reviews">Reviews</a> <a href="/shop">Shop</a></nav>
<main><article>
<h1>Haunted e-paper panels, explained</h1>
<p>E-paper keeps its picture with the power off, which is why a panel left in a drawer can still
show the last thing it saw. Some people call that <a href="/ghosting">ghosting</a>; we call it
<b>memory</b>. The <a href="https://example.org/waveshare">Waveshare driver</a> does the rest.</p>
<p>A full refresh flashes the whole panel black and white, wiping the ghost images away. A partial
refresh only touches the pixels that changed, which is fast but leaves faint shadows behind.</p>
<img src="/pic/small.png" alt="A panel on the bench" width="320" height="200">
<h2>How often to exorcise</h2>
<ul><li>After every ten partial refreshes, or so.</li><li>Whenever the <a href="/ghosting">shadows</a>
start to bother you.</li></ul>
<blockquote>The panel remembers. That's the whole charm and the whole problem.</blockquote>
<pre>full_every = 10
mode = partial</pre>
<img src="/pic/big.jpg" alt="A giant photo" width="4000" height="3000">
<img src="/pic/missing.png" alt="Lost forever" width="300" height="200">
<img src="/pixel.gif?track=1" width="1" height="1">
<img src="/emoji/ghost.png" width="16" height="16">
<p>Further reading: <a href="/book.epub">a short book about ghosts</a> and the
<a href="/manual.pdf">panel manual</a>. More words follow so the article is long enough to count
as one, because the article finder wants a real piece of writing before it trusts itself.</p>
</article></main>
<aside><a href="/related1">Related one</a> <a href="/related2">Related two</a></aside>
<footer><a href="/privacy">Privacy</a> Copyright the ghosts</footer>
</body></html>"""

GHOSTING = """<html><head><title>Ghosting</title></head><body><article><h1>Ghosting</h1>
<p>Ghosting is the faint image left behind by partial refreshes. """ + "It fades with a full refresh. " * 30 + """
</p><p><a href="/article">Back to the article</a></p></article></body></html>"""

RESULTS = """<html><body><div class="results">
<div class="result results_links web-result"><h2 class="result__title">
<a rel="nofollow" class="result__a" href="//duckduckgo.com/l/?uddg=http%3A%2F%2F127.0.0.1%3APORT%2Fghosting&rut=x">
Ghosting on e-paper</a></h2><a class="result__snippet" href="#">What the faint shadows are.</a></div>
<div class="result result--ad"><a class="result__a" href="https://duckduckgo.com/y.js?ad=1">Buy panels</a></div>
<div class="result"><h2><a class="result__a" href="//duckduckgo.com/l/?uddg=http%3A%2F%2F127.0.0.1%3APORT%2Farticle">
Haunted panels</a></h2><a class="result__snippet">The article.</a></div>
</div></body></html>"""


def epub_bytes():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("mimetype", "application/epub+zip")
        z.writestr("META-INF/container.xml", '<?xml version="1.0"?><container version="1.0" '
                   'xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles><rootfile '
                   'full-path="c.opf" media-type="application/oebps-package+xml"/></rootfiles></container>')
        z.writestr("c.opf", '<?xml version="1.0"?><package xmlns="http://www.idpf.org/2007/opf" version="3.0">'
                   '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>Ghost Book</dc:title>'
                   '</metadata><manifest><item id="a" href="a.xhtml" media-type="application/xhtml+xml"/>'
                   '</manifest><spine><itemref idref="a"/></spine></package>')
        z.writestr("a.xhtml", "<html><body><h1>One</h1><p>Boo.</p></body></html>")
    return buf.getvalue()


ROUTES = {"/article": ("text/html; charset=utf-8", ARTICLE.encode()),
          "/ghosting": ("text/html", GHOSTING.encode()),
          "/pic/small.png": ("image/png", SMALL),
          "/pic/big.jpg": ("image/jpeg", BIG),
          "/book.epub": ("application/epub+zip", epub_bytes()),
          "/manual.pdf": ("application/pdf", b"%PDF-1.4 not really"),
          "/notes.txt": ("text/plain", b"Line one of a note.\nStill the first paragraph.\n\nSecond paragraph.")}
hits = []


class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        hits.append(self.path)
        path = self.path.split("?")[0]
        if path.startswith("/html"):
            body = RESULTS.replace("PORT", str(PORT)).encode()
            ctype = "text/html"
        elif path in ROUTES:
            ctype, body = ROUTES[path]
        else:
            self.send_error(404, "Not Found")
            return
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
PORT = srv.server_address[1]
threading.Thread(target=srv.serve_forever, daemon=True).start()
BASE = f"http://127.0.0.1:{PORT}"

# --- the extractor on its own ---------------------------------------------------------------
doc = webmod.extract(ARTICLE, BASE + "/article")
text = " ".join(b[1] for b in doc.blocks if b[0] != "img")
check("the article is found (mode: %s)" % doc.mode, doc.mode == "reader" and "explained" in text)
check("menus, sidebars, footers, scripts and styles are left out",
      "Reviews" not in text and "Related one" not in text and "Privacy" not in text and "not text" not in text)
labels = [ln.text for ln in doc.links]
check("links are numbered in order, one number per address", "ghosting" in labels[0] and
      [ln.url for ln in doc.links].count(BASE + "/ghosting") == 1)
para = next(b for b in doc.blocks if b[0] == "p" and "ghosting" in b[1])
s, e, idx, k = next(sp for sp in para[2] if sp[3] == "a")
check("the link's words and its number sit in the text", para[1][s:e] == "ghosting" and
      para[1][e:e + 3] == "[1]")
pics = [p.url.rsplit("/", 1)[-1] for p in doc.pics]
check("pictures get slots; trackers and icons don't", pics == ["small.png", "big.jpg", "missing.png"])
check("lists and quotes and code survive", any(b[0] == "li" and b[1].startswith("• ") for b in doc.blocks)
      and any(b[0] == "quote" for b in doc.blocks) and any(b[0] == "pre" and "full_every" in b[1] for b in doc.blocks))
full = webmod.extract(ARTICLE, BASE + "/article", want="full")
ftext = " ".join(b[1] for b in full.blocks if b[0] != "img")
check("the whole page keeps the header but not nav or footer", full.mode == "full" and "Spooky Hardware" in ftext
      and "Reviews" not in ftext)
res = webmod.extract(RESULTS.replace("PORT", str(PORT)), BASE + "/html/?q=ghosts")
check("search results: titles, real addresses, no ads", res.mode == "results" and len(res.links) == 2
      and res.links[0].url == BASE + "/ghosting" and "Buy panels" not in str(res.blocks))
check("the address bar: words search, names get https", webmod.address_to_url("haunted panels").startswith(
      "https://html.duckduckgo.com/html/?q=haunted+panels") and webmod.address_to_url("hackaday.com") ==
      "https://hackaday.com")
lay = webmod.WebLayout(doc, 60, 20)
img_rows = [it for p in lay.pages for it in p if it[0] == "img"]
check("pictures take fixed space in the layout", len(img_rows) == 3 and all(3 < it[2] < 20 for it in img_rows))

# --- the app in the shell ------------------------------------------------------------------------
cfg = configmod.Config(panel="mock", web_search=BASE + "/html/?q={}", web_image_kb=1000)
shell = Shell(cfg, (400, 300))


def key(name, ch=None, ctrl=False, shift=False):
    codes = {"enter": K.ENTER, "esc": K.ESC, "tab": K.TAB, "backspace": K.BACKSPACE, "space": K.SPACE,
             "right": K.RIGHT, "left": K.LEFT}
    shell.handle(KeyEvent(codes.get(name, 30), name, ch, ctrl=ctrl, shift=shift))


def typ(text):
    for c in text:
        key(c if c.isalnum() else "x", c)


def settle(cond=None, t=8.0):
    end = time.time() + t
    while time.time() < end:
        shell._tick()
        if cond is not None and cond():
            break
        time.sleep(0.05)
    for _ in range(3):
        shell._tick()
        time.sleep(0.05)
    shell.render()


def snap(name):
    shell.render()
    shell.img.convert("L").save(f"{OUT}/{name}.png")


shell.open_app("web")
app = shell.apps[shell.active]
settle()
snap("01-start")
check("the start page lists bookmarks", app.doc.title == "Ghostie's web" and len(app.doc.links) >= 5)
key("g", "g")
check("g opens the address bar", app.view == "address")
typ(f"{BASE}/article")
snap("02-address")
key("enter")
settle(lambda: app.doc and app.doc.url.endswith("/article"))
settle(lambda: app.pictures.get(BASE + "/pic/small.png") not in (None, "loading"), 6)
settle(None, 1.5)
snap("03-article")
check("the article loads, titled", app.doc.url == BASE + "/article" and "Haunted" in app.name())
st = app.pictures.get(BASE + "/pic/small.png")
check("a small picture loads", isinstance(st, tuple) and st[0] == "ok")
check("the window title is the page's", "haunted" in app.name().lower())
for n in range(4):
    key("space")
    settle(None, 0.3)
    snap(f"03-page{n + 2}")
    if 1 in app._visible_pics:
        break
settle(lambda: app.pictures.get(BASE + "/pic/big.jpg") not in (None, "loading"), 6)
settle(lambda: app.pictures.get(BASE + "/pic/missing.png") not in (None, "loading"), 6)
snap("04-ghosts")
big = app.pictures.get(BASE + "/pic/big.jpg")
miss = app.pictures.get(BASE + "/pic/missing.png")
check("a picture over the limit waits, as Ghostie", isinstance(big, tuple) and big[0] == "big")
check("a broken picture is Ghostie too", isinstance(miss, tuple) and miss[0] == "fail")
check("Ghostie cards can be clicked to load anyway", any(w == "pic" for _, w, _ in app._hits))
key("1", "1")
check("typing a number picks a link", app.num == "1")
key("enter")
settle(lambda: app.doc.url.endswith("/ghosting"))
check("Enter follows it", app.doc.url == BASE + "/ghosting")
key("backspace")
settle()
check("Backspace goes back to where you were", app.doc.url == BASE + "/article" and app.pos != (0, 0))
key("home")
key("tab")
check("Tab picks the first link on the page", app.sel_link == 0)
snap("05-tab")
key("esc")
check("Esc lets go of it", app.sel_link is None and app in shell.apps)
key("b", "b")
check("b bookmarks the page", app.state["bookmarks"][0]["url"] == BASE + "/article")
key("/", "/")
typ("ghosts")
key("enter")
settle(lambda: app.doc.mode == "results")
snap("06-results")
check("/ searches, results come back clean", app.doc.mode == "results" and len(app.doc.links) == 2)
key("f", "f")
settle(lambda: app.doc.mode == "full")
check("f shows the whole page instead", app.doc.mode == "full")
shell.apps[shell.active].go(BASE + "/book.epub")
settle(lambda: "books" in app.doc.title.lower())
check("an EPUB link lands in ~/books", os.path.exists(os.path.join(home, "books", "book.epub")))
app.go(BASE + "/manual.pdf")
settle(lambda: app.doc.title == "Downloaded")
check("other files go to ~/Downloads", os.path.exists(os.path.join(home, "Downloads", "manual.pdf")))
app.go(BASE + "/notes.txt")
settle(lambda: app.doc.url.endswith("notes.txt"))
check("plain text reads as paragraphs", [b[0] for b in app.doc.blocks] == ["p", "p"])
app.go(BASE + "/nowhere")
settle(lambda: app.doc.mode == "note" and "said no" in app.doc.title)
snap("07-404")
check("a missing page says so", "404" in str(app.doc.blocks))
app.go("http://127.0.0.1:1/")
settle(lambda: "Couldn't" in app.doc.title)
check("an unreachable site says so", "Couldn't" in app.doc.title)
key("h", "h")
settle()
check("h shows history, newest first", app.doc.title == "History" and app.doc.links[0].url.endswith("notes.txt"))
app2 = webmod.WebApp(shell)
check("bookmarks and history are kept", app2.state["bookmarks"][0]["url"] == BASE + "/article"
      and len(app2.state["history"]) >= 3)
app2.close()

# Two panels: alt+M opens a long read across both, like a book.
two = Shell(configmod.Config(panel="mock", screen2="monitor"), (400, 300), size2=(400, 300))
two.open_app("web")
w2 = two.apps[two.active]
w2.go(BASE + "/article")
end = time.time() + 8
while time.time() < end and not (w2.doc and w2.doc.url.endswith("/article")):
    two._tick()
    time.sleep(0.05)
two.render()
two.move_to_other()
check("alt+M opens a page across both panels", two.spread_app is w2 and w2.spread)
pages = []
for slot, side in ((0, "left"), (1, "right")):
    im = Image.new("1", (400, 300), 1)
    w2.draw_book_page(im, ImageDraw.Draw(im), (400, 300), slot, side, (400, 300))
    pages.append(im.convert("L"))
both = Image.new("L", (816, 300), 150)
both.paste(pages[0], (0, 0))
both.paste(pages[1], (416, 0))
both.save(f"{OUT}/08-spread.png")
w2._turn(1)
check("...and turns two pages at a time", w2._last_layout.page_for(w2.pos) == 2)
w2.close()

print("\nALL PASSED" if ok else "\nFAILURES")
srv.shutdown()
sys.exit(0 if ok else 1)

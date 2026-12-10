"""The Reader: EPUB 2/3 and text loading, library, pages, contents, bookmarks,
saved places across layouts and restarts, and the two-panel book.

Builds small but real EPUB files on the fly (zip + OPF + XHTML).
"""

import os
import sys
import tempfile
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

home = tempfile.mkdtemp(prefix="ghosthome-")
os.environ["HOME"] = home
BOOKS = os.path.join(home, "books")
os.makedirs(BOOKS)

from PIL import Image, ImageDraw  # noqa: E402

from ghostink.shell import books as bookmod  # noqa: E402
from ghostink.shell import reader as rmod  # noqa: E402
from ghostink.shell.keys import KeyEvent  # noqa: E402

ok = True


def check(label, cond):
    global ok
    print(("ok  " if cond else "FAIL"), label)
    ok = ok and cond


PARA = ("The house had stood on the hill for ninety years, and in all that time nobody had ever "
        "managed to leave a light on in the east wing past midnight &amp; lived to explain it.")


def chapter_xhtml(title, n, extra=""):
    body = "".join(f"<p>{PARA} ({title}, paragraph {i})</p>" for i in range(n))
    return (f'<?xml version="1.0" encoding="utf-8"?><html xmlns="http://www.w3.org/1999/xhtml">'
            f"<head><title>{title}</title><style>p{{margin:0}}</style></head>"
            f"<body><h1>{title}</h1>{extra}{body}</body></html>")


def make_epub(path, version=3):
    with zipfile.ZipFile(path, "w") as z:
        z.writestr(zipfile.ZipInfo("mimetype"), "application/epub+zip")
        z.writestr("META-INF/container.xml",
                   '<?xml version="1.0"?><container version="1.0" '
                   'xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles>'
                   '<rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/>'
                   "</rootfiles></container>")
        items = ['<item id="c0" href="Text/cover.xhtml" media-type="application/xhtml+xml"/>']
        spine = ['<itemref idref="c0"/>']
        for i in (1, 2, 3):
            items.append(f'<item id="c{i}" href="Text/ch{i}.xhtml" media-type="application/xhtml+xml"/>')
            spine.append(f'<itemref idref="c{i}"/>')
        if version == 3:
            items.append('<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>')
            z.writestr("OEBPS/nav.xhtml",
                       '<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops"><body>'
                       '<nav epub:type="landmarks"><ol><li><a href="Text/cover.xhtml">Cover</a></li></ol></nav>'
                       '<nav epub:type="toc"><ol>'
                       '<li><a href="Text/ch1.xhtml">I. The Hill</a></li>'
                       '<li><a href="Text/ch2.xhtml#start">II. The East Wing</a>'
                       '<ol><li><a href="Text/ch2.xhtml#later">A Light</a></li></ol></li>'
                       '<li><a href="Text/ch3.xhtml">III. Midnight</a></li></ol></nav></body></html>')
            spine_attr = ""
        else:
            items.append('<item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>')
            z.writestr("OEBPS/toc.ncx",
                       '<?xml version="1.0"?><ncx xmlns="http://www.daisy.org/z3986/2005/ncx/"><navMap>'
                       '<navPoint id="n1"><navLabel><text>One: The Hill</text></navLabel>'
                       '<content src="Text/ch1.xhtml"/></navPoint>'
                       '<navPoint id="n2"><navLabel><text>Two: The East Wing</text></navLabel>'
                       '<content src="Text/ch2.xhtml"/></navPoint>'
                       '<navPoint id="n3"><navLabel><text>Three: Midnight</text></navLabel>'
                       '<content src="Text/ch3.xhtml"/></navPoint></navMap></ncx>')
            spine_attr = ' toc="ncx"'
        z.writestr("OEBPS/content.opf",
                   '<?xml version="1.0"?><package xmlns="http://www.idpf.org/2007/opf" version="3.0">'
                   '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">'
                   f"<dc:title>The Haunting of Ghost Hill{'' if version == 3 else ' (2)'}</dc:title>"
                   "<dc:creator>R. Catwoman</dc:creator></metadata>"
                   f"<manifest>{''.join(items)}</manifest><spine{spine_attr}>{''.join(spine)}</spine></package>")
        z.writestr("OEBPS/Text/cover.xhtml", '<html><body><img src="cover.jpg" alt="cover"/></body></html>')
        z.writestr("OEBPS/Text/ch1.xhtml", chapter_xhtml("I. The Hill", 30))
        z.writestr("OEBPS/Text/ch2.xhtml", chapter_xhtml("II. The East Wing", 30, "<p>Line one<br/>line two</p><hr/>"))
        z.writestr("OEBPS/Text/ch3.xhtml", chapter_xhtml("III. Midnight", 30))


ep3 = os.path.join(BOOKS, "ghost-hill.epub")
ep2 = os.path.join(BOOKS, "ghost-hill-2.epub")
make_epub(ep3, 3)
make_epub(ep2, 2)
txt = os.path.join(BOOKS, "the_raven_house.txt")
with open(txt, "w") as fh:
    fh.write("THE RAVEN HOUSE\n\nby Nobody\n\n\nCHAPTER I\n\n")
    fh.write("\n\n".join(["It was a dark and stormy night, and the\nrain fell in torrents."] * 20))
    fh.write("\n\n\nCHAPTER II\n\n")
    fh.write("\n\n".join(["Except at occasional intervals, when it\nwas checked by a violent gust."] * 20))

# --- loading ---------------------------------------------------------------------------
b3 = bookmod.load(ep3)
check("EPUB 3: title and author", b3.title == "The Haunting of Ghost Hill" and b3.author == "R. Catwoman")
check("EPUB 3: three chapters, the picture-only cover skipped", len(b3.chapters) == 3)
check("EPUB 3: contents from the toc nav, not landmarks",
      [t for t, _ in b3.toc] == ["I. The Hill", "II. The East Wing", "III. Midnight"])
check("headings, entities and line breaks come through",
      b3.chapters[0].blocks[0] == ("h", "I. The Hill") and "& lived" in b3.chapters[0].blocks[1][1]
      and ("p", "Line one\nline two") in b3.chapters[1].blocks and ("hr", "") in b3.chapters[1].blocks)
b2 = bookmod.load(ep2)
check("EPUB 2: contents from toc.ncx", [t for t, _ in b2.toc][1] == "Two: The East Wing")
bt = bookmod.load(txt)
check("plain text: CHAPTER lines become chapters", [c.title for c in bt.chapters][-2:] == ["CHAPTER I", "CHAPTER II"])
check("plain text: wrapped lines rejoin into paragraphs",
      ("p", "It was a dark and stormy night, and the rain fell in torrents.") in bt.chapters[1].blocks)
bad = os.path.join(BOOKS, "broken.epub")
open(bad, "wb").write(b"not a zip")
check("a broken file says so instead of crashing", "Couldn't open" in bookmod.load(bad).error)
os.remove(bad)


# --- the app ---------------------------------------------------------------------------
class FakeShell:
    def __init__(self):
        self.said = []

    def say(self, lines, seconds=20):
        self.said.append(lines)


def key(app, name):
    return app.key(KeyEvent(0, name, "", False, False, False))


def draw(app, size=(376, 230)):
    img = Image.new("1", (400, 300), 1)
    app.draw(img, ImageDraw.Draw(img), (10, 10, 10 + size[0], 10 + size[1]), True)
    return img


sh = FakeShell()
r = rmod.ReaderApp(sh)
draw(r)
titles = [rmod._info(p)[0] for p in r.entries]
check("library lists the books with their real titles", "The Haunting of Ghost Hill" in titles and len(titles) == 3)
check("Esc in the library closes the app", r.esc_closes)
r.sel = r.entries.index(ep3)
key(r, "enter")
draw(r)
check("Enter opens the book", r.view == "book" and r.book.title == "The Haunting of Ghost Hill")
check("in a book, Esc belongs to the reader", not r.esc_closes)
for _ in range(5):
    key(r, "space")
    draw(r)
check("pages turn", r.page == 5)
pos5 = r.pos
key(r, "b")
check("b marks the page", len(r.marks) == 1)
draw(r)
lay = r._last_layout
check("the marked page gets a dog-ear", r._page_marked(lay, r.page))
key(r, "t")
draw(r)
check("t shows the contents at the current chapter", r.view == "toc")
key(r, "down")
key(r, "down")
key(r, "enter")
draw(r)
check("picking a chapter jumps there", r.view == "book" and r.pos[0] == 2)
p_ch3 = r.progress()
check("progress grows through the book", 0.6 < p_ch3 < 0.7)
key(r, "m")
draw(r)
key(r, "enter")
check("a bookmark takes you back", r.pos == pos5)
key(r, "[")
check("[ goes back a chapter", r.pos[0] == 0)
r.pos = pos5
draw(r)
r.close()

# Restart: the place is remembered.
r2 = rmod.ReaderApp(FakeShell())
check("the library remembers the last book", r2.entries[r2.sel] == ep3)
key(r2, "enter")
check("...and the place in it", r2.pos == pos5)
first_line_pos = r2.layout(376, 216).pages[r2.layout(376, 216).page_for(r2.pos)][0][2]
small = r2.layout(200, 120)
page_small = small.pages[small.page_for(r2.pos)]
check("a different size still opens on the same words",
      page_small[0][2] <= tuple(r2.pos) and tuple(r2.pos) == first_line_pos)
key(r2, "esc")
check("Esc in a book goes back to the library", r2.view == "library")

# The two-panel book, including panels of different sizes.
key(r2, "enter")
r2.spread = True
img = Image.new("1", (400, 300), 1)
d = ImageDraw.Draw(img)
r2.draw_book_page(img, d, (400, 300), 0, "left", (296, 128))
left = r2._last_layout.page_for(r2.pos)
img2 = Image.new("1", (296, 128), 1)
r2.draw_book_page(img2, ImageDraw.Draw(img2), (296, 128), 1, "right", (400, 300))
lay = r2._last_layout
check("open book: left and right pages follow on (different panel sizes)",
      lay.page_for(r2.pos) == left and lay.starts[left + 1] > lay.starts[left])
before = r2.pos
r2._turn(1)
check("a turn moves two pages", lay.page_for(r2.pos) == left + 2 and r2.pos > before)
r2._turn(-1)
check("...and back", lay.page_for(r2.pos) == left)
for _ in range(500):
    r2._turn(1)
last = lay.page_for(r2.pos)
check("the last spread stays put", last >= len(lay.pages) - 2)

print("\nALL PASSED" if ok else "\nFAILURES")
sys.exit(0 if ok else 1)

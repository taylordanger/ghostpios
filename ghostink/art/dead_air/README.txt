DEAD AIR TRADING CLUB / PORT SIGNAL
Extract this folder on the Pi. The PNG sheets are opaque, one-bit grayscale.
Both use four columns, row-major order, no margins or gutters. White is paper.
cards.png contains twelve 96x96 portraits in the playable game's card ID order.
port_signal.png contains sixteen 48x48 map objects and characters.
atlas.json lists the names in order. Crop tile i at x=(i%4)*cell, y=(i//4)*cell.
Draw at native size or scale with nearest-neighbor sampling.

To browse on GhostPiOS, use a graphical session with Python 3 and Tk 8.6+.
Run python3 gallery.py from this folder on the Pi desktop. In shell mode,
register the following menu entry so GhostPiOS can launch its X11 window.
Save as ~/.local/share/applications/dead-air-art.desktop (create the folder
if needed). Replace /absolute/path below with the extracted folder path.
[Desktop Entry]
Type=Application
Name=Dead Air Field Binder
Exec=python3 /absolute/path/gallery.py
Terminal=false
Categories=Game;

Reopen Apps, select Dead Air Field Binder under Programs. Arrow keys browse,
Enter advances, Esc closes. The art pack and gallery are separate from the
text-mode duel engine.

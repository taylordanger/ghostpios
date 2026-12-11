"""Browse the tile pack in an X11 window on GhostPiOS."""
import json
import tkinter as tk
from pathlib import Path

base = Path(__file__).resolve().parent
sheets = json.loads((base / 'atlas.json').read_text())
root = tk.Tk()
root.title('Dead Air field binder')
root.geometry('320x220')
canvas = tk.Canvas(root, bg='white', highlightthickness=0)
canvas.pack(fill='both', expand=True)
images = []
for sheet, info in sheets.items():
    source = tk.PhotoImage(file=str(base / (sheet + '.png')))
    s = info['cell']
    for i, name in enumerate(info['names']):
        y, x = divmod(i, info['columns'])
        tile = tk.PhotoImage(width=s, height=s)
        tile.tk.call(tile, 'copy', source, '-from', x*s, y*s, (x+1)*s, (y+1)*s)
        images.append((name, tile))

index = 0
def draw(event=None):
    w, h = canvas.winfo_width(), canvas.winfo_height()
    canvas.delete('all')
    name, tile = images[index]
    scale = max(1, min(w // tile.width(), (h-48) // tile.height()))
    canvas.rendered = tile.zoom(scale)
    canvas.create_text(w//2, 10, text=name, font=('TkFixedFont', 10, 'bold'))
    canvas.create_image(w//2, h//2, image=canvas.rendered)
    canvas.create_text(w//2, h-10, text=f'<  {index+1} / {len(images)}  >')
def step(delta):
    global index
    index = (index + delta) % len(images)
    draw()
for key in ('Right','Down','Return'):
    root.bind('<'+key+'>', lambda event: step(1))
for key in ('Left','Up'):
    root.bind('<'+key+'>', lambda event: step(-1))
root.bind('<Escape>', lambda event: root.destroy())
canvas.bind('<Button-1>',lambda e: step(1 if e.x >= canvas.winfo_width()/2 else -1))
canvas.bind('<Configure>', draw)
root.mainloop()

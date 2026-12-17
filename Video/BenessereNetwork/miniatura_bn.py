#!/usr/bin/env python3
"""Miniatura nello stile approvato (volto a destra, scritta gigante bianca e gialla, badge verde) da una foto Pexels.
Uso: python miniatura_bn.py PROGETTO ID_FOTO [--zoom 1.0] [--x 0.5] [--y 0.5]   (--x/--y: quale parte della foto tenere)"""
import argparse, json, requests
from io import BytesIO
from pathlib import Path
from dotenv import dotenv_values
from PIL import Image, ImageDraw, ImageFont
B = Path(__file__).resolve().parent
ap = argparse.ArgumentParser()
ap.add_argument("progetto"); ap.add_argument("foto")
ap.add_argument("--zoom", type=float, default=1); ap.add_argument("--x", type=float, default=.5); ap.add_argument("--y", type=float, default=.5)
ap.add_argument("--sposta", type=int, default=0, help="sposta la foto a destra di N pixel")
a = ap.parse_args()
prj = B / "progetti" / a.progetto
p = json.loads((prj / "progetto.json").read_text(encoding="utf-8"))
f = requests.get(f"https://api.pexels.com/v1/photos/{a.foto}", timeout=30,
                 headers={"Authorization": dotenv_values(B / ".secrets" / ".env")["PEXELS_API_KEY"]}).json()
im = Image.open(BytesIO(requests.get(f["src"]["original"] + "?auto=compress&cs=tinysrgb&w=2600", timeout=60).content)).convert("RGB")
W, H = 1280, 720
r = max(W / im.width, H / im.height) * a.zoom
im = im.resize((round(im.width * r), round(im.height * r)), Image.LANCZOS)
ox, oy = int((im.width - W) * a.x), int((im.height - H) * a.y)
im = im.crop((ox, oy, ox + W, oy + H))
if a.sposta:
    base = Image.new("RGB", (W, H), (8, 20, 16)); base.paste(im, (a.sposta, 0)); im = base
vel = Image.new("L", (W, 1))
vel.putdata([int(250 * min(1, max(0, (0.66 - x / W) / 0.24))) for x in range(W)])
im = Image.composite(Image.new("RGB", (W, H), (8, 20, 16)), im, vel.resize((W, H)))
d = ImageDraw.Draw(im)
nero = str(B / "assets/font/Montserrat-Black.ttf")
y = 60
for i, riga in enumerate(p["miniatura_testo"]):
    s = 220
    while d.textlength(riga, font=ImageFont.truetype(nero, s)) > 640:
        s -= 2
    ft = ImageFont.truetype(nero, s)
    # lettere piu' alte che larghe, come il carattere condensato delle copertine precedenti
    x0, y0, x1, y1 = d.textbbox((0, 0), riga, font=ft, stroke_width=8)
    t = Image.new("RGBA", (x1 - x0, y1 - y0))
    ImageDraw.Draw(t).text((-x0, -y0), riga, font=ft, fill="#FFFFFF" if i == 0 else "#FFE600", stroke_width=8, stroke_fill="#000000")
    t = t.resize((t.width, 205), Image.LANCZOS)
    im.paste(t, (44, y), t)
    y += 222
ft = ImageFont.truetype(str(B / "assets/font/Poppins-ExtraBold.ttf"), 84)
bw = d.textlength(p["miniatura_badge"], font=ft) + 90
d.rounded_rectangle([50, y + 16, 50 + bw, y + 150], 22, fill="#34925a", outline="#FFFFFF", width=9)
d.text((50 + bw / 2, y + 85), p["miniatura_badge"], font=ft, fill="#FFFFFF", anchor="mm")
im.save(prj / "miniatura.jpg", quality=92)
print(f"Miniatura pronta. Foto: {f['photographer']} {f['url']}")

#!/usr/bin/env python3
"""Prodotto vero, scontornato, a schermo nei momenti giusti (richiesta di David del 18/12/2026).

progetto.json:
  "prodotto_schermo": {
    "file": "assets/prodotti/caffe-aikido.png",          scontornato (PNG trasparente)
    "nome": "CAFFÈ AIKIDO",                               etichetta verde
    "sfondo": "assets/prodotti/sfondi/tavolo.jpg",       ambiente per la "vetrina"
    "foto": "assets/prodotti/caffe-aikido_foto.jpg",     foto ambientata (facoltativa)
    "scene": [[16, 0, "vetrina"], [16, 1, "foto"], [17, 0, "accanto"]]   frase, inquadratura, modo
  }
Modi:
  vetrina  prodotto appoggiato su un piano vero, con ombra, avvicinamento lento e riflesso di luce
  foto     foto ambientata del prodotto, con movimento di camera
  contesto una persona che usa il prodotto (immagine creata con l'IA, con spazio libero sul tavolo) e la confezione
           vera appoggiata li'. Serve "contesto": {"file": "...", "x": 1400, "base": 900, "alt": 480}
           (centro, piano d'appoggio e altezza del prodotto, in pixel sullo schermo 1920x1080)
  accanto  la clip resta (mani, tazzina, gesto d'uso) e il prodotto entra di lato
Regole: mai nel gancio (il prodotto si svela quando la voce lo nomina); "accanto" solo su clip SENZA volti
riconoscibili (la licenza Pexels vieta di far sembrare che una persona sponsorizzi un prodotto); la confezione
e' sempre la foto vera, mai ridisegnata dall'IA.
"""
import subprocess
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

BASE = Path(__file__).parent
W, H = 1920, 1080
VERDE = (0x34, 0xC7, 0x72)


def applica(prj, p, timeline):
    """Segna nella timeline le inquadrature in cui compare il prodotto."""
    c = p.get("prodotto_schermo")
    for s in timeline:
        s.pop("schermo", None)
    if not c:
        return timeline
    for frase, indice, modo in c["scene"]:
        scene = [s for s in timeline if s["frase"] == frase]
        if not scene or not -len(scene) <= indice < len(scene):
            raise SystemExit(f"prodotto_schermo: la frase {frase} non ha l'inquadratura {indice}.")
        s = scene[indice]
        if s["tipo"] == "cartello":
            raise SystemExit(f"prodotto_schermo: la frase {frase}, inquadratura {indice}, e' un cartello.")
        s["schermo"] = {"modo": modo, "file": c["file"], "nome": c.get("nome", ""),
                        "sfondo": c.get("sfondo"), "foto": c.get("foto"),
                        "contesto": c.get("contesto")}
    return timeline


def _trova(prj, f):
    for q in (Path(prj) / f, BASE / f):
        if q.exists():
            return q
    raise SystemExit(f"Manca il file del prodotto: {f}")


def _ease(t):
    t = min(1.0, max(0.0, t))
    return 1 - (1 - t) ** 3


def _molla(t):   # arriva, supera di poco e torna
    t = min(1.0, max(0.0, t))
    return 1 + 2.2 * (t - 1) ** 3 + 1.2 * (t - 1) ** 2


def _pre(im):
    a = np.asarray(im.convert("RGBA")).astype(np.float32) / 255
    a[..., :3] *= a[..., 3:]
    return a


def _muovi(strato, scala, x, y, ang=0.0):
    """Strato premoltiplicato grande quanto lo schermo: ruota e scala intorno a (cx, cy), poi sposta."""
    m = cv2.getRotationMatrix2D((W / 2, H / 2), ang, scala)
    m[0, 2] += x
    m[1, 2] += y
    return cv2.warpAffine(strato, m, (W, H), flags=cv2.INTER_LINEAR)


def _sopra(sotto, strato, opac=1.0):
    return sotto * (1 - strato[..., 3:] * opac) + strato[..., :3] * opac


def _prodotto(file, alt, larg):
    im = Image.open(file).convert("RGBA")
    r = min(alt / im.height, larg / im.width)
    return im.resize((round(im.width * r), round(im.height * r)), Image.LANCZOS)


def _tela(im, x, y):
    t = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    t.paste(im, (round(x), round(y)))
    return t


def _ombra(alfa, x, y, sfoca, forza):
    t = Image.new("L", (W, H), 0)
    t.paste(alfa, (round(x), round(y)))
    t = t.filter(ImageFilter.GaussianBlur(sfoca)).point(lambda v: int(v * forza))
    o = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    o.putalpha(t)
    return _pre(o)


def _targhetta(testo, cx, cy, corpo=58):
    t = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    if not testo:
        return _pre(t)
    import montaggio as M
    f = ImageFont.truetype(str(M.FONT_MXBOLD), corpo)
    d = ImageDraw.Draw(t)
    w = d.textlength(testo, font=f) + 84
    h = corpo + 44
    d.rounded_rectangle([cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2], h / 2, fill=VERDE + (255,))
    d.text((cx, cy), testo, font=f, fill=(255, 255, 255, 255), anchor="mm")
    return _pre(t)


def _riempi(file, ancora=1.0, margine=1.10):
    """Immagine che copre lo schermo con un po' di margine per il movimento. ancora: 0 alto, 1 basso."""
    im = Image.open(file).convert("RGB")
    w, h = round(W * margine), round(H * margine)
    r = max(w / im.width, h / im.height)
    im = im.resize((round(im.width * r) + 1, round(im.height * r) + 1), Image.LANCZOS)
    x, y = (im.width - w) // 2, round((im.height - h) * ancora)
    return np.asarray(im.crop((x, y, x + w, y + h))).astype(np.float32) / 255


def _vetrina(prj, c, n, fps):
    k = c["contesto"] if c["modo"] == "contesto" else {"file": c["sfondo"], "x": W / 2, "base": 880, "alt": 640}
    fondo = _riempi(_trova(prj, k["file"]), margine=1.0 if c["modo"] == "contesto" else 1.10)
    im = _prodotto(_trova(prj, c["file"]), k["alt"], 1050)
    cx, base = k["x"], k["base"]
    x = cx - im.width / 2
    y = base - im.height
    al = im.getchannel("A")
    piatta = al.resize((round(im.width * 1.06), max(8, round(im.height * 0.13))))
    larga = _ombra(piatta, x - im.width * 0.03, base - piatta.height * 0.62, 26, 0.75)
    stretta = _ombra(al, x, y + 9, 7, 0.55)
    strato = _pre(_tela(im, x, y))
    tag = _targhetta(c["nome"], cx, max(95, y - 85))
    # riflesso di luce: banda diagonale che attraversa il prodotto una volta sola
    xx, yy = np.meshgrid(np.arange(W, dtype=np.float32), np.arange(H, dtype=np.float32))
    diag = xx + 0.45 * yy
    d0, d1 = x - 250, x + im.width + 0.45 * H + 250
    for k in range(n):
        t, e = k / fps, k / max(1, n - 1)
        z = 1.0 + 0.04 * e
        fh, fw = fondo.shape[:2]
        m = np.float32([[z, 0, W / 2 - z * fw / 2], [0, z, H / 2 - z * fh / 2]])
        q = cv2.warpAffine(fondo, m, (W, H), flags=cv2.INTER_LINEAR)
        entra = _molla(t / 0.5)
        s = (0.86 + 0.14 * entra) * (1 + 0.05 * e)
        op = min(1.0, t / 0.18)
        # la base resta ferma sul piano, anche mentre l'ambiente si avvicina
        giu = (z - s) * (base - H / 2)
        lato = (z - s) * (cx - W / 2)
        for o in (larga, stretta):
            q = _sopra(q, _muovi(o, s, lato, giu), op)
        p = _muovi(strato, s, lato, giu)
        luce = np.exp(-((diag - (d0 + (d1 - d0) * (t - 0.7) / 0.9)) / 70) ** 2) if 0.6 < t < 1.7 else None
        if luce is not None:
            p = p.copy()
            p[..., :3] = np.minimum(p[..., 3:], p[..., :3] + 0.33 * luce[..., None] * p[..., 3:])
        q = _sopra(q, p, op)
        yield _sopra(q, _muovi(tag, 1, 0, -26 * (1 - _ease((t - 0.45) / 0.35))), min(1.0, max(0.0, (t - 0.45) / 0.25)))


def _foto(prj, c, n, fps):
    im = Image.open(_trova(prj, c["foto"])).convert("RGB")
    r = W * 1.06 / im.width
    a = np.asarray(im.resize((round(im.width * r), round(im.height * r)), Image.LANCZOS)).astype(np.float32) / 255
    corsa = a.shape[0] - H
    for k in range(n):
        e = 0.5 - 0.5 * np.cos(np.pi * k / max(1, n - 1))
        y = corsa * (0.62 - 0.38 * e)
        z = 1.0 + 0.05 * e
        m = np.float32([[z, 0, W / 2 - z * a.shape[1] / 2], [0, z, H / 2 - z * (y + H / 2)]])
        yield cv2.warpAffine(a, m, (W, H), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)


def _accanto(prj, c, n, fps, clip):
    im = _prodotto(_trova(prj, c["file"]), 520, 720)
    cx, cy = 1440, 480
    x, y = cx - im.width / 2, cy - im.height / 2
    ombra = _ombra(im.getchannel("A"), x + 14, y + 26, 24, 0.6)
    strato = _pre(_tela(im, x, y))
    tag = _targhetta(c["nome"], cx, cy + im.height / 2 + 62, 50)
    # il lato del prodotto si scurisce e dietro si accende un alone: la confezione stacca da qualsiasi clip
    xx, yy = np.meshgrid(np.arange(W, dtype=np.float32), np.arange(H, dtype=np.float32))
    scuro = np.clip((xx - 760) / 620, 0, 1)[..., None] * 0.62
    alone = np.exp(-(((xx - cx) / 430) ** 2 + ((yy - cy) / 330) ** 2))[..., None] * np.float32([0.30, 0.42, 0.33])
    cap, ultimo = cv2.VideoCapture(str(clip)), None
    for k in range(n):
        ok, f = cap.read()
        if ok:
            ultimo = f[..., ::-1].astype(np.float32) / 255
        t = k / fps
        op = _ease(t / 0.35)
        q = _muovi(ultimo, 1.2, -190, 0) * (1 - scuro * op)   # il soggetto della clip lascia spazio a destra
        q = 1 - (1 - q) * (1 - alone * op)
        e = _molla((t - 0.12) / 0.5)
        dx, dy = 820 * (1 - e), 6 * np.sin(2 * np.pi * t / 3.2)
        ang = -5 * (1 - e)
        s = 1 + 0.03 * k / max(1, n - 1)
        q = _sopra(q, _muovi(ombra, s, dx, dy, ang))
        q = _sopra(q, _muovi(strato, s, dx, dy, ang))
        yield _sopra(q, _muovi(tag, 1, 0, 24 * (1 - _ease((t - 0.5) / 0.3))), min(1.0, max(0.0, (t - 0.5) / 0.22)))
    cap.release()


def render(prj, c, n, fps, out, clip=None):
    """Scrive l'inquadratura col prodotto (n fotogrammi)."""
    q = {"vetrina": _vetrina, "contesto": _vetrina, "foto": _foto}.get(c["modo"])
    fot = q(prj, c, n, fps) if q else _accanto(prj, c, n, fps, clip)
    tmp = Path(out).with_suffix(".tmp.mp4")
    ff = subprocess.Popen(["ffmpeg", "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}",
                           "-r", str(fps), "-i", "-", "-vf", "setsar=1", "-c:v", "libx264", "-preset", "veryfast",
                           "-crf", "17", "-pix_fmt", "yuv420p", "-r", str(fps), str(tmp)], stdin=subprocess.PIPE)
    for f in fot:
        ff.stdin.write((np.clip(f, 0, 1) * 255 + 0.5).astype(np.uint8).tobytes())
    ff.stdin.close()
    if ff.wait():
        raise SystemExit("ffmpeg non ha scritto l'inquadratura del prodotto.")
    tmp.replace(out)
    return out

#!/usr/bin/env python3
"""Short verticali (1080x1920) dai video gia' montati: stessa voce, stesse grafiche, nessuna quota TTS in piu'.

Uso:
  python3 short.py PROGETTO            -> rende tutti gli short di PROGETTO/shorts.json
  python3 short.py PROGETTO s1 s3      -> solo quelli indicati

PROGETTO/shorts.json:
  [{"id": "s1",
    "frasi": [1, 4, 6, 7, 8, 9, 10],      frasi del copione nell'ordine (voce gia' registrata); la prima e' il gancio
    "alto": "QUANTE FIBRE|TI SERVONO?",    gancio scritto enorme nei primi 2,6 s (| = a capo)
    "tagli": {"1": {"fino": 2.75, "testo": "Solo la domanda?"}},  facoltativo: della frase 1 solo i primi secondi
    "titolo": "...",                       titolo YouTube (carica_short.py aggiunge #shorts)
    "descrizione": "..."}]                 facoltativa: altrimenti la scrive carica_short.py

Scelte (analisi del canale del 27/12/2026 + richieste di David):
- gli Short sono l'unica fonte di persone nuove; modello dei canali senza volto che funzionano
  (Antichi Saperi, Benessere in Pratica): gancio enorme nel primo secondo su un'immagine viva, sottotitoli
  grandi 2-3 parole alla volta, ritmo veloce (voce x1,07), 35-60 s;
- immagini prese dal montaggio del video lungo con cartelli, scritte, emoji e prodotto ma SENZA sottotitoli
  (lavoro/contenuto_pulito.mp4, rifatto una volta per progetto); frasi con grafiche: immagine intera su
  sfondo sfocato; frasi con sola clip: ritaglio verticale;
- la faccia di David SOLO nel finale (richiesta di David): cartella con foto + voce registrata una volta
  (assets/chiusura_short.wav) "Vuoi informazioni, acquistare i prodotti, o una consulenza? Il mio WhatsApp
  e' in descrizione."; il prodotto non si vende nello short.
"""
import json, re, shutil, subprocess, sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

BASE = Path(__file__).parent
W, H, FPS = 1080, 1920, 30
TEMPO = 1.07
PAUSA = 0.10
FONT_DIR = BASE / "assets" / "font"
CHIUSURA = BASE / "assets" / "chiusura_short.wav"
FINALE = BASE / "assets" / "finale_short.png"


def ff(*a):
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", *[str(x) for x in a]], check=True, capture_output=True)


def durata(f):
    return float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(f)],
                                capture_output=True, text=True, check=True).stdout.strip())


def ass_t(t):
    h, r = divmod(max(0, t), 3600); m, s = divmod(r, 60)
    return f"{int(h)}:{int(m):02d}:{s:05.2f}"


def esc(p):
    return str(p).replace("\\", "/").replace(":", "\\:")


def pezzi(testo, n=3):
    out, cur = [], []
    for p in testo.split():
        cur.append(p)
        if len(cur) >= n or re.search(r"[.,:;?!]$", p):
            out.append(" ".join(cur)); cur = []
    if cur:
        out.append(" ".join(cur))
    return out


def copione(prj):
    frasi = {}
    for line in (prj / "copione.txt").read_text(encoding="utf-8").splitlines():
        m = re.match(r"^(\d+)\.\s+(.*?)\s*\|\|", line)
        if m:
            frasi[int(m.group(1))] = m.group(2).strip()
    return frasi


def cartella_finale():
    """Cartella della chiamata finale con la foto di David (fatta una volta sola)."""
    if FINALE.exists():
        return FINALE
    img = Image.new("RGB", (W, H))
    d = ImageDraw.Draw(img)
    for y in range(H):   # verde scuro BN, piu' chiaro al centro
        k = 1 - abs(y - 820) / 1100
        d.line([(0, y), (W, y)], fill=(int(10 + 20 * k), int(48 + 50 * k), int(40 + 32 * k)))
    foto = Image.open(BASE / "assets" / "david_avatar.png").convert("RGBA").resize((560, 560), Image.LANCZOS)
    d.ellipse((W / 2 - 292, 330 - 12, W / 2 + 292, 330 + 572), fill=(255, 255, 255))
    img.paste(foto, (int(W / 2 - 280), 330), foto)
    nero = ImageFont.truetype(str(FONT_DIR / "Montserrat-Black.ttf"), 64)
    pop = ImageFont.truetype(str(FONT_DIR / "Poppins-Bold.ttf"), 44)
    def centra(testo, f, y, colore, bordo=0):
        w = d.textlength(testo, font=f)
        d.text(((W - w) / 2, y), testo, font=f, fill=colore, stroke_width=bordo, stroke_fill=(0, 0, 0))
    centra("David · Benessere Network", pop, 930, (255, 255, 255))
    centra("Informazioni, prodotti", nero, 1060, (255, 255, 255), 4)
    centra("o una consulenza?", nero, 1140, (255, 255, 255), 4)
    d.rounded_rectangle((90, 1270, W - 90, 1410), radius=70, fill=(0x34, 0x92, 0x5a), outline=(255, 255, 255), width=6)
    centra("SCRIVIMI SU WHATSAPP", ImageFont.truetype(str(FONT_DIR / "Montserrat-Black.ttf"), 62), 1302, (255, 255, 255))
    centra("Il numero è in descrizione", pop, 1460, (0xFF, 0xE6, 0x00))
    img.save(FINALE)
    return FINALE


def contenuto_pulito(prj):
    """Il montaggio del video lungo con grafiche (cartelli, scritte, emoji, prodotto) ma senza sottotitoli."""
    lav = prj / "lavoro"
    out = lav / "contenuto_pulito.mp4"
    if out.exists():
        return out
    ass = (lav / "sottotitoli.ass").read_text(encoding="utf-8").splitlines()
    pulito = [r for r in ass if not re.match(r"Dialogue: [^,]*,[^,]*,[^,]*,(Sub|Sezione),", r)]
    gass = lav / "grafiche.ass"
    gass.write_text("\n".join(pulito) + "\n", encoding="utf-8")
    script = (lav / "xfade.txt").read_text(encoding="utf-8")
    script = script.replace(esc(lav / "sottotitoli.ass"), esc(gass))
    if esc(gass) not in script:
        raise SystemExit("contenuto_pulito: non trovo i sottotitoli nello script del montaggio.")
    s2 = lav / "xfade_pulito.txt"
    s2.write_text(script, encoding="utf-8")
    # i file giusti seguono la timeline (numero + id): dopo un "escludi" restano anche le versioni vecchie
    timeline = json.loads((lav / "timeline.json").read_text())
    files = []
    for i, s in enumerate(timeline + [{"id": "finale"}]):
        c = sorted((lav / "inquadrature").glob(f"{i:03d}_{s['id']}_*.mp4"), key=lambda f: f.stat().st_mtime)
        if not c:
            raise SystemExit(f"contenuto_pulito: manca l'inquadratura {i:03d}_{s['id']}.")
        files.append(c[-1])
    ins = [a for f in files for a in ("-i", f)]
    print("  base pulita (grafiche senza sottotitoli)...")
    ff(*ins, "-filter_complex_script", s2, "-map", "[v]", "-c:v", "libx264", "-preset", "veryfast", "-crf", "18",
       "-r", FPS, out)
    return out


def rendi(prj, cfg, p):
    sid = cfg["id"]
    lav = prj / "lavoro" / "shorts" / sid
    if lav.exists():
        shutil.rmtree(lav)
    lav.mkdir(parents=True)
    testi = copione(prj)
    tagli = {int(k): v for k, v in cfg.get("tagli", {}).items()}
    testi.update({n: v["testo"] for n, v in tagli.items()})
    evid = {int(k): v.lower() for k, v in p.get("parole_evidenziate", {}).items()}
    timeline = json.loads((prj / "lavoro" / "timeline.json").read_text())
    base = contenuto_pulito(prj)

    # 1. voce: frasi scelte un filo piu' veloci, poi la chiusura con David
    pezzi_audio, finestre, t = [], [], 0.0
    for i, n in enumerate(cfg["frasi"]):
        out = lav / f"v{i:02d}.wav"
        fino = ("-t", tagli[n]["fino"]) if n in tagli else ()
        ff(*fino, "-i", prj / "lavoro" / "voce" / f"{n:03d}.wav", "-af", f"atempo={TEMPO},apad=pad_dur={PAUSA}",
           "-ar", "48000", "-ac", "2", out)
        d = durata(out)
        pezzi_audio.append(out); finestre.append((n, t, t + d - PAUSA)); t += d
    corpo = t
    ch = lav / "chiusura.wav"
    ff("-i", CHIUSURA, "-af", f"atempo={TEMPO},adelay=150|150,apad=pad_dur=0.6", "-ar", "48000", "-ac", "2", ch)
    pezzi_audio.append(ch)
    totale = corpo + durata(ch)
    (lav / "voce.txt").write_text("".join(f"file '{x.name}'\n" for x in pezzi_audio))
    ff("-f", "concat", "-safe", "0", "-i", lav / "voce.txt", "-c", "copy", lav / "voce.wav")

    # 2. immagini dalla base pulita, frase per frase, accelerate come la voce
    taglio = f"crop=ih*9/16:ih,scale={W}:{H},setsar=1,fps={FPS},format=yuv420p"
    intero = (f"split[a][b];[a]crop=ih*9/16:ih,scale={W}:{H},boxblur=24:2,eq=brightness=-0.15[bg];"
              f"[b]scale={W}:-2[fg];[bg][fg]overlay=0:540,setsar=1,fps={FPS},format=yuv420p")
    segmenti = []
    for k, (n, a, b) in enumerate(finestre):
        fine = finestre[k + 1][1] if k + 1 < len(finestre) else corpo
        dur = fine - a
        sc = [s for s in timeline if s["frase"] == n
              and not (s["tipo"] == "cartello" and s.get("grafica", {}).get("tipo") == "CAPITOLO")]
        def vive(m):
            return [s for s in timeline if s["frase"] == m and s["tipo"] in ("video", "foto") and not s.get("schermo")
                    and not s.get("parola")]
        if k == 0 or not sc:
            # la testa parte sempre su un'immagine viva a tutto schermo (il gancio scritto lo mettiamo noi);
            # una frase che aveva solo il cartello "PARTE 0x" prende una clip viva vicina
            v = vive(n) or vive(n + 1) or vive(n - 1) or [s for s in timeline if s["tipo"] == "video"]
            sc = [x for x in sc if x["tipo"] != "cartello"] if k == 0 and vive(n) else v[:1]
        t0, t1 = sc[0]["inizio"], sc[-1]["inizio"] + sc[-1]["durata"]
        if n in tagli:
            t1 = min(t1, t0 + tagli[n]["fino"])
        grafica = k > 0 and any(s["tipo"] == "cartello" or s.get("schermo") or s.get("parola") for s in sc)
        vel = (t1 - t0) / dur
        seg = lav / f"seg{len(segmenti):02d}.mp4"
        filtro = (intero if grafica else taglio) + f",setpts=PTS/{vel:.4f}"
        ff("-ss", f"{t0:.3f}", "-t", f"{t1 - t0:.3f}", "-i", base, "-filter_complex", f"[0:v]{filtro}[v]", "-map", "[v]",
           "-t", f"{dur:.3f}", "-c:v", "libx264", "-preset", "veryfast", "-crf", "19", "-an", seg)
        segmenti.append(seg)
    fin = lav / "finale.mp4"
    ff("-loop", "1", "-t", f"{totale - corpo:.3f}", "-i", cartella_finale(), "-vf",
       f"scale={W}:{H},zoompan=z='min(1+0.0008*on,1.04)':d=1:s={W}x{H}:fps={FPS},format=yuv420p",
       "-c:v", "libx264", "-preset", "veryfast", "-crf", "19", fin)
    segmenti.append(fin)
    (lav / "video.txt").write_text("".join(f"file '{x.name}'\n" for x in segmenti))
    ff("-f", "concat", "-safe", "0", "-i", lav / "video.txt", "-c", "copy", lav / "immagini.mp4")

    # 3. testi: gancio enorme che "esplode" all'inizio, sottotitoli 2-3 parole, parola chiave in giallo
    righe = []
    for n, a, b in finestre:
        chs = pezzi(testi[n])
        lun = [max(len(x), 4) for x in chs]
        tot = sum(lun); t0 = a
        for x, l in zip(chs, lun):
            t1 = t0 + (b - a) * l / tot
            parole = []
            for w in x.split():
                pul = re.sub(r"[^\wàèéìòù]", "", w.lower())
                giallo = evid.get(n) and pul == re.sub(r"[^\wàèéìòù]", "", evid[n])
                parole.append(r"{\c&H00E6FF&}" + w.upper() + r"{\c&HFFFFFF&}" if giallo else w.upper())
            righe.append(f"Dialogue: 0,{ass_t(t0)},{ass_t(t1)},Sub,,0,0,0,,{' '.join(parole)}")
            t0 = t1
    alto = cfg.get("alto", "").replace("|", r"\N")
    if alto:
        righe.append(f"Dialogue: 1,{ass_t(0)},{ass_t(2.8)},Gancio,,0,0,0,,"
                     r"{\fscx70\fscy70\t(0,180,\fscx108\fscy108)\t(180,300,\fscx100\fscy100)\fad(0,250)}" + alto)
    ass = lav / "testi.ass"
    ass.write_text(f"""[Script Info]
ScriptType: v4.00+
PlayResX: {W}
PlayResY: {H}
WrapStyle: 0

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Sub,Montserrat Black,88,&H00FFFFFF,&H00FFFFFF,&H00000000,&H64000000,0,0,0,0,100,100,0,0,1,8,3,2,70,70,540,1
Style: Gancio,Montserrat Black,124,&H0000E6FF,&H00FFFFFF,&H00000000,&H96000000,0,0,0,0,100,100,0,0,1,11,6,5,50,50,0,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
""" + "\n".join(righe) + "\n", encoding="utf-8")

    # 4. finale: testi + voce + musica bassa
    out = prj / f"short_{sid}.mp4"
    ff("-i", lav / "immagini.mp4", "-i", lav / "voce.wav", "-stream_loop", "-1", "-i", BASE / "musiche" / "Prime_Ascent.mp3",
       "-filter_complex",
       f"[0:v]ass='{esc(ass)}':fontsdir='{esc(FONT_DIR)}'[vout];"
       "[2:a]volume=0.10[m];[1:a][m]amix=inputs=2:duration=first:dropout_transition=0,loudnorm=I=-14:TP=-1.5:LRA=11[aout]",
       "-map", "[vout]", "-map", "[aout]", "-t", f"{totale:.3f}", "-c:v", "libx264", "-preset", "medium", "-crf", "20",
       "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", out)
    print(f"Short pronto: {out} ({totale:.1f} s)")
    return out


def main():
    prj = Path(sys.argv[1])
    if not prj.is_absolute():
        prj = (BASE / "progetti" / prj) if (BASE / "progetti" / prj).exists() else prj.resolve()
    p = json.loads((prj / "progetto.json").read_text(encoding="utf-8"))
    cfgs = json.loads((prj / "shorts.json").read_text(encoding="utf-8"))
    scelti = set(sys.argv[2:])
    for c in cfgs:
        if not scelti or c["id"] in scelti:
            rendi(prj, c, p)


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""
SRT senza TurboScribe: sottotitoli con le parole ESATTE del copione e i tempi reali della voce.

Uso (dalla cartella Video/BenessereNetwork):
  python srt_da_voce.py voce PROGETTO
      Per i video nuovi. Serve la voce gia' fatta (montaggio.py voce/audio): lavoro/voce/NNN.wav + durate.json.
      Nessuna trascrizione: i tempi vengono dalle durate delle frasi e dalle pause dentro ogni frase.

  python srt_da_voce.py allinea PROGETTO [--parole parole.json] [--modello medium] [--taglia-voce]
      Quando c'e' solo audio_per_srt_*.mp3 (voci singole e durate.json persi): faster-whisper in locale
      (italiano, tempi per parola) allinea il testo del copione all'audio. Scrive anche lavoro/voce/durate.json
      (formato di montaggio.py) ricavando l'inizio di ogni frase dai silenzi dell'audio.
      --taglia-voce: ritaglia anche lavoro/voce/NNN.wav dall'mp3, cosi' montaggio.py non rifa' la voce
      con Gemini (che cambierebbe i tempi e romperebbe l'SRT).

Opzioni comuni: --max-caratteri 42 (per riga)  --righe 1 (righe per sottotitolo, max 2)  --max-secondi 4.0
In uscita: PROGETTO/sottotitoli.srt, sui tempi dell'audio di sola voce ("srt_base": "voce" in progetto.json).
"""
import argparse, difflib, json, re, subprocess, sys, unicodedata
from pathlib import Path

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE))
import montaggio as M   # stesse regole di copione, pause e durate del montaggio

BREVI = {"e", "è", "a", "di", "da", "in", "con", "su", "per", "tra", "fra", "il", "lo", "la", "i", "gli", "le",
         "un", "uno", "una", "che", "non", "ma", "o", "se", "del", "della", "al", "alla", "nel", "nella", "ti", "mi"}


# ---------------------------------------------------------------- utilita'

def ts(t):
    t = max(0.0, t)
    ms = int(round(t * 1000))
    return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"


def norm(w):
    w = unicodedata.normalize("NFD", w.lower())
    w = "".join(ch for ch in w if unicodedata.category(ch) != "Mn")
    return re.sub(r"[^a-z0-9]", "", w)


def silenzi(path, soglia="-45dB", minimo=0.1):
    r = subprocess.run(["ffmpeg", "-hide_banner", "-i", str(path), "-af", f"silencedetect=n={soglia}:d={minimo}",
                        "-f", "null", "-"], capture_output=True, text=True)
    ini = [float(x) for x in re.findall(r"silence_start: (-?[\d.]+)", r.stderr)]
    fin = [float(x) for x in re.findall(r"silence_end: ([\d.]+)", r.stderr)]
    if len(ini) > len(fin):   # silenzio fino alla fine del file
        fin.append(M.durata(path))
    return list(zip(ini, fin))


def pausa(f, c, extra):
    return (c["pausa_fine_sezione"] if f["fine_sezione"] else c["pausa_frase"]) + extra.get(f["n"], 0.0)


# ---------------------------------------------------------------- dai tempi delle parole ai sottotitoli

def a_righe(testo, max_c, righe):
    if righe < 2 or len(testo) <= max_c:
        return testo
    p = testo.split()
    best = min(range(1, len(p)), key=lambda k: abs(len(" ".join(p[:k])) - len(" ".join(p[k:]))))
    return " ".join(p[:best]) + "\n" + " ".join(p[best:])


def entra(parole, max_c, righe):
    testo = " ".join(w for w, _, _ in parole)
    if righe < 2:
        return len(testo) <= max_c
    if len(testo) <= max_c:
        return True
    p = testo.split()
    return any(len(" ".join(p[:k])) <= max_c and len(" ".join(p[k:])) <= max_c for k in range(1, len(p)))


def sottotitoli_frase(parole, fine_scena, max_c, righe, max_s):
    """parole = [(testo, inizio, fine)] di UNA frase -> blocchi [(inizio, fine, testo)] che non escono dalla frase."""
    blocchi, cur = [], []
    for w in parole:
        prova = cur + [w]
        if cur and w[1] - cur[-1][2] >= 0.6:   # pausa lunga della voce: il sottotitolo si chiude li'
            blocchi.append(cur)
            cur = [w]
            continue
        if cur and (not entra(prova, max_c, righe) or w[2] - cur[0][1] > max_s):
            # non chiudere su un articolo/preposizione: passa la parola al blocco dopo
            if len(cur) > 2 and norm(cur[-1][0]) in BREVI and not re.search(r"[,.;:!?]$", cur[-1][0]):
                blocchi.append(cur[:-1])
                cur = [cur[-1], w]
            else:
                blocchi.append(cur)
                cur = [w]
            continue
        cur = prova
        # taglio naturale dopo la punteggiatura, se il blocco e' gia' "pieno" a meta'
        if re.search(r"[,.;:!?]$", w[0]) and len(" ".join(x for x, _, _ in cur)) >= max_c * righe * 0.45:
            blocchi.append(cur)
            cur = []
    if cur:
        blocchi.append(cur)
    # ultimo blocco troppo corto: prende parole dal precedente se ci stanno
    while len(blocchi) > 1 and len(" ".join(x for x, _, _ in blocchi[-1])) < 12 and len(blocchi[-2]) > 1:
        prova = [blocchi[-2][-1]] + blocchi[-1]
        if not entra(prova, max_c, righe) or prova[-1][2] - prova[0][1] > max_s:
            break
        blocchi[-2], blocchi[-1] = blocchi[-2][:-1], prova
    out = []
    for i, b in enumerate(blocchi):
        a = b[0][1]
        prossimo = blocchi[i + 1][0][1] if i + 1 < len(blocchi) else fine_scena
        fine = max(b[-1][2] + 0.25, a + 0.8)   # un attimo in piu' a schermo, almeno ~0,8 s
        fine = min(fine, prossimo - 0.02, a + max_s)
        out.append((a, fine, a_righe(" ".join(x for x, _, _ in b), max_c, righe)))
    return out


def scrivi_srt(path, blocchi):
    righe = [f"{i}\n{ts(a)} --> {ts(b)}\n{t}\n" for i, (a, b, t) in enumerate(blocchi, 1)]
    path.write_text("\n".join(righe), encoding="utf-8")


def controlla(blocchi, max_c, righe, max_s):
    problemi = []
    for i, (a, b, t) in enumerate(blocchi, 1):
        if b - a > max_s + 1e-6:
            problemi.append(f"#{i} dura {b - a:.2f} s")
        rr = t.split("\n")
        if len(rr) > righe or any(len(r) > max_c for r in rr):
            problemi.append(f"#{i} troppo lungo: {t!r}")
        if i > 1 and a < blocchi[i - 2][1] - 1e-6:
            problemi.append(f"#{i} si sovrappone al precedente")
    return problemi


# ---------------------------------------------------------------- modo "voce" (video nuovi, nessuna trascrizione)

def parole_da_voce(f, wav):
    """Tempi delle parole di una frase senza trascrizione: i caratteri si distribuiscono solo sul tempo
    in cui la voce parla (le pause interne della frase, rilevate con ffmpeg, restano vuote).
    La punteggiatura pesa un po' di piu', perche' li' la voce rallenta. Dopo una virgola o un punto, se
    c'e' una pausa vera vicina, la parola successiva parte esattamente alla fine di quella pausa."""
    parole = f["testo"].split()
    dur = f["durata"]
    sil = [(max(0.0, a), min(dur, b)) for a, b in silenzi(wav, "-40dB", 0.12)] if wav.exists() else []
    sil = [(a, b) for a, b in sil if a > 0.15 and b < dur - 0.15]   # solo pause DENTRO la frase
    pesi = [len(w) + 1 + (3 if re.search(r"[,;:]$", w) else 5 if re.search(r"[.!?]$", w) else 0) for w in parole]

    def distribuisci(i, j, t0, t1, pause):
        """parole[i:j] sul tratto t0-t1, saltando le pause (il tempo conta solo quando la voce parla)."""
        parla, t = [], t0
        for a, b in pause:
            parla.append((t, a))
            t = b
        parla.append((t, t1))
        tp = sum(b - a for a, b in parla)

        def reale(x):
            for a, b in parla:
                if x <= b - a + 1e-9:
                    return a + x
                x -= b - a
            return t1
        tot, acc, out = sum(pesi[i:j]), 0.0, []
        for k in range(i, j):
            a = reale(tp * acc / tot)
            acc += pesi[k]
            out.append((a, reale(tp * acc / tot)))
        return out

    stima = distribuisci(0, len(parole), 0.0, dur, sil)
    # ancore: pausa vera dopo la punteggiatura -> confine certo tra due parole
    ancore, usate = [], set()
    for k in range(1, len(parole)):
        if not re.search(r"[,;:.!?]$", parole[k - 1]):
            continue
        cand = [(abs((a + b) / 2 - stima[k][0]), x) for x, (a, b) in enumerate(sil) if x not in usate]
        cand = [c for c in cand if c[0] <= 0.7]
        if cand:
            x = min(cand)[1]
            if not ancore or sil[x][0] > ancore[-1][2]:
                usate.add(x)
                ancore.append((k, sil[x][0], sil[x][1]))
    tempi, i, t0 = [], 0, 0.0
    for k, fine_prima, inizio_dopo in ancore + [(len(parole), dur, None)]:
        dentro = [(a, b) for x, (a, b) in enumerate(sil) if x not in usate and t0 < a and b < fine_prima]
        tempi += distribuisci(i, k, t0, fine_prima, dentro)
        i, t0 = k, inizio_dopo
    return [(w, f["inizio"] + a, f["inizio"] + b) for w, (a, b) in zip(parole, tempi)]


def cmd_voce(prj, a):
    frasi = M.frasi_con_tempi(prj)
    vd = M.lavoro(prj, "voce")
    blocchi = []
    for f in frasi:
        blocchi += sottotitoli_frase(parole_da_voce(f, vd / f"{f['n']:03d}.wav"),
                                     f["inizio"] + f["scena"], a.max_caratteri, a.righe, a.max_secondi)
    return blocchi


# ---------------------------------------------------------------- modo "allinea" (solo mp3, faster-whisper)

def pcm16k(audio):
    """Audio -> array float32 16 kHz mono con ffmpeg (evita PyAV: alcune versioni non vanno con faster-whisper)."""
    import numpy as np
    r = subprocess.run(["ffmpeg", "-v", "error", "-i", str(audio), "-ac", "1", "-ar", "16000", "-f", "f32le", "-"],
                       capture_output=True, check=True)
    return np.frombuffer(r.stdout, dtype=np.float32)


def trascrivi(audio, modello):
    from faster_whisper import WhisperModel
    m = WhisperModel(modello, device="cpu", compute_type="int8")
    segs, _ = m.transcribe(pcm16k(audio), language="it", word_timestamps=True, beam_size=5)
    return [{"w": w.word.strip(), "a": w.start, "b": w.end} for s in segs for w in s.words]


def allinea_parole(copione, whisper):
    """Parole del copione <- tempi di whisper. Le parole non riconosciute (numeri, nomi di prodotto...)
    prendono i tempi per interpolazione tra le vicine, in proporzione ai caratteri."""
    uniti = []   # whisper spezza le elisioni ("L" + "'agenda"): si riattaccano
    for x in whisper:
        if uniti and (x["w"].startswith(("'", "’")) or uniti[-1]["w"].endswith(("'", "’"))):
            uniti[-1] = {"w": uniti[-1]["w"] + x["w"], "a": uniti[-1]["a"], "b": x["b"]}
        else:
            uniti.append(dict(x))
    whisper = uniti
    cn = [norm(w) for w in copione]
    wn = [norm(x["w"]) for x in whisper]
    tempi = [None] * len(copione)
    sm = difflib.SequenceMatcher(None, cn, wn, autojunk=False)
    for blk in sm.get_matching_blocks():
        for k in range(blk.size):
            x = whisper[blk.b + k]
            tempi[blk.a + k] = (x["a"], x["b"])
    trovate = sum(t is not None for t in tempi)
    i = 0
    while i < len(copione):
        if tempi[i] is not None:
            i += 1
            continue
        j = i
        while j < len(copione) and tempi[j] is None:
            j += 1
        t0 = tempi[i - 1][1] if i > 0 else 0.0
        t1 = tempi[j][0] if j < len(copione) else t0 + 0.4 * (j - i)
        pesi = [len(copione[k]) + 1 for k in range(i, j)]
        acc = 0
        for k in range(i, j):
            a = t0 + (t1 - t0) * acc / sum(pesi)
            acc += pesi[k - i]
            tempi[k] = (a, t0 + (t1 - t0) * acc / sum(pesi))
        i = j
    return tempi, trovate


def cmd_allinea(prj, a):
    mp3s = sorted(prj.glob("audio_per_srt_*.mp3"))
    if not mp3s:
        raise SystemExit("Manca audio_per_srt_*.mp3 nel progetto.")
    audio = mp3s[0]
    frasi = M.leggi_copione(prj)
    c = M.cfg()
    extra = {int(k): v for k, v in M.progetto(prj).get("pause_extra", {}).items()}
    if a.parole:
        whisper = json.loads(Path(a.parole).read_text(encoding="utf-8"))["parole"]
    else:
        print(f"Trascrizione con faster-whisper ({a.modello}), qualche minuto...")
        whisper = trascrivi(audio, a.modello)

    parole, di_frase = [], []
    for f in frasi:
        for w in f["testo"].split():
            parole.append(w)
            di_frase.append(f["n"])
    tempi, trovate = allinea_parole(parole, whisper)
    print(f"Parole del copione: {len(parole)}, agganciate a whisper: {trovate} ({100 * trovate / len(parole):.0f}%)")

    tot = M.durata(audio)
    sil = silenzi(audio)
    # whisper allunga spesso la fine delle parole dentro le pause: i silenzi veri (ffmpeg) comandano
    for i, (x, y) in enumerate(tempi):
        for s, e in sil:
            if s <= x < e:                    # parola che "inizia" dentro un silenzio
                x, y = e, max(y, e + 0.1)
            if x < s < y and e - s >= 0.15:   # parola che sborda nel silenzio dopo
                y = max(x + 0.1, s)
        tempi[i] = (x, y)
    per_n = {f["n"]: [(w, *t) for w, t, n in zip(parole, tempi, di_frase) if n == f["n"]] for f in frasi}

    # inizio di ogni frase nell'audio: fine del silenzio che separa le frasi. Tra una frase e l'altra
    # montaggio.py mette ESATTAMENTE la pausa (0,35 / 0,75 s + pause_extra) e taglia il silenzio di ogni
    # frase lasciandone 0,05 s all'inizio: quindi si cerca un silenzio lungo almeno la pausa, vicino alla
    # prima parola della frase secondo whisper.
    inizi, avvisi = {frasi[0]["n"]: 0.0}, []
    for k in range(1, len(frasi)):
        f, prec = frasi[k], frasi[k - 1]
        p = pausa(prec, c, extra)
        prima = per_n[f["n"]][0][1]
        cand = [(s, e) for s, e in sil if e - s >= p + 0.03 and abs(e - prima) <= 2.5 and e - 0.05 > inizi[prec["n"]]]
        if cand:
            s, e = min(cand, key=lambda x: abs(x[1] - prima))
            inizi[f["n"]] = e - 0.05
            if abs(e - prima) > 0.6:
                avvisi.append(f"frase {f['n']}: il pezzo di voce inizia a {e:.2f} s, ma il copione della frase "
                              f"inizia a {prima:.2f} s (voce tagliata male tra le frasi {prec['n']} e {f['n']})")
        else:
            inizi[f["n"]] = per_n[prec["n"]][-1][2] + 0.08 + p
            avvisi.append(f"frase {f['n']}: nessun silenzio lungo {p:.2f} s prima, inizio stimato")
    durate = {}
    for k, f in enumerate(frasi):
        fine_blocco = inizi[frasi[k + 1]["n"]] if k + 1 < len(frasi) else tot
        durate[f["n"]] = round(fine_blocco - inizi[f["n"]] - pausa(f, c, extra), 3)
    vd = M.lavoro(prj, "voce")
    (vd / "durate.json").write_text(json.dumps(durate, indent=1))
    print(f"durate.json: {vd / 'durate.json'}  (somma blocchi {sum(durate.values()) + sum(pausa(f, c, extra) for f in frasi):.2f} s, audio {tot:.2f} s)")
    for x in avvisi:
        print("  ATTENZIONE", x)

    if a.taglia_voce:
        for f in frasi:
            out = vd / f"{f['n']:03d}.wav"
            subprocess.run(["ffmpeg", "-y", "-v", "error", "-ss", f"{inizi[f['n']]:.3f}", "-t", f"{durate[f['n']]:.3f}",
                            "-i", str(audio), "-ar", "48000", "-ac", "1", str(out)], check=True)
        print(f"Voci singole ritagliate dall'mp3 in {vd} (montaggio.py non rifara' la voce).")

    blocchi = []
    for k, f in enumerate(frasi):   # i sottotitoli seguono le parole: una frase finisce dove parte la dopo
        fine_scena = per_n[frasi[k + 1]["n"]][0][1] if k + 1 < len(frasi) else tot
        blocchi += sottotitoli_frase(per_n[f["n"]], fine_scena, a.max_caratteri, a.righe, a.max_secondi)
    return blocchi


# ---------------------------------------------------------------- modo "frasi" (tempi presi frase per frase)

def aggancia(tempi, parole, sil):
    """I silenzi veri (ffmpeg) comandano: una parola non parte dentro una pausa, ne' un attimo prima di una
    pausa se quella precedente chiude con la punteggiatura (whisper anticipa l'inizio delle parole)."""
    out = []
    for i, (x, y) in enumerate(tempi):
        for s, e in sil:
            dopo_punto = i > 0 and re.search(r'[,;:.!?]["»]?$', parole[i - 1])
            if s <= x < e or (dopo_punto and e - s >= 0.15 and 0 <= s - x <= 0.25):
                x, y = e, max(y, e + 0.1)
            elif x < s < y and e - s >= 0.15:
                y = max(x + 0.1, s)
        out.append((x, y))
    return out


def cmd_frasi(prj, a):
    """Trascrive ogni lavoro/voce/NNN.wav da sola: una parola non puo' finire nella frase sbagliata."""
    from faster_whisper import WhisperModel
    m, blocchi = WhisperModel(a.modello, device="cpu", compute_type="int8"), []
    for f in M.frasi_con_tempi(prj):
        wav = M.lavoro(prj, "voce") / f"{f['n']:03d}.wav"
        segs, _ = m.transcribe(pcm16k(wav), language="it", word_timestamps=True, beam_size=5,
                               condition_on_previous_text=False)
        parole = f["testo"].split()
        tempi, _ = allinea_parole(parole, [{"w": w.word.strip(), "a": w.start, "b": w.end} for s in segs for w in s.words])
        tempi = aggancia(tempi, parole, silenzi(wav))
        blocchi += sottotitoli_frase([(w, f["inizio"] + x, f["inizio"] + y) for w, (x, y) in zip(parole, tempi)],
                                     f["inizio"] + f["scena"], a.max_caratteri, a.righe, a.max_secondi)
    return blocchi


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("modo", choices=["voce", "allinea", "frasi"])
    ap.add_argument("progetto")
    ap.add_argument("--max-caratteri", type=int, default=42)
    ap.add_argument("--righe", type=int, default=1, choices=[1, 2])
    ap.add_argument("--max-secondi", type=float, default=4.0)
    ap.add_argument("--parole", help="allinea: json gia' trascritto ({'parole': [{w, a, b}]})")
    ap.add_argument("--modello", default="medium", help="allinea: modello faster-whisper (small, medium, large-v3)")
    ap.add_argument("--taglia-voce", action="store_true")
    ap.add_argument("--uscita", default="sottotitoli.srt")
    a = ap.parse_args()
    prj = Path(a.progetto)
    if not prj.is_absolute():
        prj = (BASE / "progetti" / prj) if (BASE / "progetti" / prj).exists() else prj.resolve()
    blocchi = {"voce": cmd_voce, "allinea": cmd_allinea, "frasi": cmd_frasi}[a.modo](prj, a)
    for i in range(len(blocchi) - 1):   # mai due sottotitoli insieme
        x, y, t = blocchi[i]
        blocchi[i] = (x, max(x + 0.1, min(y, blocchi[i + 1][0] - 0.02)), t)
    out = prj / a.uscita
    scrivi_srt(out, blocchi)
    problemi = controlla(blocchi, a.max_caratteri, a.righe, a.max_secondi)
    print(f"SRT: {out} ({len(blocchi)} sottotitoli)" + ("" if problemi else ", controlli ok"))
    for p in problemi:
        print("  PROBLEMA", p)


if __name__ == "__main__":
    main()

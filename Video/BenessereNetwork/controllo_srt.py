#!/usr/bin/env python3
"""Controllo indipendente dei sottotitoli: riascolta ogni frase ritagliata (lavoro/voce/NNN.wav) e verifica
1) che contenga proprio il testo del copione, 2) che ogni sottotitolo parta con la sua parola (scarto max 0,3 s).
Uso: python controllo_srt.py PROGETTO [--modello medium]  (un modello diverso da quello usato per l'SRT)   Esce con errore se una frase non passa."""
import argparse, difflib, re, sys
import numpy as np
import montaggio as M, srt_da_voce as S


def leggi_srt(p):
    def sec(x):
        h, m, s = x.replace(",", ".").split(":")
        return int(h) * 3600 + int(m) * 60 + float(s)
    out = []
    for b in re.split(r"\n\s*\n", p.read_text(encoding="utf-8").strip()):
        r = b.split("\n")
        a, z = r[1].split(" --> ")
        out.append((sec(a), sec(z), " ".join(r[2:])))
    return out


def attacco(wav):
    """Secondo in cui parte davvero la voce, misurato dal volume (whisper segna 0,00 anche se c'e' una pausa)."""
    x = S.pcm16k(wav).astype(float)
    r = np.sqrt((x[:len(x) // 160 * 160].reshape(-1, 160) ** 2).mean(1))
    forte = 20 * np.log10(r / r.max() + 1e-9) > -25
    return int(np.argmax(np.convolve(forte, np.ones(5), "valid") >= 5)) / 100


def main():
    from faster_whisper import WhisperModel
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(); ap.add_argument("progetto"); ap.add_argument("--modello", default="medium")
    a = ap.parse_args()
    prj = M.BASE / "progetti" / a.progetto if hasattr(M, "BASE") else S.BASE / "progetti" / a.progetto
    frasi = M.frasi_con_tempi(prj)
    srt = leggi_srt(prj / "sottotitoli.srt")
    if " ".join(t for _, _, t in srt).split() != " ".join(f["testo"] for f in frasi).split():
        raise SystemExit("FERMO: il testo dei sottotitoli non e' identico al copione.")
    modello, k, problemi = WhisperModel(a.modello, device="cpu", compute_type="int8"), 0, []
    for f in frasi:
        segs, _ = modello.transcribe(S.pcm16k(prj / "lavoro" / "voce" / f"{f['n']:03d}.wav"), language="it",
                                     word_timestamps=True, beam_size=5, condition_on_previous_text=False)
        w = [{"w": x.word.strip(), "a": x.start, "b": x.end, "p": x.probability} for s in segs for x in s.words]
        parole = f["testo"].split()
        uguale = difflib.SequenceMatcher(None, S.norm(f["testo"]), S.norm("".join(x["w"] for x in w))).ratio()
        fiducia = sum(x["p"] for x in w) / max(1, len(w))
        tempi, _ = S.allinea_parole(parole, w)
        tempi = S.aggancia(tempi, parole, S.silenzi(prj / "lavoro" / "voce" / f"{f['n']:03d}.wav"))
        i, scarti = 0, []
        while i < len(parole):
            t = tempi[i][0] if i else attacco(prj / "lavoro" / "voce" / f"{f['n']:03d}.wav")
            scarti.append((srt[k][0] - f["inizio"] - t, srt[k][2]))
            i += len(srt[k][2].split()); k += 1
        peggio = max(scarti, key=lambda x: abs(x[0]))
        ok = uguale >= 0.9 and fiducia >= 0.75 and abs(peggio[0]) <= 0.3
        print(f"{'ok ' if ok else 'NO '} frase {f['n']:>2}: testo {uguale:.0%}, fiducia {fiducia:.0%}, "
              f"scarto max {peggio[0]:+.2f} s ({peggio[1]})")
        if not ok:
            problemi.append(f["n"])
    if problemi:
        raise SystemExit(f"FERMO: frasi da controllare {problemi}")
    print("SRT approvato: tutte le frasi entro 0,3 s.")


if __name__ == "__main__":
    main()

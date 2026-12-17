#!/usr/bin/env python3
"""Allineamento FORZATO testo-voce: il testo del copione e' dato, il modello acustico italiano (wav2vec2, CTC)
dice solo QUANDO viene pronunciata ogni parola. Non e' una trascrizione.
Uso: python allinea_voce.py PROGETTO   -> scrive sottotitoli.srt, poi va lanciato controllo_srt.py"""
import re, sys
import numpy as np, torch, torchaudio
import montaggio as M, srt_da_voce as S

NUMERI = {"r-mineral": "erremineral"}


def carica():
    b = torchaudio.pipelines.VOXPOPULI_ASR_BASE_10K_IT
    return b.get_model().eval(), {c: i for i, c in enumerate(b.get_labels())}


def ascolta(modello, x, passo=2.0, contesto=1.0):
    """Probabilita' delle lettere a finestre sovrapposte: sulla frase intera il modello a volte si spegne a meta'."""
    s, n, out = 320, x.shape[1], []          # 320 campioni = 1 passo del modello (20 ms)
    P, C = int(passo * 16000) // s * s, int(contesto * 16000) // s * s
    for a in range(0, n, P):
        i, f = max(0, a - C), min(n, a + P + C)
        if f - a < 800:
            break
        with torch.inference_mode():
            e, _ = modello(x[:, i:f])
        e = torch.log_softmax(e, -1)
        out.append(e[:, (a - i) // s:(a - i) // s + P // s])
    return torch.cat(out, 1)


ASCOLTI = [(99, 0), (2, 1), (3, 1.5), (1.5, 1.5), (4, 1)]   # frase intera, poi finestre diverse (secondi)


def allinea(modello, diz, wav, testo):
    """Prova piu' modi di ascolto e tiene quello con la fiducia media piu' alta."""
    prove = [allinea_uno(modello, diz, wav, testo, *a) for a in ASCOLTI]
    return max(prove, key=lambda t: np.mean([p for _, _, p in t]))


def allinea_uno(modello, diz, wav, testo, passo, contesto):
    """-> [(inizio, fine, fiducia)] una per parola del testo, in secondi dall'inizio del wav."""
    x = torch.from_numpy(S.pcm16k(wav).copy())[None]
    em = ascolta(modello, x, passo, contesto)
    ids, di_parola = [], []
    for k, w in enumerate(testo.split()):
        w = w.lower().strip('"«»')
        w = NUMERI.get(re.sub(r"[^\w-]", "", w), w)
        for c in (["|"] if ids else []) + [c for c in w if c in diz and c not in "|-<>/"]:
            ids.append(diz[c]); di_parola.append(None if c == "|" else k)
    cammino, punti = torchaudio.functional.forced_align(em, torch.tensor([ids]), blank=0)
    tratti = torchaudio.functional.merge_tokens(cammino[0], punti[0].exp())
    sec, out = 320 / 16000, []
    for k in range(len(testo.split())):
        t = [s for s, q in zip(tratti, di_parola) if q == k]
        out.append((t[0].start * sec, t[-1].end * sec, float(np.mean([s.score for s in t]))) if t else None)
    for k, v in enumerate(out):   # parola senza lettere riconoscibili: attaccata alla precedente
        if v is None:
            out[k] = (out[k - 1][1], out[k - 1][1] + 0.1, 0.0)
    return out


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    prj = S.BASE / "progetti" / sys.argv[1]
    modello, diz = carica()
    blocchi, basse = [], []
    for f in M.frasi_con_tempi(prj):
        wav, parole = M.lavoro(prj, "voce") / f"{f['n']:03d}.wav", f["testo"].split()
        t = allinea(modello, diz, wav, f["testo"])
        media = float(np.mean([p for _, _, p in t]))
        print(f"frase {f['n']:>2}: fiducia {media:.0%}")
        if media < 0.6:
            basse.append(f["n"])
        tempi = S.aggancia([(a, b) for a, b, _ in t], parole, S.silenzi(wav))
        blocchi += S.sottotitoli_frase([(w, f["inizio"] + a, f["inizio"] + b) for w, (a, b) in zip(parole, tempi)],
                                       f["inizio"] + f["scena"], 42, 1, 4.0)
    for i in range(len(blocchi) - 1):
        a, b, t = blocchi[i]
        blocchi[i] = (a, max(a + 0.1, min(b, blocchi[i + 1][0] - 0.02)), t)
    S.scrivi_srt(prj / "sottotitoli.srt", blocchi)
    print(f"{len(blocchi)} sottotitoli.", *S.controlla(blocchi, 42, 1, 4.0))
    if basse:
        raise SystemExit(f"FERMO: fiducia bassa nelle frasi {basse}")


if __name__ == "__main__":
    main()

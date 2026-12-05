"""Converte um audio em MIDI. Uso: midi.py entrada saida modo confianca juncao duracao_ms min_hz max_hz bpm"""
import sys
import numpy as np
import pretty_midi
from basic_pitch import FilenameSuffix, build_icassp_2022_model_path
from basic_pitch.inference import predict


def melodia(eventos, bpm, min_ms):
    """Deixa uma nota por vez, preferindo a mais forte e a mais proxima da anterior."""
    notas = [(float(e[0]), float(e[1]), int(e[2]), float(e[3])) for e in eventos]
    passo = 0.01
    total = int(max(n[1] for n in notas) / passo) + 1
    ativas = [[] for _ in range(total)]
    for i, n in enumerate(notas):
        for t in range(int(n[0] / passo), int(n[1] / passo)):
            ativas[t].append(i)
    trechos, anterior = [], None
    for t, lista in enumerate(ativas):
        if not lista:
            continue

        def nota(i):
            valor = notas[i][3]
            if anterior is not None:
                valor -= 0.012 * abs(notas[i][2] - notas[anterior][2])
            return valor + (0.1 if i == anterior else 0)

        anterior = max(lista, key=nota)
        ini = t * passo
        if trechos and trechos[-1][4] == anterior and abs(trechos[-1][1] - ini) < 1e-6:
            trechos[-1][1] = ini + passo
        else:
            trechos.append([ini, ini + passo, notas[anterior][2], notas[anterior][3], anterior])
    minimo = min(0.14, min_ms / 1000)
    juntas = []
    for x in (x for x in trechos if x[1] - x[0] >= minimo):
        if juntas and juntas[-1][2] == x[2] and x[0] - juntas[-1][1] < 0.09:
            juntas[-1][1] = x[1]
        else:
            juntas.append(x)
    midi = pretty_midi.PrettyMIDI(initial_tempo=bpm)
    piano = pretty_midi.Instrument(0)
    for i, x in enumerate(juntas):
        fim = x[1]
        if i + 1 < len(juntas) and 0 < juntas[i + 1][0] - fim < 0.15:
            fim = juntas[i + 1][0]
        forca = int(np.clip(55 + x[3] * 60, 55, 100))
        piano.notes.append(pretty_midi.Note(forca, x[2], x[0], fim))
    midi.instruments.append(piano)
    return midi


def main():
    entrada, saida, modo = sys.argv[1:4]
    confianca, juncao, duracao, minimo, maximo, bpm = map(float, sys.argv[4:10])
    modelo = build_icassp_2022_model_path(FilenameSuffix.onnx)
    _, midi, eventos = predict(
        entrada, modelo, onset_threshold=juncao, frame_threshold=confianca,
        minimum_note_length=duracao,
        # abaixo do La0 (27,5 Hz) o Basic Pitch zera as notas; nesse caso, sem limite
        minimum_frequency=minimo if minimo > 30 else None,
        maximum_frequency=maximo, midi_tempo=bpm)
    if not eventos:
        sys.exit("Nenhuma nota encontrada. Diminua a confianca.")
    if modo == "melodia":
        midi = melodia(eventos, bpm, duracao)
    total = sum(len(i.notes) for i in midi.instruments)
    if not total:
        sys.exit("Nenhuma nota sobrou. Diminua a duracao minima.")
    midi.write(saida)
    print("NOTAS", total)


if __name__ == "__main__":
    main()

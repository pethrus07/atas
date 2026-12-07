# -*- coding: utf-8 -*-
"""
Diarização offline do canal de LOOPBACK (participantes remotos), via sherpa-onnx.

Roda no venv 'diar' (Python 3.12) — separado do venv de transcrição (3.14),
porque o sherpa-onnx não tem roda para o 3.14. É chamado pelo transcribe.py por
subprocess. Aqui só entram numpy e sherpa_onnx.

Uso (CLI): python diarize.py <audio.pcm|audio.wav> [threshold] [num_speakers] [max_falantes] [referencia.wav]
                             [fatia_min] [min_segundos]      ← o teto da daily (19/10/2026); "" = sem referência
            python diarize.py conferir <audio> [threshold]    ← os dois motores dão os mesmos turnos?
Saída (stdout, última linha): JSON
    {"turnos": [{start, end, speaker}], "falantes": N, "modo": "...", "brutos": M,
     "motor": "nucleo" | "biblioteca", "motor_segundos": {...}, "motor_erro": "..." (se caiu na reserva),
     "motor_processos": {"teto": 8, "minimo": 3},   ← minimo < teto = rodou no modo leve (ATAS_DIAR_CONTROLE)
     "similaridade": {speaker: cosseno com a voz de referência}}   ← só com referência

Dois motores, mesmos turnos (07/12/2026): 'nucleo' (padrão, diar_nucleo.py) faz a parte cara uma vez,
repartida entre processos, e corta o agrupamento quantas vezes precisar; 'biblioteca' é o caminho
antigo, uma passada inteira da sherpa-onnx por corte, e fica de reserva automática.

Modelos (offline, baixados uma vez) em models/diar/:
  - sherpa-onnx-pyannote-segmentation-3-0/model.onnx  (detecta fala/troca de voz)
  - nemo_en_titanet_small.onnx  (TitaNet-small — vetor de voz p/ agrupar quem é quem; padrão desde
    07/12/2026. embedding.onnx, o CAM++ de julho, fica de reserva; `diar_modelo_voz` escolhe)

Como o número de falantes é decidido (v2, 30/09/2026):
  1. **Número conhecido** (o Pedro informou os participantes na partida) → é
     cravado. É a alavanca mais forte: com um inteiro >= 1 o threshold nem é consultado.
  2. **Número desconhecido** → agrupa pelo threshold e aplica o TETO: só conta como
     pessoa o grupo que ocupa >= FATIA_MIN do tempo de fala; se sobrar menos grupos
     relevantes do que o agrupamento abriu, corta de novo cravando esse número
     (limitado a max_falantes; no motor 'nucleo' esse segundo corte reaproveita os vetores de
     voz, na biblioteca é outra passada inteira). É o conserto do "1 pessoa = 78 Participantes" de
     08/09/2026: a cauda de clusters minúsculos era a mesma voz variando pelo codec.
     O teto é parametrizável (fatia_min, min_segundos) só para a daily da Parresia (19/10/2026):
     com 8 pessoas em 1 h, quem fala 1 min tem ~1,7% da fala e seria apagado pelos 5%/20 s da
     reunião normal. Sem esses argumentos, o comportamento é o de sempre (FATIA_MIN, MIN_SEG_S).
"""
import json
import os
import pathlib
import sys
import wave

import numpy as np
import sherpa_onnx

BASE = pathlib.Path(__file__).parent
SEG = BASE / "models" / "diar" / "sherpa-onnx-pyannote-segmentation-3-0" / "model.onnx"
SR = 16000


def nucleos():
    """Quantos núcleos do processador a separação usa: no motor 'nucleo' são PROCESSOS de 1 núcleo
    cada; na biblioteca, as threads dos modelos. O padrão da biblioteca é 1 (medido em 07/12/2026:
    a separação de uma reunião de 62 min ocupava 1 núcleo de 16 por 20 min); com 8 threads o mesmo
    trecho de 10 min só caiu de 118 s para 82 s. Em processos rende mais (10 min: 79 s com 1, 30 s com
    4, 24 s com 8, 22 s com 16), mas satura perto de 3,5x: com todos os núcleos ocupados o notebook
    baixa a velocidade de cada um. Vem de ATAS_DIAR_NUCLEOS (config `diar_nucleos`), senão metade dos
    núcleos lógicos, no máximo 8."""
    try:
        n = int(os.environ.get("ATAS_DIAR_NUCLEOS") or 0)
    except ValueError:
        n = 0
    return n if n >= 1 else max(1, min(8, (os.cpu_count() or 2) // 2))
FATIA_MIN = 0.05     # grupo com menos de 5% da fala não é contado como pessoa
MIN_SEG_S = 20.0     # ...nem grupo com menos de 20 s de fala no total


def modelo_voz():
    """O modelo de vetor de voz em uso (o mesmo nos dois motores e na comparação com a voz de
    referência): ver diar_nucleo.modelo_voz."""
    import diar_nucleo
    return diar_nucleo.modelo_voz()


def _ler(caminho):
    p = pathlib.Path(caminho)
    if p.suffix.lower() == ".pcm":
        n = p.stat().st_size // 2
        return np.fromfile(str(p), dtype="<i2", count=n).astype(np.float32) / 32768.0, SR
    with wave.open(str(p), "rb") as w:
        sr, ch, n = w.getframerate(), w.getnchannels(), w.getnframes()
        raw = w.readframes(n)
    a = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
    if ch > 1:
        a = a.reshape(-1, ch).mean(axis=1)
    return a, sr


def _rodar(audio, threshold, num_clusters):
    cfg = sherpa_onnx.OfflineSpeakerDiarizationConfig(
        segmentation=sherpa_onnx.OfflineSpeakerSegmentationModelConfig(
            pyannote=sherpa_onnx.OfflineSpeakerSegmentationPyannoteModelConfig(model=str(SEG)),
            num_threads=nucleos(),
        ),
        embedding=sherpa_onnx.SpeakerEmbeddingExtractorConfig(model=str(modelo_voz()), num_threads=nucleos()),
        # threshold = distância máxima para dois trechos serem a MESMA pessoa:
        # quanto menor, mais locutores. Voz de loopback varia muito pelo codec.
        clustering=sherpa_onnx.FastClusteringConfig(
            num_clusters=int(num_clusters), threshold=float(threshold)),
        # Descartam fala e pausa curtas demais: sem isso, um "aham" no meio da
        # frase do outro abriria turno e o rótulo trocaria no meio do trecho.
        min_duration_on=0.3,
        min_duration_off=0.5,
    )
    if not cfg.validate():
        raise RuntimeError("configuração de diarização inválida (modelos ausentes?)")
    sd = sherpa_onnx.OfflineSpeakerDiarization(cfg)
    res = sd.process(audio).sort_by_start_time()
    return [{"start": round(r.start, 2), "end": round(r.end, 2), "speaker": int(r.speaker)}
            for r in res]


def relevantes(turnos, fatia_min=FATIA_MIN, min_seg=MIN_SEG_S):
    """Quantos grupos têm fala suficiente para serem uma pessoa de verdade."""
    tempo = {}
    for t in turnos:
        tempo[t["speaker"]] = tempo.get(t["speaker"], 0.0) + (t["end"] - t["start"])
    total = sum(tempo.values()) or 1.0
    return sum(1 for v in tempo.values() if v / total >= fatia_min and v >= min_seg)


def _embedding(extrator, audio):
    st = extrator.create_stream()
    st.accept_waveform(SR, audio)
    st.input_finished()
    v = np.asarray(extrator.compute(st), dtype=np.float32)
    return v / (np.linalg.norm(v) + 1e-9)


def similaridades(audio, turnos, referencia, max_s=30.0, min_s=2.0):
    """Quanto a voz de cada grupo parece com a voz de referência (cosseno entre os vetores CAM++).

    Serve ao áudio do celular (14/10/2026): um canal só, com o Pedro junto dos outros. A referência
    é uma amostra da voz dele tirada do canal do microfone de uma reunião gravada pelo Atas (que só
    tem ele). Cada grupo entra com os turnos mais longos até `max_s`; grupo com menos de `min_s`
    de fala fica de fora (vetor de voz de 1 s não diz nada)."""
    ext = sherpa_onnx.SpeakerEmbeddingExtractor(
        sherpa_onnx.SpeakerEmbeddingExtractorConfig(model=str(modelo_voz()), num_threads=nucleos()))
    ref, sr = _ler(referencia)
    if sr != SR or ref.size < SR * min_s:
        raise RuntimeError("amostra de referência ausente, curta ou fora de 16 kHz")
    e_ref = _embedding(ext, ref)
    out = {}
    for spk in sorted({t["speaker"] for t in turnos}):
        pedacos, tot = [], 0.0
        for t in sorted((t for t in turnos if t["speaker"] == spk),
                        key=lambda t: t["end"] - t["start"], reverse=True):
            pedacos.append(audio[int(t["start"] * SR):int(t["end"] * SR)])
            tot += t["end"] - t["start"]
            if tot >= max_s:
                break
        if tot < min_s:
            continue
        out[str(spk)] = round(float(np.dot(e_ref, _embedding(ext, np.concatenate(pedacos)))), 3)
    return out


def motor_pedido():
    """'nucleo' (padrão: diar_nucleo.py, uma passada repartida entre processos) ou 'biblioteca' (o
    caminho antigo, uma passada inteira da sherpa-onnx por corte). Vem de ATAS_DIAR_MOTOR (config
    `diar_motor`). Os dois dão os mesmos turnos; só o tempo muda."""
    m = (os.environ.get("ATAS_DIAR_MOTOR") or "nucleo").strip().lower()
    return m if m in ("nucleo", "biblioteca") else "nucleo"


class Separador:
    """Entrega os turnos de um corte do agrupamento (−1 = pelo limiar; n = cravando n grupos).

    Com o motor 'nucleo' a parte cara (segmentação e vetores de voz) é feita UMA vez no começo e cada
    corte custa décimos de segundo: é o que dispensa a segunda passada do modo teto. Se o miolo não
    puder rodar (falta o onnxruntime, áudio curto ou em outro formato, qualquer erro), cai para a
    biblioteca, que refaz tudo a cada corte, e o motivo vai na saída (`motor_erro`)."""

    def __init__(self, caminho, audio, threshold):
        self.audio, self.threshold = audio, threshold
        self.prep, self.motor, self.erro, self.tempos = None, "biblioteca", None, None
        self.processos = None           # {"teto", "minimo"}: minimo < teto = rodou aliviada (modo leve)
        if motor_pedido() != "nucleo":
            return
        try:
            import diar_nucleo
            # modo leve (07/12/2026): quem chamou aponta um arquivo com quantos processos podem
            # trabalhar agora; ele é relido durante a separação (diar_nucleo.limite_do_arquivo)
            controle = (os.environ.get("ATAS_DIAR_CONTROLE") or "").strip()
            if controle:
                self.prep = diar_nucleo.preparar(caminho, nucleos(),
                                                 diar_nucleo.limite_do_arquivo(controle, nucleos()))
            else:
                self.prep = diar_nucleo.preparar(caminho, nucleos())
            if self.prep is not None:
                self.motor, self.tempos, self._nucleo = "nucleo", self.prep["tempos"], diar_nucleo
                if self.prep.get("processos"):
                    self.processos = {"teto": self.prep["processos"],
                                      "minimo": self.prep.get("processos_minimo", self.prep["processos"])}
            else:
                self.erro = "áudio curto ou fora de PCM mono de 16 bits a 16 kHz"
        except Exception as e:                        # o miolo é só velocidade: nunca derruba a separação
            self.prep, self.erro = None, f"{type(e).__name__}: {e}"[:300]

    def cortar(self, num_clusters):
        if self.prep is not None:
            return self._nucleo.turnos(self.prep, int(num_clusters), self.threshold)
        return _rodar(self.audio, self.threshold, int(num_clusters))


def diarizar(caminho, threshold=0.5, num_speakers=-1, max_falantes=6, referencia=None,
             fatia_min=FATIA_MIN, min_seg=MIN_SEG_S):
    audio, sr = _ler(caminho)
    if sr != SR:
        raise RuntimeError(f"áudio a {sr}Hz, esperado {SR}Hz")
    if audio.size == 0:
        return {"turnos": [], "falantes": 0, "modo": "vazio", "brutos": 0}
    sep = Separador(caminho, audio, threshold)
    if int(num_speakers) >= 1:
        turnos = sep.cortar(int(num_speakers))
        res = {"turnos": turnos, "falantes": len({t["speaker"] for t in turnos}),
               "modo": "informado", "brutos": int(num_speakers)}
    else:
        turnos = sep.cortar(-1)
        brutos = len({t["speaker"] for t in turnos})
        n = max(1, min(int(max_falantes), relevantes(turnos, fatia_min, min_seg)))
        if n < brutos:
            turnos = sep.cortar(n)
            modo = "teto"
        else:
            modo = "limiar"
        res = {"turnos": turnos, "falantes": len({t["speaker"] for t in turnos}),
               "modo": modo, "brutos": brutos}
    res["motor"] = sep.motor
    res["modelo_voz"] = modelo_voz().name
    if sep.tempos:
        res["motor_segundos"] = sep.tempos
    if sep.processos:
        res["motor_processos"] = sep.processos
    if sep.erro and motor_pedido() == "nucleo":
        res["motor_erro"] = sep.erro
    if referencia:
        try:
            res["similaridade"] = similaridades(audio, res["turnos"], referencia)
        except Exception as e:                    # referência é bônus: nunca derruba a diarização
            res["similaridade_erro"] = f"{type(e).__name__}: {e}"[:300]
    return res


def conferir(caminho, threshold=0.7, cravar=(2, 4)):
    """Roda os DOIS motores no mesmo áudio e diz se os turnos saem iguais, um a um, no corte pelo
    limiar e cravando cada n de `cravar`. É a prova a refazer quando o sherpa-onnx for atualizado:
    o miolo copia as contas da versão 1.13.4.   Uso: python diarize.py conferir <audio> [limiar]"""
    import time
    import diar_nucleo
    audio, sr = _ler(caminho)
    if sr != SR:
        raise RuntimeError(f"áudio a {sr}Hz, esperado {SR}Hz")
    t0 = time.time()
    prep = diar_nucleo.preparar(caminho, nucleos())
    if prep is None:
        return {"identico": None, "motivo": "áudio curto ou fora de PCM mono de 16 bits a 16 kHz"}
    t1 = time.time()
    cortes, s_bib = [], 0.0
    for k in (-1,) + tuple(int(x) for x in cravar):
        meu = diar_nucleo.turnos(prep, k, threshold)
        tb = time.time()
        dela = _rodar(audio, threshold, k)
        s_bib += time.time() - tb
        cortes.append({"corte": "limiar" if k < 0 else f"n={k}", "turnos": len(meu), "turnos_biblioteca": len(dela),
                       "identico": meu == dela})
    return {"identico": all(c["identico"] for c in cortes), "cortes": cortes, "minutos": round(audio.size / SR / 60, 1),
            "segundos_nucleo": round(t1 - t0, 1), "segundos_biblioteca_por_corte": round(s_bib / len(cortes), 1),
            "processos": prep["processos"]}


if __name__ == "__main__":
    if sys.argv[1] == "conferir":
        print(json.dumps(conferir(sys.argv[2], float(sys.argv[3]) if len(sys.argv) > 3 else 0.7), ensure_ascii=False))
        sys.exit(0)
    arq = sys.argv[1]
    thr = float(sys.argv[2]) if len(sys.argv) > 2 else 0.5
    nsp = int(sys.argv[3]) if len(sys.argv) > 3 else -1
    mx = int(sys.argv[4]) if len(sys.argv) > 4 else 6
    ref = sys.argv[5] if len(sys.argv) > 5 and sys.argv[5] else None
    fmin = float(sys.argv[6]) if len(sys.argv) > 6 and sys.argv[6] else FATIA_MIN
    smin = float(sys.argv[7]) if len(sys.argv) > 7 and sys.argv[7] else MIN_SEG_S
    print(json.dumps(diarizar(arq, thr, nsp, mx, ref, fmin, smin), ensure_ascii=False))

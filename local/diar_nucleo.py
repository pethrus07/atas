# -*- coding: utf-8 -*-
"""
O miolo da separação de vozes, refeito aqui para custar UMA passada e usar os núcleos de verdade.

Por que existe (07/12/2026, docs/MELHORIAS.md §23). A biblioteca (sherpa-onnx) faz três coisas:
segmenta o áudio em janelas de 10 s (quem fala em cada quadro), tira um vetor de voz de cada
(janela, falante) e agrupa os vetores. Só o agrupamento muda entre "cortar pelo limiar" e "cravar n
grupos", e ele custa décimos de segundo; mas a biblioteca não guarda os vetores, então o modo teto do
Ágora pagava duas vezes a parte cara (98% do tempo). E os modelos dela escalam mal com núcleos:
8 núcleos davam só 1,4x.

Aqui a parte cara roda uma vez, repartida entre PROCESSOS de 1 núcleo cada (as janelas e os vetores
são independentes entre si), e o agrupamento é cortado quantas vezes for preciso. Medido na daily de
62 min de 07/12: 159 s contra 1.236 s, com os turnos IDÊNTICOS aos da biblioteca nos dois cortes
(845 e 661 turnos, comparados um a um).

O resultado é o mesmo porque a conta segue o C++ da biblioteca linha a linha
(`offline-speaker-diarization-pyannote-impl.h`, v1.13.4), inclusive a aritmética em float de 32 bits e
o desempate do `std::partial_sort`, e usa os MESMOS modelos, o mesmo extrator de vetor de voz e o
mesmo agrupador (`sherpa_onnx.FastClustering`). O que sai da biblioteca é só a execução do modelo de
segmentação, que ela não expõe: aqui ela roda pelo pacote `onnxruntime`, na MESMA versão que o
sherpa-onnx embute (1.27.0 no sherpa-onnx 1.13.4). Ao atualizar o sherpa-onnx, conferir de novo com
`python diarize.py conferir <audio>` antes de confiar.

Roda no venv 'diar'. No import só entra numpy: onnxruntime e sherpa_onnx carregam na hora do uso (os
testes das contas rodam no venv principal, que não tem nenhum dos dois).
"""
import os
import pathlib
import time

import numpy as np

BASE = pathlib.Path(__file__).parent
SEG = BASE / "models" / "diar" / "sherpa-onnx-pyannote-segmentation-3-0" / "model.onnx"
# O modelo de vetor de voz (quem é quem). Desde 07/12/2026 o padrão é o TitaNet-small (NeMo): medido
# contra gabarito e no áudio real, o CAM++ que veio em julho (embedding.onnx) confundia as pessoas em
# 26 a 35% das comparações de trechos limpos, e a separação punha 48% da fala no grupo errado; com o
# TitaNet, 8%, no mesmo tempo de processamento (MELHORIAS 24). O antigo fica de reserva.
EMB = BASE / "models" / "diar" / "nemo_en_titanet_small.onnx"
EMB_ANTIGO = BASE / "models" / "diar" / "embedding.onnx"
F = np.float32


def modelo_voz():
    """O arquivo do modelo de vetor de voz em uso. ATAS_DIAR_MODELO_VOZ (config `diar_modelo_voz`)
    escolhe outro: nome de arquivo em models/diar/ ou caminho inteiro (`embedding.onnx` volta ao
    antigo). Sem a variável, ou se o arquivo pedido não existir, vale o padrão (EMB); e se nem ele
    estiver na máquina, o antigo. A saída do diarize.py diz qual rodou (`modelo_voz`)."""
    v = (os.environ.get("ATAS_DIAR_MODELO_VOZ") or "").strip()
    if v:
        p = pathlib.Path(v)
        p = p if p.is_absolute() else BASE / "models" / "diar" / v
        if p.exists():
            return p
    return EMB if EMB.exists() else EMB_ANTIGO


LOTE_JANELAS = 8        # janelas por tarefa da segmentação
LOTE_VETORES = 6        # vetores de voz por tarefa


# ------------------------------------------------------------------ o áudio, direto do disco
def mapear(caminho):
    """O áudio como int16 mapeado do disco (cada processo lê só o pedaço que usa). Devolve None se
    não for PCM cru nem WAV mono de 16 bits a 16 kHz: aí quem chama usa a biblioteca."""
    p = pathlib.Path(caminho)
    if p.suffix.lower() == ".pcm":
        return np.memmap(str(p), dtype="<i2", mode="r") if p.stat().st_size >= 2 else None
    with open(p, "rb") as f:
        cab = f.read(12)
        if cab[:4] != b"RIFF" or cab[8:12] != b"WAVE":
            return None
        fmt = None
        while True:
            c = f.read(8)
            if len(c) < 8:
                return None
            tam = int.from_bytes(c[4:8], "little")
            if c[:4] == b"fmt ":
                fmt = f.read(tam + (tam & 1))
                continue
            if c[:4] == b"data":
                pos = f.tell()
                break
            f.seek(tam + (tam & 1), 1)
    if fmt is None or len(fmt) < 16:
        return None
    codigo, canais = int.from_bytes(fmt[0:2], "little"), int.from_bytes(fmt[2:4], "little")
    taxa, bits = int.from_bytes(fmt[4:8], "little"), int.from_bytes(fmt[14:16], "little")
    if (codigo, canais, taxa, bits) != (1, 1, 16000, 16):
        return None
    tam = min(tam, p.stat().st_size - pos)
    return np.memmap(str(p), dtype="<i2", mode="r", offset=pos, shape=(tam // 2,)) if tam >= 2 else None


# ------------------------------------------------------------------ segmentação (quem fala em cada janela)
class Segmentador:
    def __init__(self, threads=1):
        import onnxruntime as ort
        so = ort.SessionOptions()
        so.intra_op_num_threads = threads
        so.inter_op_num_threads = 1
        self.sess = ort.InferenceSession(str(SEG), so, providers=["CPUExecutionProvider"])
        self.entrada = self.sess.get_inputs()[0].name
        m = self.sess.get_modelmeta().custom_metadata_map
        self.meta = {k: int(m[k]) for k in ("sample_rate", "window_size", "receptive_field_size",
                                            "receptive_field_shift", "num_speakers", "powerset_max_classes",
                                            "num_classes")}
        self.meta["window_shift"] = int(0.1 * self.meta["window_size"])
        self.mapa = mapa_de_classes(self.meta)

    def janela(self, x):
        """x: float32 com window_size amostras → matriz 0/1 (quadros, falantes da janela)."""
        out = self.sess.run(None, {self.entrada: np.ascontiguousarray(x, dtype=np.float32)[None, None, :]})[0][0]
        return self.mapa[out.argmax(axis=1)]


def mapa_de_classes(meta):
    """Classe do modelo → quais falantes da janela estão ativos (ninguém, um, ou um par)."""
    ns, nc = meta["num_speakers"], meta["num_classes"]
    if meta["powerset_max_classes"] > 2:
        raise RuntimeError("modelo de segmentação com mais de 2 falantes simultâneos: não suportado")
    mapa = np.zeros((nc, ns), dtype=np.int32)
    k = 1
    for j in range(ns):
        mapa[k, j] = 1
        k += 1
    if meta["powerset_max_classes"] == 2:
        for j in range(ns):
            for q in range(j + 1, ns):
                mapa[k, j] = mapa[k, q] = 1
                k += 1
    return mapa


def janelas(n, meta):
    """Início, em amostras, de cada janela (a última pode passar do fim: é completada com zeros)."""
    W, S = meta["window_size"], meta["window_shift"]
    if n <= W:
        return [0]
    return [i * S for i in range((n - W) // S + 1 + (1 if (n - W) % S > 0 else 0))]


# ------------------------------------------------------------------ as contas do meio (iguais às do C++)
def _inicio_quadro(i, meta):
    return int(float(F(i) * F(meta["window_shift"]) / F(meta["receptive_field_shift"])) + 0.5)


def _total_quadros(num_janelas, meta):
    return (meta["window_size"] + (num_janelas - 1) * meta["window_shift"]) // meta["receptive_field_shift"] + 1


def falantes_por_quadro(rotulos, meta):
    """Quantas pessoas falam em cada quadro do áudio (média das janelas que o cobrem, arredondada)."""
    nq = _total_quadros(len(rotulos), meta)
    conta, peso = np.zeros(nq, dtype=np.float32), np.zeros(nq, dtype=np.float32)
    for i, r in enumerate(rotulos):
        a = _inicio_quadro(i, meta)
        conta[a:a + r.shape[0]] += r.sum(axis=1).astype(np.float32)[:max(0, nq - a)]
        peso[a:a + r.shape[0]] += 1
    return ((conta / (peso + F(1e-12))) + F(0.5)).astype(np.int32)


def trechos_por_falante(rotulos, meta):
    """Para cada (janela, falante da janela) com fala bastante (10 quadros ou mais, fora os quadros com
    duas pessoas ao mesmo tempo): os trechos, em amostras, de onde sai o vetor de voz."""
    W, S = meta["window_size"], meta["window_shift"]
    pares, trechos = [], []
    for ci, r in enumerate(rotulos):
        limpo = np.where(r.sum(axis=1, keepdims=True) < 2, r, 0)
        nq, off = limpo.shape[0], ci * S
        for s in range(limpo.shape[1]):
            d = limpo[:, s]
            if int(d.sum()) < 10:
                continue
            borda = np.diff(np.concatenate(([0], d, [0])))
            lista = []
            for a, b in zip(np.flatnonzero(borda == 1).tolist(), np.flatnonzero(borda == -1).tolist()):
                if b == nq:                         # ativo até o fim da janela
                    b = nq - 1
                lista.append((int(F(a) / F(nq) * F(W) + F(off)), int(F(b) / F(nq) * F(W) + F(off))))
            pares.append((ci, s))
            trechos.append(lista)
    return pares, trechos


def dois_maiores(v):
    """Índices dos 2 maiores de cada linha, com o desempate do `std::partial_sort` que a biblioteca
    usa (um heap de 2 com o pior no topo: só sai quem perde para um valor ESTRITAMENTE maior), que
    não é o de uma ordenação estável. v: (linhas, K) com K >= 3."""
    lin = np.arange(v.shape[0])
    sobe = v[:, 1] > v[:, 0]
    topo, outro = np.where(sobe, 0, 1), np.where(sobe, 1, 0)
    for j in range(2, v.shape[1]):
        entra = v[:, j] > v[lin, topo]
        fica_embaixo = v[lin, outro] > v[:, j]
        topo, outro = (np.where(entra, np.where(fica_embaixo, j, outro), topo),
                       np.where(entra, np.where(fica_embaixo, outro, j), outro))
    return topo, outro


def montar(rotulos, pares, grupos, por_quadro, n, meta, min_on=0.3, min_off=0.5):
    """Do agrupamento aos turnos (ReLabel → ComputeSpeakerCount → FinalizeLabels → ComputeResult):
    em cada quadro fica(m) o(s) grupo(s) mais votado(s) pelas janelas que o cobrem; pausa de até
    `min_off` s do mesmo grupo é emendada e turno de até `min_on` s é descartado."""
    W, S, RS, RF, SR = (meta[k] for k in ("window_size", "window_shift", "receptive_field_shift",
                                          "receptive_field_size", "sample_rate"))
    if not grupos or int(por_quadro.max(initial=0)) == 0:
        return []
    K = max(grupos) + 1
    de = dict(zip(pares, grupos))
    nq = _total_quadros(len(rotulos), meta)
    conta = np.zeros((nq, K), dtype=np.int32)
    for ci, r in enumerate(rotulos):
        a = _inicio_quadro(ci, meta)
        # 0/1 por grupo: dois falantes da janela que caíram no mesmo grupo contam uma vez só
        novo = np.zeros((r.shape[0], K), dtype=np.int32)
        for s in range(r.shape[1]):
            g = de.get((ci, s))
            if g is not None:
                novo[:, g] |= r[:, s]
        conta[a:a + r.shape[0]] += novo[:max(0, nq - a)]
    if ((n - W) % S) > 0:
        conta = conta[:min(n // RS, nq - 1) + 1]
    final = np.zeros_like(conta)
    k = por_quadro[:conta.shape[0]]
    um = np.flatnonzero(k == 1)
    final[um, conta[um].argmax(axis=1)] = 1
    dois = np.flatnonzero(k >= 2)                    # (a segmentação dá no máximo 2 falantes por quadro)
    if dois.size and K <= 2:
        final[dois] = 1
    elif dois.size:
        topo, outro = dois_maiores(conta[dois])
        final[dois, topo] = 1
        final[dois, outro] = 1
    escala, desloc = F(RS) / F(SR), F(0.5 * RF / SR)
    out = []
    for g in range(K):
        col = final[:, g]
        borda = np.diff(np.concatenate(([0], col, [0])))
        junto = []
        for a, b in zip(np.flatnonzero(borda == 1).tolist(), np.flatnonzero(borda == -1).tolist()):
            if b == col.shape[0]:
                b = col.shape[0] - 1
            ini, fim = F(a) * escala + desloc, F(b) * escala + desloc
            if junto and junto[-1][1] < ini and F(junto[-1][1] + F(min_off)) >= ini:
                junto[-1][1] = fim
            else:
                junto.append([ini, fim])
        out += [(float(a), float(b), g) for a, b in junto if F(b - a) > F(min_on)]
    out.sort(key=lambda x: (x[0], x[2]))
    return [{"start": round(a, 2), "end": round(b, 2), "speaker": g} for a, b, g in out]


# ------------------------------------------------------------------ vetores de voz e agrupamento (da biblioteca)
class Vetorizador:
    def __init__(self, threads=1):
        import sherpa_onnx
        self.ext = sherpa_onnx.SpeakerEmbeddingExtractor(
            sherpa_onnx.SpeakerEmbeddingExtractorConfig(model=str(modelo_voz()), num_threads=threads))

    def vetor(self, audio, lista, sr=16000):
        """audio: float32; lista: [(início, fim)] em amostras de `audio`. None se não der vetor."""
        n, st, algum = audio.shape[0], self.ext.create_stream(), False
        for a, b in lista:
            b = min(b, n)
            if b - a > 0:
                st.accept_waveform(sr, np.ascontiguousarray(audio[a:b], dtype=np.float32))
                algum = True
        st.input_finished()
        if not algum or not self.ext.is_ready(st):
            return None
        v = np.asarray(self.ext.compute(st), dtype=np.float32)
        return None if np.isnan(v).any() else v


def agrupar(vetores, num_clusters=-1, threshold=0.5):
    """O agrupador da própria biblioteca (ligação completa sobre a distância do cosseno). Recebe uma
    CÓPIA porque ele normaliza a matriz no lugar, e normalizar duas vezes mudaria os últimos bits."""
    import sherpa_onnx
    fc = sherpa_onnx.FastClustering(sherpa_onnx.FastClusteringConfig(num_clusters=int(num_clusters),
                                                                     threshold=float(threshold)))
    return [int(x) for x in fc(np.array(vetores, dtype=np.float32, order="C", copy=True))]


# ------------------------------------------------------------------ os processos
_P = {}


def _abre(caminho):
    _P["audio"] = mapear(caminho)
    # Prioridade abaixo do normal: 8 processos a 100% não travam a máquina nem atrasam o Whisper.
    # Medido em 07/12: não muda o tempo da separação (38 a 44 s nos dois casos, trecho de 10 min).
    # ATAS_DIAR_PRIORIDADE=normal desliga, para medir de novo.
    if (os.environ.get("ATAS_DIAR_PRIORIDADE") or "").strip().lower() == "normal":
        return
    try:
        import ctypes
        ctypes.windll.kernel32.SetPriorityClass(ctypes.windll.kernel32.GetCurrentProcess(), 0x00004000)
    except Exception:
        pass


def _pedaco(a, b):
    return np.asarray(_P["audio"][a:b]).astype(np.float32) / 32768.0


def _segmenta(inicios):
    if "seg" not in _P:
        _P["seg"] = Segmentador(1)
    W = _P["seg"].meta["window_size"]
    out = []
    for i in inicios:
        x = _pedaco(i, i + W)
        if x.shape[0] < W:
            x = np.concatenate((x, np.zeros(W - x.shape[0], dtype=np.float32)))
        out.append(_P["seg"].janela(x))
    return np.stack(out).astype(np.uint8)


def _vetoriza(lote):
    if "vz" not in _P:
        _P["vz"] = Vetorizador(1)
    n, out = _P["audio"].shape[0], []
    for lista in lote:
        a0, b0 = lista[0][0], min(max(b for _, b in lista), n)
        out.append(_P["vz"].vetor(_pedaco(a0, b0), [(a - a0, min(b, n) - a0) for a, b in lista]))
    return out


def limite_do_arquivo(caminho, teto):
    """Devolve a função que diz quantos processos podem trabalhar AGORA: o número escrito em
    `caminho`, entre 1 e `teto`; sem arquivo ou com outra coisa escrita, o teto. É relido a cada
    tarefa, então dá para aliviar o PC (ou soltar de novo) no meio da separação: a janela escreve o
    número quando o Pedro liga o modo leve (07/12/2026: 8 processos deixaram o PC travado)."""
    p = pathlib.Path(caminho)

    def ler():
        try:
            v = int(p.read_text(encoding="ascii").strip())
        except (OSError, ValueError):
            return teto
        return max(1, min(v, teto))
    return ler


def _em_ordem(pool, funcao, itens, limite, visto=None):
    """O mesmo que pool.map (resultados na ordem dos itens), com no máximo limite() tarefas no ar.
    Processo sem tarefa fica dormindo, então o limite é quantos núcleos a separação ocupa. `visto`
    (lista) recebe cada valor de limite() usado, para a saída dizer se rodou aliviada."""
    from concurrent.futures import FIRST_COMPLETED, wait
    res, no_ar, prox = [None] * len(itens), {}, 0
    while prox < len(itens) or no_ar:
        teto = max(1, int(limite()))
        if visto is not None:
            visto.append(teto)
        while prox < len(itens) and len(no_ar) < teto:
            no_ar[pool.submit(funcao, itens[prox])] = prox
            prox += 1
        # o prazo só serve para reler o limite quando ele SOBE no meio de tarefas longas
        prontos, _ = wait(no_ar, timeout=2.0, return_when=FIRST_COMPLETED)
        for f in prontos:
            res[no_ar.pop(f)] = f.result()
    return res


def preparar(caminho, processos, limite=None):
    """A parte cara, uma vez só: segmentação e vetores de voz, repartidos entre `processos`.
    `limite` (função sem argumentos, ver limite_do_arquivo) diz a cada tarefa quantos deles podem
    trabalhar; sem ela, todos. O resultado não depende disso: só o tempo.
    Devolve None quando o áudio não serve para este caminho (formato diferente, ou curto demais:
    até uma janela a biblioteca tem um caso especial) e quem chama usa a biblioteca."""
    from concurrent.futures import ProcessPoolExecutor
    audio = mapear(caminho)
    if audio is None:
        return None
    n = int(audio.shape[0])
    del audio
    meta = Segmentador(1).meta
    if meta["sample_rate"] != 16000 or n <= meta["window_size"]:
        return None
    inis = janelas(n, meta)
    tempos, t0 = {}, time.time()
    lotes = [inis[i:i + LOTE_JANELAS] for i in range(0, len(inis), LOTE_JANELAS)]
    processos = max(1, min(int(processos), len(lotes), 60))
    visto = []

    def cabe():
        return processos if limite is None else max(1, min(int(limite()), processos))
    with ProcessPoolExecutor(processos, initializer=_abre, initargs=(str(caminho),)) as pool:
        rot = [r.astype(np.int32) for bloco in _em_ordem(pool, _segmenta, lotes, cabe, visto) for r in bloco]
        tempos["segmentacao"] = round(time.time() - t0, 1)
        t0 = time.time()
        pq = falantes_por_quadro(rot, meta)
        pares, trechos = trechos_por_falante(rot, meta)
        lv = [trechos[i:i + LOTE_VETORES] for i in range(0, len(trechos), LOTE_VETORES)]
        vets = [v for bloco in _em_ordem(pool, _vetoriza, lv, cabe, visto) for v in bloco]
        tempos["vetores"] = round(time.time() - t0, 1)
    bons = [i for i, v in enumerate(vets) if v is not None]
    return {"n": n, "meta": meta, "rot": rot, "pq": pq, "pares": [pares[i] for i in bons],
            "M": np.stack([vets[i] for i in bons]) if bons else np.zeros((0, 1), dtype=np.float32),
            "tempos": tempos, "janelas": len(inis), "processos": processos,
            "processos_minimo": min(visto) if visto else processos}


def turnos(prep, num_clusters=-1, threshold=0.5, min_on=0.3, min_off=0.5):
    """Os turnos para um corte do agrupamento: −1 corta pelo limiar; n >= 1 crava n grupos."""
    if prep["M"].shape[0] == 0:
        return []
    g = [0] if prep["M"].shape[0] == 1 else agrupar(prep["M"], num_clusters, threshold)
    return montar(prep["rot"], prep["pares"], g, prep["pq"], prep["n"], prep["meta"], min_on, min_off)

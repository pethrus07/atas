# -*- coding: utf-8 -*-
"""
Atas ao vivo (R9) — MVP: transcrição incremental num arquivo que o Claude lê.

Enquanto grava, a cada `ao_vivo_janela_s` segundos esta thread pega o áudio NOVO
dos dois PCM (que já estão sendo escritos no disco pelo gravador), transcreve com
um modelo pequeno e acrescenta as falas em `ao-vivo.md` na pasta da sessão:

    [12:34] Você: …
    [12:41] Participante: …

É o "workaround que já existia" da nota atas-ao-vivo do Sinapse: o Pedro
conversava com o Claude no chat durante a reunião. Agora o Claude tem o que está
sendo dito — `python atas.py ao-vivo` devolve o caminho do arquivo.

Custo: só roda na GPU. Na CPU a transcrição disputaria processador com a própria
chamada, então sem GPU fica desligado e a tela diz por quê. Nada disso substitui a
transcrição final, que é feita de novo, inteira, com o modelo grande e diarização.
"""
import re
import threading
import time

import numpy as np

SR = 16000
_GPU = {}


def gpu_disponivel():
    """Há placa CUDA? (~0,5 s na primeira vez, por causa do import; depois vem do cache). É o que
    decide se a janela oferece o intervencionista: sem GPU o ao vivo não roda (§12)."""
    if "v" not in _GPU:
        try:
            import ctranslate2
            _GPU["v"] = ctranslate2.get_cuda_device_count() > 0
        except Exception:
            _GPU["v"] = False
    return _GPU["v"]


# ── corte por pausa (09/12/2026, modo entrevista) ───────────────────────────
# A janela fixa de 30 s serve para o Claude acompanhar a reunião, mas põe até 30 s entre a pergunta e o
# texto dela. No modo "pausa" cada canal é cortado quando a pessoa PARA de falar: a fala sai inteira,
# ~1 s depois do fim, uma linha por fala.
PAUSA_S = 0.55          # silêncio que fecha uma fala
FALA_MAX_S = 12.0       # fala sem pausa: corta na maior brecha (ou seco, se não houver)
PASSO_S = 0.15          # de quanto em quanto tempo os canais são olhados
FALA_CURTA_S = 3.0      # até aqui a fala é "curta": vale o corte por confiança abaixo
LOGPROB_MIN = -1.0      # fala curta com logprob médio abaixo disso é ruído que o modelo completou
_INVENTADO = {"e mail", "e mails", "legendas pela comunidade amara org", "obrigado por assistir"}
_BORDA = int(0.15 * SR)  # folga antes e depois da fala, para não comer o começo da palavra


def vad_padrao():
    """O detector de fala do faster-whisper (Silero), já com os parâmetros do corte por pausa:
    áudio float32 16 kHz → [{start, end}] em amostras."""
    from faster_whisper.vad import VadOptions, get_speech_timestamps
    op = VadOptions(min_silence_duration_ms=200, speech_pad_ms=60)
    return lambda x: get_speech_timestamps(x, op)


def cortar_por_pausa(n, falas, pausa_s=PAUSA_S, max_s=FALA_MAX_S, final=False):
    """Decide o que fazer com um trecho pendente de `n` amostras cujos pedaços de fala são `falas`
    ([{start, end}], em amostras). Devolve (consumir, trecho, falando):
      consumir  quantas amostras do começo saem do pendente;
      trecho    (a, b) a transcrever, ou None (só silêncio descartado, ou ainda não é hora);
      falando   a pessoa ainda está no meio da fala (o que sobrou no pendente tem voz)."""
    if not falas:
        if final:
            return n, None, False
        guardar = int(0.3 * SR)                 # um resto de silêncio fica: a próxima fala pode começar nele
        return (n - guardar if n > SR else 0), None, False
    a = max(0, falas[0]["start"] - _BORDA)
    fim = falas[-1]["end"]
    if final or n - fim >= pausa_s * SR:
        b = min(n, fim + _BORDA)
        return b, (a, b), False
    if fim - falas[0]["start"] >= max_s * SR:
        brechas = [(g["start"] - f["end"], (f["end"] + g["start"]) // 2) for f, g in zip(falas, falas[1:])
                   if f["end"] - falas[0]["start"] >= 3 * SR]
        if brechas and max(brechas)[0] >= 0.15 * SR:
            b = max(brechas)[1]
            return b, (a, b), True
        return n, (a, n), True
    if a > SR:                                   # silêncio comprido antes da fala: não precisa ficar no pendente
        return a, None, True
    return 0, None, True


class AoVivo(threading.Thread):
    def __init__(self, sessao, cfg, log=print, modo=None, modelo=None, idioma=None, hotwords=None, vad=None):
        super().__init__(daemon=True, name="ao-vivo")
        self.s = sessao
        self.cfg = cfg
        self.log = log
        self.janela = int(cfg.get("ao_vivo_janela_s", 30))
        self.offsets = {"mic": 0, "loop": 0}   # em amostras
        self._parar = threading.Event()
        self.modelo = None
        self.erro = None
        self.falas = 0
        self._marcas = []                       # instantes (s) do Ctrl+Alt+M ainda não escritos
        self._trava = threading.Lock()
        # modo "pausa" (entrevista): corte quando a pessoa para de falar, em vez da janela de 30 s
        self.modo = modo or cfg.get("ao_vivo_modo") or "janela"
        self.modelo_nome = modelo or cfg.get("ao_vivo_modelo") or "small"
        self.idioma = idioma or "pt"
        self.hotwords = list(hotwords or [])
        self.vad = vad
        self.modelo_mic = None
        self.pronto = threading.Event()         # o modelo carregou (ou falhou: ver .erro)
        self.linhas = []                        # modo pausa: {t, fim, fim_em, rotulo, texto, escrito_em, transcrever_s}
        self.falando = {"mic": False, "loop": False}
        self._fim_fala = {"mic": 0, "loop": 0}  # amostra em que a última fala de cada canal terminou

    def marcar(self, t):
        """Marca de momento (Ctrl+Alt+M, 22/10/2026): vira `[mm:ss] ★ MARCA` no ao-vivo.md, no PONTO
        CERTO — junto do lote em que o áudio daquele instante foi transcrito, ordenada com as falas.
        Escrever na hora poria a marca antes de falas que a precederam (o áudio delas ainda não foi
        transcrito). Chamado da thread do Tk."""
        with self._trava:
            self._marcas.append(float(t))

    def _marcas_ate(self, coberto):
        with self._trava:
            prontas = [t for t in self._marcas if t <= coberto]
            self._marcas = [t for t in self._marcas if t > coberto]
        return prontas

    def parar(self):
        self._parar.set()

    def _novo(self, nome, pcm, ate_amostra):
        if not pcm.exists():
            return None, 0
        ini = self.offsets[nome]
        n = min(pcm.stat().st_size // 2, ate_amostra) - ini
        if n < SR * 2:
            return None, ini
        with open(pcm, "rb") as f:
            f.seek(ini * 2)
            raw = f.read(n * 2)
        self.offsets[nome] = ini + len(raw) // 2
        return np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0, ini

    def _ciclo(self, final=False):
        import ata as _ata
        # não lê o último 1 s, que pode estar sendo escrito (exceto no fechamento)
        limite = 10 ** 12 if final else None
        linhas = []
        for nome, pcm, rotulo in (("mic", self.s.mic_pcm, "Você"),
                                  ("loop", self.s.loop_pcm, "Participante")):
            if not pcm.exists():
                continue
            ate = limite or max(0, pcm.stat().st_size // 2 - SR)
            x, ini = self._novo(nome, pcm, ate)
            if x is None:
                continue
            segs, _ = self.modelo.transcribe(x, language="pt", vad_filter=True, beam_size=1,
                                             condition_on_previous_text=False)
            for sg in segs:
                t = sg.text.strip()
                if t:
                    linhas.append((ini / SR + sg.start, rotulo, t))
        # as marcas cujo instante os canais já cobriram entram neste lote, na ordem do tempo
        canais = [n for n, pcm in (("mic", self.s.mic_pcm), ("loop", self.s.loop_pcm)) if pcm.exists()]
        coberto = float("inf") if final else (min(self.offsets[n] for n in canais) / SR if canais else 0.0)
        marcas = [(t0, "★", None) for t0 in self._marcas_ate(coberto)]
        if linhas or marcas:
            n_falas = len(linhas)
            linhas = sorted(linhas + marcas, key=lambda x: (x[0], x[1] != "★"))
            with open(self.s.caminho("ao-vivo.md"), "a", encoding="utf-8") as f:
                for t0, rot, txt in linhas:
                    if rot == "★":
                        f.write(f"[{_ata.fmt_t(t0)}] ★ MARCA\n")
                    else:
                        f.write(f"[{_ata.fmt_t(t0)}] {rot}: {txt}\n")
            self.falas += n_falas

    # ── modo pausa ───────────────────────────────────────────────────────────
    def linhas_desde(self, n):
        """As falas escritas a partir da n-ésima (modo pausa). Quem lê guarda o próprio contador."""
        with self._trava:
            return list(self.linhas[n:])

    def silencio_s(self, nome="loop"):
        """Há quantos segundos (de áudio) o canal está calado: do fim da última fala até o fim do
        arquivo. 0 enquanto a pessoa fala."""
        pcm = self.s.loop_pcm if nome == "loop" else self.s.mic_pcm
        if self.falando.get(nome) or not pcm.exists():
            return 0.0
        return max(0.0, (pcm.stat().st_size // 2 - self._fim_fala[nome]) / SR)

    def _transcrever_fala(self, modelo, x):
        """Uma fala curta → texto. Sem a escada de temperaturas (cada degrau é uma passada a mais na GPU)
        e sem o trecho que o modelo inventou em cima de ruído: no ensaio de 09/12 o turbo devolveu
        "10, 12, 12, 12, 13, 13…" para 2,5 s de barulho, e isso tem taxa de compressão alta."""
        kw = {"hotwords": ", ".join(self.hotwords)} if self.hotwords else {}
        segs, _ = modelo.transcribe(x, language=self.idioma, vad_filter=True, beam_size=1, temperature=0.0,
                                    condition_on_previous_text=False, **kw)
        # fala curta com confiança baixa é estalo ou "uhum" que o modelo completou com uma palavra: na
        # entrevista de 09/12 o canal da chamada ganhou 14 linhas "e-mail." e o microfone "S3RDRISE",
        # "Toothpaste", "IAM". Medido nos mesmos trechos: os inventados ficam entre -1,06 e -1,81 de
        # logprob médio e a fala curta de verdade ("Tu fez", "de runtime de", "Isso aí") entre -0,42 e -0,68
        curta = len(x) <= FALA_CURTA_S * SR
        partes = []
        for sg in segs:
            t = sg.text.strip()
            if not t or (getattr(sg, "compression_ratio", 0) or 0) > 2.2:
                continue
            if curta and (getattr(sg, "avg_logprob", 0) or 0) < LOGPROB_MIN:
                continue
            partes.append(t)
        texto = " ".join(partes)
        if curta and re.sub(r"[^a-z]+", " ", texto.lower()).strip() in _INVENTADO:
            return ""
        return texto

    def _ciclo_pausa(self, final=False):
        import ata as _ata
        escritas = []
        # a chamada primeiro: é a pergunta do outro lado que tem pressa
        for nome, pcm, rotulo in (("loop", self.s.loop_pcm, "Participante"), ("mic", self.s.mic_pcm, "Você")):
            if not pcm.exists():
                continue
            ini = self.offsets[nome]
            fim_arq = pcm.stat().st_size // 2
            n = min(fim_arq - ini, 30 * SR)
            if n < int(0.3 * SR) and not final:
                continue
            if n <= 0:
                continue
            with open(pcm, "rb") as f:
                f.seek(ini * 2)
                raw = f.read(n * 2)
            x = np.frombuffer(raw[:len(raw) // 2 * 2], dtype="<i2").astype(np.float32) / 32768.0
            agora = time.time()
            consumir, trecho, falando = cortar_por_pausa(len(x), self.vad(x), final=final)
            self.falando[nome] = falando
            self.offsets[nome] = ini + consumir
            if trecho is None:
                continue
            a, b = trecho
            self._fim_fala[nome] = ini + b
            t0 = time.time()
            # o seu lado vai no modelo pequeno quando há um (só serve de contexto): a GPU fica livre
            # mais cedo para a fala do outro lado, que é a que tem pressa
            modelo = self.modelo_mic if nome == "mic" and self.modelo_mic is not None else self.modelo
            texto = self._transcrever_fala(modelo, x[a:b])
            if not texto:
                continue
            escritas.append({"t": (ini + a) / SR, "fim": (ini + b) / SR, "rotulo": rotulo, "texto": texto,
                             # relógio em que aquele fim de fala aconteceu: mede o atraso de verdade
                             "fim_em": agora - (ini + len(x) - (ini + b)) / SR,
                             "transcrever_s": round(time.time() - t0, 2)})
        canais = [n for n, pcm in (("mic", self.s.mic_pcm), ("loop", self.s.loop_pcm)) if pcm.exists()]
        coberto = float("inf") if final else (min(self.offsets[n] for n in canais) / SR if canais else 0.0)
        marcas = self._marcas_ate(coberto)
        if not escritas and not marcas:
            return
        ordem = sorted([(ln["t"], 1, ln) for ln in escritas] + [(t0, 0, None) for t0 in marcas],
                       key=lambda z: z[:2])
        with open(self.s.caminho("ao-vivo.md"), "a", encoding="utf-8") as f:
            for t0, _, ln in ordem:
                f.write(f"[{_ata.fmt_t(t0)}] ★ MARCA\n" if ln is None
                        else f"[{_ata.fmt_t(t0)}] {ln['rotulo']}: {ln['texto']}\n")
        agora = time.time()
        with self._trava:
            for ln in escritas:
                ln["escrito_em"] = agora
                self.linhas.append(ln)
        self.falas += len(escritas)

    def run(self):
        import transcribe
        try:
            self.modelo, info = transcribe.carregar_modelo(self.modelo_nome, "cuda", log=lambda *_: None)
            if self.modo == "pausa":
                if self.modelo_nome != "small":
                    self.modelo_mic, _ = transcribe.carregar_modelo("small", "cuda", log=lambda *_: None)
                if self.vad is None:
                    self.vad = vad_padrao()
                    self.vad(np.zeros(SR, dtype=np.float32))    # o primeiro uso carrega o detector
        except Exception as e:
            self.erro = f"ao vivo desligado: sem GPU ({e})"[:300]
            self.s.avisar(self.erro)
            self.pronto.set()
            return
        self.pronto.set()
        cab = self.s.caminho("ao-vivo.md")
        if not cab.exists():
            cab.write_text(f"# Ao vivo — {self.s.m.get('titulo')}\n\n"
                           "_Transcrição preliminar, sem separação de participantes. A ata "
                           "final é refeita do zero ao terminar._\n\n", encoding="utf-8")
        pausa = self.modo == "pausa"
        ciclo, espera = (self._ciclo_pausa, PASSO_S) if pausa else (self._ciclo, self.janela)
        while not self._parar.wait(espera):
            try:
                ciclo()
            except Exception as e:
                self.erro = f"{type(e).__name__}: {e}"[:300]
                time.sleep(1.0 if pausa else self.janela)
        try:
            ciclo(final=True)
        except Exception:
            pass


# ── ritmo ao vivo do treino (22/10/2026, MELHORIAS 19) ─────────────────────
RITMO_JANELA_S = 20.0
RITMO_PASSO_S = 5.0
RITMO_MIN_PALAVRAS = 8


def ritmo_da_janela(palavras, min_palavras=RITMO_MIN_PALAVRAS, min_span_s=8.0):
    """Sílabas por segundo das palavras [{w, start, end}] de uma janela: a mesma conta do ritmo do treino
    (da 1ª à última palavra, contando as pausas). None se houver pouca fala para dizer algo."""
    import analise_fala as af
    ws = [p for p in palavras if str(p["w"]).strip()]
    if len(ws) < min_palavras:
        return None
    span = ws[-1]["end"] - ws[0]["start"]
    if span < min_span_s:
        return None
    return round(af.silabas(" ".join(p["w"] for p in ws)) / span, 2)


class RitmoAoVivo(threading.Thread):
    """Na tela "Treinando": a cada RITMO_PASSO_S, transcreve os últimos RITMO_JANELA_S do mic.pcm com o
    `small` na GPU (beam 1, com o tempo de cada palavra) e entrega {silabas_s, palavras}. Só com GPU: na
    CPU disputaria o processador com a gravação. É indicador, não medida: o número do resultado é o do
    turbo no áudio inteiro."""

    def __init__(self, treino, cfg, entregar, modelo=None):
        super().__init__(daemon=True, name="ritmo-ao-vivo")
        self.t = treino
        self.cfg = cfg
        self.entregar = entregar
        self.modelo = modelo
        self._parar = threading.Event()
        self.erro = None

    def parar(self):
        self._parar.set()

    def passo(self):
        pcm = self.t.mic_pcm
        if not pcm.exists():
            return None
        n = pcm.stat().st_size // 2
        ate = max(0, n - SR // 4)                       # o último 1/4 s pode estar sendo escrito
        ini = max(0, ate - int(RITMO_JANELA_S * SR))
        if ate - ini < SR * 8:
            return None
        with open(pcm, "rb") as f:
            f.seek(ini * 2)
            x = np.frombuffer(f.read((ate - ini) * 2), dtype="<i2").astype(np.float32) / 32768.0
        segs, _ = self.modelo.transcribe(x, language=self.cfg.get("idioma", "pt"), vad_filter=True, beam_size=1,
                                         word_timestamps=True, condition_on_previous_text=False)
        palavras = [{"w": w.word, "start": w.start, "end": w.end} for s in segs for w in (s.words or [])]
        r = ritmo_da_janela(palavras)
        if r is None:
            return None
        out = {"silabas_s": r, "palavras": len(palavras)}
        self.entregar(out)
        return out

    def run(self):
        if self.modelo is None:
            import transcribe
            try:
                self.modelo, _ = transcribe.carregar_modelo("small", "cuda", log=lambda *_: None)
            except Exception as e:
                self.erro = f"ritmo ao vivo desligado: sem GPU ({e})"[:200]
                return
        while not self._parar.wait(RITMO_PASSO_S):
            try:
                self.passo()
            except Exception as e:
                self.erro = f"{type(e).__name__}: {e}"[:200]

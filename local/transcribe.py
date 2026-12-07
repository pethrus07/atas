# -*- coding: utf-8 -*-
"""
Transcrição offline com faster-whisper + separação dos participantes remotos.

Duas passadas independentes:
  - mic   -> segmentos rotulados "Você"
  - loop  -> segmentos rotulados "Participante" (depois "Participante N" pela diarização)

Junta tudo e ordena por tempo. vad_filter=True corta o silêncio (enquanto um lado
fala, o outro canal fica mudo), o que acelera e evita "alucinação" no silêncio.

v2 (30/09/2026):
  - **GPU quando existe.** A RTX 3050 Ti (4 GB) nunca tinha sido usada: faltavam as
    DLLs do cuBLAS 12 e do cuDNN 9, que agora vêm dos pacotes pip `nvidia-*-cu12`
    dentro do venv. `_preparar_cuda()` põe essas pastas no caminho de DLLs antes do
    ctranslate2 carregar. Se a GPU falhar por qualquer motivo, cai para CPU/int8 e
    registra o motivo — nunca perde a transcrição por causa dela.
  - **Vocabulário do contexto** (`vocabulario.json` + participantes + projeto) vai
    como `hotwords`, que o faster-whisper repete em toda janela de 30 s (o
    `initial_prompt` só vale no começo do áudio).
  - **Número de participantes informado** crava a diarização; 1 remoto dispensa-a.

Daily da Parresia (19/10/2026, ARQUITETURA §21): NUNCA o atalho "1 remoto = todo o loopback é ele"
(foi o que pôs 34 min de 7 pessoas no Mauro em 09/10); sem participantes (ou com 1), limiar + teto
com os parâmetros próprios `daily_diar`; a equipe (`daily_equipe`) entra no vocabulário.
"""
import json
import os
import pathlib
import site
import subprocess
import sys
import tempfile
import time

_BASE = pathlib.Path(__file__).parent
_DIAR_PY = pathlib.Path(r"C:\Users\olive\.venvs\diar\Scripts\python.exe")
_DIAR_SCRIPT = _BASE / "diarize.py"
# O vocabulário real (nomes de pessoas, clientes e produtos) fica fora do git, em
# vocabulario.local.json. O vocabulario.json versionado é só um exemplo do formato.
_VOCAB_LOCAL = _BASE / "vocabulario.local.json"
_VOCAB = _VOCAB_LOCAL if _VOCAB_LOCAL.exists() else _BASE / "vocabulario.json"

_MODELOS = {}
_CUDA_PRONTO = False

# Modelo por dispositivo quando o config diz "auto". Medido em 30/09/2026 — ver
# docs/ARQUITETURA.md §6 (tempo por minuto de áudio em cada combinação).
MODELO_AUTO = {"cuda": "large-v3-turbo", "cpu": "small"}


def _preparar_cuda():
    """Acrescenta as pastas bin/ dos pacotes nvidia-* ao caminho de DLLs."""
    global _CUDA_PRONTO
    if _CUDA_PRONTO:
        return
    pastas = []
    for sp in site.getsitepackages() + [site.getusersitepackages()]:
        nv = pathlib.Path(sp) / "nvidia"
        if nv.is_dir():
            pastas += [str(b) for b in nv.glob("*/bin") if b.is_dir()]
    for b in pastas:
        try:
            os.add_dll_directory(b)
        except (OSError, AttributeError):
            pass
    if pastas:
        os.environ["PATH"] = os.pathsep.join(pastas) + os.pathsep + os.environ.get("PATH", "")
    _CUDA_PRONTO = True


def carregar_modelo(tamanho="auto", dispositivo="auto", log=print):
    """Devolve (modelo, info). Tenta GPU e cai para CPU sem levantar."""
    import numpy as np
    from faster_whisper import WhisperModel

    tentativas = []
    if dispositivo in ("auto", "cuda"):
        tentativas.append(("cuda", "float16"))
    if dispositivo in ("auto", "cpu"):
        tentativas.append(("cpu", "int8"))
    motivo_gpu = None
    for dev, ct in tentativas:
        nome = MODELO_AUTO[dev] if tamanho in (None, "", "auto") else tamanho
        chave = (nome, dev, ct)
        if chave in _MODELOS:
            return _MODELOS[chave], {"modelo": nome, "dispositivo": dev, "precisao": ct}
        try:
            if dev == "cuda":
                _preparar_cuda()
            m = WhisperModel(nome, device=dev, compute_type=ct)
            # aquecimento: é aqui que a falta de cuBLAS/cuDNN aparece, não no construtor
            list(m.transcribe(np.zeros(16000, dtype=np.float32), language="pt")[0])
            _MODELOS[chave] = m
            info = {"modelo": nome, "dispositivo": dev, "precisao": ct}
            if motivo_gpu:
                info["gpu_indisponivel"] = motivo_gpu
            return m, info
        except Exception as e:
            if dev == "cuda":
                motivo_gpu = f"{type(e).__name__}: {e}"[:300]
                log(f"  (GPU indisponível, usando CPU: {motivo_gpu})")
            else:
                raise
    raise RuntimeError("nenhum dispositivo de transcrição disponível")


def vocabulario(tipo=None, projeto=None, participantes=None, meu_nome=None, caminho=_VOCAB, equipe=None):
    """Termos que o Whisper deve reconhecer nesta reunião (nomes, produtos, siglas). `equipe` (a
    daily) vem primeiro: são os nomes da rodada, e o limite de 40 termos não pode cortá-los."""
    termos = list(equipe or [])
    try:
        v = json.loads(pathlib.Path(caminho).read_text(encoding="utf-8"))
    except Exception:
        v = {}
    termos += v.get("sempre", [])
    if tipo:
        termos += v.get(tipo, [])
    if projeto:
        termos += (v.get("projetos") or {}).get(projeto, [])
    termos += list(participantes or [])
    if meu_nome:
        termos.append(meu_nome)
    vistos, out = set(), []
    for t in termos:
        t = str(t).strip()
        if t and t.lower() not in vistos:
            vistos.add(t.lower())
            out.append(t)
    return out[:40]


PAUSA_CORTE_S = 0.6          # pausa entre palavras que abre trecho novo


def _recortar(palavras, falante):
    """Palavras com tempo → trechos, cortando em pausa >= PAUSA_CORTE_S ou fim de frase.

    Existe porque o large-v3-turbo, quando recebe vocabulário (hotwords), para de emitir
    os tokens de tempo intermediários e devolve UM trecho para 30 s de fala (medido em
    30/09/2026: 4 falas → 1 trecho, mesmas 52 palavras). Um trecho de 36 s começando em
    0 s bagunça a intercalação com o outro canal e o timestamp de toda citação da ata.
    Recortando pelas palavras, a granularidade deixa de depender do modelo."""
    out, atual = [], []

    def fechar():
        if atual:
            txt = "".join(w.word for w in atual).strip()
            if txt:
                out.append({"speaker": falante, "start": round(float(atual[0].start), 2),
                            "end": round(float(atual[-1].end), 2), "text": txt})
    for w in palavras:
        if atual and (w.start - atual[-1].end >= PAUSA_CORTE_S or
                      (atual[-1].word.strip()[-1:] in ".?!" and w.start - atual[0].start >= 2.0)):
            fechar()
            atual = []
        atual.append(w)
    fechar()
    return out


_SR = 16000
PICADO_MAIUSC = 0.7          # fala com mais de 70% das palavras em maiúscula = "Palavra Por Palavra"
PICADO_MIN_PALAVRAS = 8
PICADO_JUNTAR_S = 60.0       # regiões a menos disso viram uma só


def _maiusculas(texto):
    """(palavras fora do começo de frase, quantas começam com maiúscula)."""
    import re
    total = caps = 0
    for frase in re.split(r"(?<=[.?!])\s+", texto):
        ws = re.findall(r"[A-Za-zÀ-ÿ]+", frase)[1:]
        total += len(ws)
        caps += sum(1 for w in ws if w[0].isupper())
    return total, caps


PICADO_JANELA_S = 300.0      # o modo "legenda" mais brando: numa janela de 5 min com ≥ 60 palavras,
PICADO_JANELA_MAIUSC = 0.30  # mais de 30% em maiúscula (medido em 05/10: modo 31–49%; normal 1–16%)
PICADO_JANELA_MIN = 60


def regioes_picadas(segs, juntar_ate_s=2.0):
    """Regiões [(ini, fim)] em que o Whisper devolveu "Palavra Por Palavra" (MELHORIAS 10), juntando os
    trechos como a ata junta (pausa < 2 s) e contando as palavras em maiúscula fora do começo de frase:
      - a fala com ≥ 8 palavras e > 70% em maiúscula (a forma extrema: "Ele Ter Um Site Já Que…");
      - a janela de 5 min com ≥ 60 palavras e > 30% em maiúscula (o modo "legenda", em que cada pedaço de
        2–3 palavras vem com maiúscula: na reunião de 05/10, 31–49% por janela; transcrição normal, 1–16%).
    Regiões a menos de 60 s uma da outra viram uma só."""
    falas = []
    for s in sorted(segs, key=lambda x: x["start"]):
        if falas and s["start"] - falas[-1]["end"] <= juntar_ate_s:
            falas[-1]["end"] = s["end"]
            falas[-1]["text"] += " " + s["text"]
        else:
            falas.append({"start": s["start"], "end": s["end"], "text": s["text"]})
    achadas, janelas = [], {}
    for f in falas:
        total, caps = _maiusculas(f["text"])
        f["total"], f["caps"] = total, caps
        if total >= PICADO_MIN_PALAVRAS and caps / total > PICADO_MAIUSC:
            achadas.append([f["start"], f["end"]])
        janelas.setdefault(int(f["start"] // PICADO_JANELA_S), []).append(f)
    for _, fs in sorted(janelas.items()):
        total, caps = sum(f["total"] for f in fs), sum(f["caps"] for f in fs)
        if total >= PICADO_JANELA_MIN and caps / total > PICADO_JANELA_MAIUSC:
            achadas.append([fs[0]["start"], fs[-1]["end"]])
    regioes = []
    for a, b in sorted(achadas):
        if regioes and a - regioes[-1][1] <= PICADO_JUNTAR_S:
            regioes[-1][1] = max(regioes[-1][1], b)
        else:
            regioes.append([a, b])
    return [tuple(r) for r in regioes]


def _transcrever(modelo, audio, falante, hotwords, idioma, condicionar):
    kw = dict(language=idioma, vad_filter=True, beam_size=5, word_timestamps=True,
              condition_on_previous_text=condicionar)
    if hotwords:
        kw["hotwords"] = ", ".join(hotwords)
    segmentos, _info = modelo.transcribe(audio, **kw)
    out = []
    for s in segmentos:
        if s.words:
            out += _recortar(s.words, falante)
        elif s.text.strip():
            out.append({"speaker": falante, "start": round(s.start, 2),
                        "end": round(s.end, 2), "text": s.text.strip()})
    return out


def _passada(modelo, audio, falante, hotwords=None, idioma="pt", condicionar=False, relatorio=None):
    """Uma passada num canal. `condicionar` = condition_on_previous_text do Whisper: DESLIGADO desde
    22/10/2026 (MELHORIAS 10). Na reunião de 05/10 o canal da chamada entrou em "Palavra Por Palavra"
    aos ~38 min e não saiu mais até o fim (3h09): o texto anterior, já picado, vai de prompt para a janela
    seguinte e o defeito se arrasta. O mesmo trecho transcrito sozinho, com as mesmas hotwords, sai normal.
    Rede de segurança: região que ainda saia picada é refeita sozinha (sem o texto anterior e sem hotwords)
    e fica a melhor das duas; a que continuar picada sai com `baixa_confianca`. `relatorio` (lista)
    recebe o que foi achado e refeito."""
    out = _transcrever(modelo, audio, falante, hotwords, idioma, condicionar)
    for ini, fim in regioes_picadas(out):
        a, b = max(0, int((ini - 1.0) * _SR)), min(len(audio), int((fim + 1.0) * _SR))
        antes = [s for s in out if ini - 1.0 <= s["start"] <= fim + 1.0]
        novo = _transcrever(modelo, audio[a:b], falante, None, idioma, False)
        for s in novo:
            s["start"] = round(s["start"] + a / _SR, 2)
            s["end"] = round(s["end"] + a / _SR, 2)
        t0, c0 = _maiusculas(" ".join(s["text"] for s in antes))
        t1, c1 = _maiusculas(" ".join(s["text"] for s in novo))
        r0, r1 = (c0 / t0 if t0 else 1.0), (c1 / t1 if t1 else 1.0)
        trocou = bool(novo) and r1 < r0
        if trocou:
            out = [s for s in out if not (ini - 1.0 <= s["start"] <= fim + 1.0)] + novo
            out.sort(key=lambda s: s["start"])
        ficou = novo if trocou else antes
        ainda = min(r0, r1) > PICADO_MAIUSC
        if ainda:
            for s in ficou:
                s["baixa_confianca"] = True
        if relatorio is not None:
            relatorio.append({"falante": falante, "ini": round(ini, 1), "fim": round(fim, 1),
                              "maiusc_antes": round(r0, 2), "maiusc_depois": round(r1, 2),
                              "refeito": trocou, "baixa_confianca": ainda})
    return out


CONTROLE_DIAR = ".diar-processos"      # na pasta da sessão: quantos processos a separação pode usar agora
NUCLEOS_LEVE = 3


def modo_leve(sessao, cfg, ligado):
    """Liga ou desliga o modo leve da separação de vozes desta sessão, e vale NA HORA, mesmo com a
    separação já rodando (07/12/2026, pedido do Pedro: com 8 processos o PC ficou travado enquanto a
    ata saía; quando ele vai usar a máquina, a separação passa a ocupar `diar_nucleos_leve` núcleos e
    demora mais; o resultado é o mesmo). Sem o arquivo, a separação usa tudo (`diar_nucleos`)."""
    p = sessao.caminho(CONTROLE_DIAR)
    if ligado:
        p.write_text(str(max(1, int((cfg or {}).get("diar_nucleos_leve") or NUCLEOS_LEVE))), encoding="ascii")
    else:
        p.unlink(missing_ok=True)


def em_modo_leve(sessao):
    return sessao.caminho(CONTROLE_DIAR).exists()


def _modelo_voz_no_ambiente(cfg):
    """Leva `diar_modelo_voz` do config ao processo da separação (ATAS_DIAR_MODELO_VOZ). Config sem a
    chave, ou com ela vazia, tira a variável: vale o modelo padrão do diar_nucleo."""
    if cfg.get("diar_modelo_voz"):
        os.environ["ATAS_DIAR_MODELO_VOZ"] = str(cfg["diar_modelo_voz"])
    else:
        os.environ.pop("ATAS_DIAR_MODELO_VOZ", None)


def _diarizar(arquivo, threshold, num_speakers, max_falantes, diar_py=None, referencia=None,
              fatia_min=None, min_seg=None, controle=None):
    """Roda diarize.py no venv separado. Devolve o dict de saída, ou levanta com o motivo.
    `referencia`: wav com a voz do Pedro → a saída traz `similaridade` por grupo (áudio do celular).
    `fatia_min`/`min_seg`: o teto da daily; None = o da reunião normal (a linha de comando não muda).
    `controle`: o arquivo do modo leve (ver modo_leve), relido pela separação enquanto ela roda."""
    py = pathlib.Path(diar_py) if diar_py else _DIAR_PY
    if not py.exists():
        raise RuntimeError(f"venv da diarização não encontrado: {py}")
    cmd = [str(py), str(_DIAR_SCRIPT), str(arquivo), str(threshold), str(num_speakers),
           str(max_falantes)] + ([str(referencia)] if referencia else [])
    if fatia_min is not None or min_seg is not None:
        if not referencia:
            cmd.append("")                            # posição da referência vazia
        cmd += [str(fatia_min if fatia_min is not None else ""), str(min_seg if min_seg is not None else "")]
    env = {**os.environ, "ATAS_DIAR_CONTROLE": str(controle)} if controle else None
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=3600, env=env)
    for ln in reversed((r.stdout or "").splitlines()):
        ln = ln.strip()
        if ln.startswith("{"):
            return json.loads(ln)
        if ln.startswith("["):                       # formato antigo (lista de turnos)
            t = json.loads(ln)
            return {"turnos": t, "falantes": len({x["speaker"] for x in t}), "modo": "?"}
    raise RuntimeError(f"diarização sem saída (código {r.returncode}): "
                       f"{(r.stderr or '').strip()[-400:]}")


def _separar(fonte_loop, audio_loop, n, sessao, cfg):
    """Separa as vozes do canal da chamada. Devolve (resultado, (thr, mx, fmin, smin), segundos).
    Não depende da transcrição: pode rodar numa thread enquanto o Whisper usa a placa de vídeo.
    Áudio que não é .pcm (reunião antiga, já em Opus) passa por um .wav temporário."""
    import audio as _audio
    t0 = time.time()
    arq, tmp = fonte_loop, None
    try:
        if fonte_loop.suffix.lower() != ".pcm":
            tmp = pathlib.Path(tempfile.mkdtemp()) / "loop.wav"
            _audio.escrever_wav(tmp, audio_loop)
            arq = tmp
        thr, mx, fmin, smin = params_diar(sessao, cfg)
        res = _diarizar(arq, thr, n, mx, cfg.get("diar_python"), controle=sessao.caminho(CONTROLE_DIAR),
                        **_teto(fmin, smin))
        return res, (thr, mx, fmin, smin), round(time.time() - t0, 1)
    finally:
        if tmp and tmp.exists():
            try:
                tmp.unlink()
                tmp.parent.rmdir()
            except OSError:
                pass


def params_diar(sessao, cfg):
    """(threshold, max_falantes, fatia_min, min_seg) da diarização desta sessão. Na daily vêm de
    `daily_diar` (PALPITE até calibrar numa daily real); fora dela, fatia_min/min_seg = None (o teto
    de sempre, dentro do diarize.py)."""
    import config as _config
    from sessao import fora_da_medicao
    thr = cfg.get("diar_threshold", 0.5)
    if not fora_da_medicao(sessao):
        return thr, cfg.get("diar_max_falantes", 6), None, None
    d = {**_config.PADROES["daily_diar"], **(cfg.get("daily_diar") or {})}
    return (d.get("threshold", thr), d["max_falantes"], d["min_fatia"], d["min_segundos"])


def _teto(fatia_min, min_seg):
    """Os argumentos do teto só quando há teto próprio (daily): a chamada da reunião normal fica igual."""
    return {} if fatia_min is None and min_seg is None else {"fatia_min": fatia_min, "min_seg": min_seg}


def equipe_daily(sessao, cfg):
    """Os nomes da equipe (universo da rodada e vocabulário), só na daily."""
    import config as _config
    from sessao import fora_da_medicao
    if not fora_da_medicao(sessao):
        return []
    return list(cfg.get("daily_equipe") or _config.PADROES["daily_equipe"])


def rotular_participantes(segs_part, turnos, prefixo="Participante", ordem_out=None):
    """Reetiqueta 'Participante' -> 'Participante N' por sobreposição de tempo.

    Casa por TEMPO porque os dois lados são independentes: o Whisper corta por frase
    e o diarizador por troca de voz, então os limites nunca batem — o dono do trecho
    é quem mais o ocupa. Numera na ordem de aparição. Um locutor só → 'Participante'.
    Devolve o número de rótulos distintos aplicados. `prefixo` troca o 'Participante' (o áudio
    do celular usa 'Falante'); `ordem_out` (dict) recebe {grupo do diarizador: N}."""
    if not turnos or not segs_part:
        return 1 if segs_part else 0

    def dono(seg):
        best, bid = 0.0, None
        for t in turnos:
            ov = min(seg["end"], t["end"]) - max(seg["start"], t["start"])
            if ov > best:
                best, bid = ov, t["speaker"]
        if bid is None:
            c = (seg["start"] + seg["end"]) / 2
            bid = min(turnos, key=lambda t: abs((t["start"] + t["end"]) / 2 - c))["speaker"]
        return bid

    for s in segs_part:
        s["_spk"] = dono(s)
    ids = {s["_spk"] for s in segs_part if s["_spk"] is not None}
    if len(ids) <= 1:
        for s in segs_part:
            s.pop("_spk", None)
        return 1
    ordem = {}
    for s in sorted(segs_part, key=lambda x: x["start"]):
        b = s["_spk"]
        if b is not None and b not in ordem:
            ordem[b] = len(ordem) + 1
    for s in segs_part:
        b = s.pop("_spk", None)
        s["speaker"] = f"{prefixo} {ordem[b]}" if b in ordem else prefixo
    if ordem_out is not None:
        ordem_out.update(ordem)
    return len(ordem)


def transcrever_celular(sessao, cfg, log=print):
    """Reunião presencial importada do celular: um canal só com todo mundo (ver celular.py).
    Transcreve, separa as vozes com N = participantes informados + o Pedro, acha qual grupo é o
    Pedro (amostra de referência, depois tom) e rotula "Você" / "Participante N", a confirmar."""
    import audio as _audio
    import celular

    t_ini = time.time()
    modelo, info = carregar_modelo(cfg.get("model", "auto"), cfg.get("dispositivo", "auto"), log)
    log(f"  Modelo {info['modelo']} em {info['dispositivo'].upper()}")
    remotos = sessao.participantes_remotos()
    hot = vocabulario(sessao.tipo, sessao.m.get("projeto"), remotos, cfg.get("meu_nome"),
                      equipe=equipe_daily(sessao, cfg)) if cfg.get("vocabulario", True) else []
    info["vocabulario"] = len(hot)
    fonte = _audio.fonte_audio(sessao, "celular")
    x = _audio.ler_audio(fonte)
    log("  Transcrevendo o áudio do celular…")
    picados = []
    segs = _passada(modelo, x, "Falante", hot, cfg.get("idioma", "pt"),
                    bool(cfg.get("whisper_condicionar", False)), picados)
    info["picados"] = picados

    n = len(remotos) + 1 if remotos else -1
    ref = celular.referencia(cfg)
    if ref is None:
        try:
            ref = celular.criar_referencia(log=log)
        except Exception as e:
            log(f"    sem amostra da sua voz ({e}); vou tentar pelo tom")
    diar, sims, ordem = {"status": "pulada"}, {}, {}
    if segs and cfg.get("diarizar", True):
        _modelo_voz_no_ambiente(cfg)
        log("  Separando as vozes" + (f" ({n} pessoas, contando você)…" if n > 0 else "…"))
        tmp = pathlib.Path(tempfile.mkdtemp()) / "celular.wav"
        try:
            _audio.escrever_wav(tmp, x)
            thr, mx, fmin, smin = params_diar(sessao, cfg)
            res = _diarizar(tmp, thr, n, mx, cfg.get("diar_python"), referencia=ref,
                            controle=sessao.caminho(CONTROLE_DIAR), **_teto(fmin, smin))
            rot = rotular_participantes(segs, res.get("turnos"), prefixo="Falante", ordem_out=ordem)
            sims = {f"Falante {ordem[int(k)]}": v for k, v in (res.get("similaridade") or {}).items()
                    if int(k) in ordem}
            diar = {"status": "ok", "modo": res.get("modo"), "falantes": rot,
                    "grupos_brutos": res.get("brutos")}
            if res.get("modelo_voz"):
                diar["modelo_voz"] = res["modelo_voz"]
            if res.get("similaridade_erro"):
                diar["referencia_erro"] = res["similaridade_erro"]
        except Exception as e:
            diar = {"status": "falhou", "detalhe": f"{type(e).__name__}: {e}"[:500]}
            log(f"    ⚠ separação de vozes falhou — todas as falas ficam num rótulo só: {e}")
        finally:
            if tmp.exists():
                tmp.unlink()
            try:
                tmp.parent.rmdir()
            except OSError:
                pass

    rotulos = sorted({s["speaker"] for s in segs})
    escolha = celular.escolher_voce(sims) if len(rotulos) >= 2 else \
        {"rotulo": None, "metodo": "nenhum", "evidencia": "as vozes não foram separadas"}
    tons = {}
    if escolha["rotulo"] is None and len(rotulos) >= 2:
        tom_ref = celular.tom_de_referencia()
        if tom_ref:
            import analise_fala
            for r in rotulos:
                v = analise_fala.voz([dict(s, speaker="Você") for s in segs if s["speaker"] == r], fonte)
                if v:
                    tons[r] = v["tom_hz"]
            escolha = celular.escolher_voce(sims, tons, tom_ref)
            escolha["tom_referencia_hz"] = tom_ref
    mapa = celular.aplicar_rotulos(segs, escolha["rotulo"])
    cel = {**escolha, "rotulo": "Você" if escolha["rotulo"] else None, "grupo": escolha["rotulo"],
           "similaridades": {mapa.get(k, k): v for k, v in sims.items()},
           "tons_hz": {mapa.get(k, k): v for k, v in tons.items()},
           "referencia": str(ref) if ref else None, "voce_confirmado": False}
    sessao.m["celular"] = cel
    sessao.salvar()
    quem = ("você = " + escolha["rotulo"] + f" pela {'amostra de voz' if escolha['metodo'] == 'referencia' else 'altura da voz'}"
            " (a confirmar)") if escolha["rotulo"] else "não deu para saber qual é você (a confirmar no /ata)"
    if diar.get("status") == "ok":
        diar["detalhe"] = f"{diar['falantes']} voz(es) · {diar.get('modo')} · {quem}"
    log(f"    {quem}")
    info["diarizacao"] = diar
    info["celular"] = cel
    segs.sort(key=lambda s: s["start"])
    info["segundos_processamento"] = round(time.time() - t_ini, 1)
    info["trechos"] = len(segs)
    log(f"  {len(segs)} trechos transcritos em {info['segundos_processamento']:.0f}s.")
    return segs, info


def transcrever_sessao(sessao, cfg, log=print):
    """Transcreve os canais disponíveis da sessão. Devolve (segmentos, info)."""
    import audio as _audio

    if sessao.celular:                             # um canal só, todos juntos (14/10/2026)
        return transcrever_celular(sessao, cfg, log)

    t_ini = time.time()
    modelo, info = carregar_modelo(cfg.get("model", "auto"), cfg.get("dispositivo", "auto"), log)
    log(f"  Modelo {info['modelo']} em {info['dispositivo'].upper()}")
    hot = []
    if cfg.get("vocabulario", True):
        hot = vocabulario(sessao.tipo, sessao.m.get("projeto"), sessao.participantes_remotos(),
                          cfg.get("meu_nome"), equipe=equipe_daily(sessao, cfg))
    info["vocabulario"] = len(hot)

    fonte_mic = _audio.fonte_audio(sessao, "mic")
    fonte_loop = _audio.fonte_audio(sessao, "loop")
    segs_voce, segs_part = [], []
    condicionar = bool(cfg.get("whisper_condicionar", False))     # MELHORIAS 10: desligado desde 22/10
    picados = []
    info["picados"] = picados
    audio_loop = _audio.ler_audio(fonte_loop) if fonte_loop else None

    # ── quem é quem do lado de lá ──
    # A separação de vozes usa o processador e só precisa do áudio da chamada; a transcrição usa a
    # placa de vídeo. Uma não depende da outra, então a separação começa AGORA e roda junto com o
    # Whisper (07/12/2026: numa reunião de 62 min ela levava 20 min e só começava depois dos 3 min de
    # transcrição). `diar_em_paralelo: false` volta à ordem antiga.
    remotos = sessao.participantes_remotos()
    from sessao import fora_da_medicao
    daily = fora_da_medicao(sessao)
    # o atalho de 1 remoto NUNCA vale na daily: 1 nome digitado numa reunião de 7 pessoas é um
    # nome da lista, não a contagem (09/10/2026: 34 min de 7 pessoas atribuídos ao Mauro)
    um_so = len(remotos) == 1 and not daily
    vai_separar = bool(fonte_loop) and cfg.get("diarizar", True) and not um_so
    n = len(remotos) if len(remotos) >= 2 else -1
    if cfg.get("diar_nucleos"):
        os.environ["ATAS_DIAR_NUCLEOS"] = str(int(cfg["diar_nucleos"]))
    if cfg.get("diar_motor"):
        os.environ["ATAS_DIAR_MOTOR"] = str(cfg["diar_motor"])
    _modelo_voz_no_ambiente(cfg)
    rotulo ="  Separando participantes" + (f" ({n} informados)" if n > 0 else "")
    fila, tarefa = None, None
    if vai_separar and cfg.get("diar_em_paralelo", True):
        from concurrent.futures import ThreadPoolExecutor
        log(rotulo + ", junto com a transcrição…")
        fila = ThreadPoolExecutor(max_workers=1, thread_name_prefix="diar")
        tarefa = fila.submit(_separar, fonte_loop, audio_loop, n, sessao, cfg)

    if fonte_mic:
        log("  Transcrevendo você…")
        segs_voce = _passada(modelo, _audio.ler_audio(fonte_mic), "Você", hot,
                             cfg.get("idioma", "pt"), condicionar, picados)
    if fonte_loop:
        log("  Transcrevendo a chamada…")
        segs_part = _passada(modelo, audio_loop, "Participante", hot, cfg.get("idioma", "pt"),
                             condicionar, picados)
    info["segundos_transcricao"] = round(time.time() - t_ini, 1)

    diar = {"status": "pulada"}
    if segs_part and cfg.get("diarizar", True):
        if um_so:
            diar = {"status": "pulada", "motivo": "1 participante remoto informado",
                    "falantes": 1}
        else:
            try:
                if tarefa is None:
                    log(rotulo + "…")
                    res, (thr, mx, fmin, smin), seg_diar = _separar(fonte_loop, audio_loop, n, sessao, cfg)
                else:
                    if not tarefa.done():
                        log("  Transcrição pronta; esperando a separação de participantes terminar…")
                    res, (thr, mx, fmin, smin), seg_diar = tarefa.result()
                rot = rotular_participantes(segs_part, res.get("turnos"))
                diar = {"status": "ok", "modo": res.get("modo"), "falantes": rot,
                        "grupos_brutos": res.get("brutos"), "segundos": seg_diar,
                        "em_paralelo": tarefa is not None}
                if daily:
                    diar["parametros"] = {"threshold": thr, "max_falantes": mx, "min_fatia": fmin,
                                          "min_segundos": smin, "calibrado": False}
                # qual caminho rodou: 'nucleo' (uma passada, em processos) ou 'biblioteca' (a reserva,
                # uma passada inteira por corte). Os turnos são os mesmos; o tempo, não.
                if res.get("motor"):
                    diar["motor"] = res["motor"]
                if res.get("modelo_voz"):
                    diar["modelo_voz"] = res["modelo_voz"]
                # modo leve: a separação rodou com menos processos do que podia, pelo menos num trecho
                pr = res.get("motor_processos") or {}
                if pr:
                    diar["processos"] = pr
                    diar["leve"] = pr.get("minimo", 0) < pr.get("teto", 0)
                if res.get("motor_erro"):
                    diar["motor_erro"] = res["motor_erro"]
                    log(f"    ⚠ separação rápida indisponível, usei o caminho antigo, mais lento "
                        f"(o resultado é o mesmo): {res['motor_erro']}")
                log(f"    {rot} participante(s) remoto(s) ({res.get('modo')}; "
                    f"agrupamento bruto: {res.get('brutos')}; separação em {seg_diar:.0f}s"
                    + (f", motor {res['motor']}" if res.get("motor") else "")
                    + (", modo leve" if diar.get("leve") else "") + ")")
            except Exception as e:
                diar = {"status": "falhou", "detalhe": f"{type(e).__name__}: {e}"[:500]}
                log(f"    ⚠ diarização falhou — todos do outro lado ficam 'Participante': {e}")
    if fila is not None:
        fila.shutdown(wait=False)       # sem fala do outro lado: o resultado não é usado, não espera
    info["diarizacao"] = diar

    segs = segs_voce + segs_part
    segs.sort(key=lambda x: x["start"])
    info["segundos_processamento"] = round(time.time() - t_ini, 1)
    info["trechos"] = len(segs)
    log(f"  {len(segs)} trechos transcritos em {info['segundos_processamento']:.0f}s.")
    return segs, info


if __name__ == "__main__":
    # python transcribe.py <pasta-da-sessão>  → imprime os segmentos
    sys.path.insert(0, str(_BASE))
    from sessao import Sessao
    import config as _config
    s = Sessao.abrir(sys.argv[1])
    segs, info = transcrever_sessao(s, _config.carregar())
    print(json.dumps({"info": info, "segments": segs}, ensure_ascii=False, indent=2))

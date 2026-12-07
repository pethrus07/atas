# -*- coding: utf-8 -*-
"""Modo leve e previsão de tempo (07/12/2026, pedido do Pedro depois da primeira ata no motor novo:
"meu PC está falecendo" e "o contador de tempo sumiu").

Modo leve: a separação de vozes ocupa 8 núcleos; um clique na tela "Gerando a ata" baixa para
`diar_nucleos_leve` NA HORA (um arquivo na pasta da sessão, relido a cada tarefa) e outro solta.
Previsão: toda reunião mostra quanto deve levar, pela mediana do tempo real das últimas atas."""
import json
import pathlib
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pytest
from test_pipeline import CFG, _gravada, _silencio, falsos  # noqa: F401  (falsos é fixture)

import diar_nucleo as dn
import pipeline
import transcribe
from conftest import segs_exemplo
from sessao import Sessao, escrever_json

FX = pathlib.Path(__file__).parent / "fixtures"
DIAR_PY = pathlib.Path(r"C:\Users\olive\.venvs\diar\Scripts\python.exe")
LOCAL = pathlib.Path(__file__).resolve().parent.parent / "local"


# ── o limite, relido a cada tarefa ───────────────────────────────────────────
class _Contador:
    """Tarefa de mentira que anota quantas rodam ao mesmo tempo."""

    def __init__(self):
        self.agora, self.pico, self.trava, self.picos = 0, 0, threading.Lock(), []

    def __call__(self, x):
        with self.trava:
            self.agora += 1
            self.pico = max(self.pico, self.agora)
            self.picos.append(self.agora)
        time.sleep(0.01)
        with self.trava:
            self.agora -= 1
        return x * 10


def test_em_ordem_devolve_na_ordem_e_nunca_passa_do_limite():
    c = _Contador()
    with ThreadPoolExecutor(8) as pool:
        res = dn._em_ordem(pool, c, list(range(40)), lambda: 3)
    assert res == [x * 10 for x in range(40)]
    assert c.pico == 3


def test_o_limite_muda_no_meio_e_vale_na_hora():
    c, teto = _Contador(), {"v": 6}
    visto = []

    def limite():
        if len(c.picos) >= 20:          # depois de 20 tarefas começadas, o Pedro liga o modo leve
            teto["v"] = 2
        return teto["v"]
    with ThreadPoolExecutor(8) as pool:
        res = dn._em_ordem(pool, c, list(range(80)), limite, visto)
    assert res == [x * 10 for x in range(80)]
    assert max(c.picos[:20]) > 2, "no começo usa mais de 2"
    assert max(c.picos[30:]) <= 2, "depois da troca (e de as que já estavam no ar acabarem), no máximo 2"
    assert min(visto) == 2 and max(visto) == 6


def test_limite_do_arquivo_le_o_numero_e_fica_entre_1_e_o_teto(tmp_path):
    p = tmp_path / ".diar-processos"
    ler = dn.limite_do_arquivo(p, 8)
    assert ler() == 8, "sem arquivo, usa tudo"
    for escrito, esperado in (("3", 3), ("3\n", 3), ("99", 8), ("0", 1), ("-2", 1), ("leve", 8), ("", 8)):
        p.write_text(escrito, encoding="ascii")
        assert ler() == esperado, escrito
    p.unlink()
    assert ler() == 8


# ── do clique até o processo da separação ────────────────────────────────────
def test_modo_leve_grava_e_apaga_o_controle_na_pasta_da_sessao(raiz):
    s = Sessao.criar("Reunião", "parresia", "", ["Mauro", "Ana"], raiz=raiz)
    assert not transcribe.em_modo_leve(s)
    transcribe.modo_leve(s, {"diar_nucleos_leve": 2}, True)
    assert transcribe.em_modo_leve(s) and s.caminho(transcribe.CONTROLE_DIAR).read_text() == "2"
    transcribe.modo_leve(s, {}, True)
    assert s.caminho(transcribe.CONTROLE_DIAR).read_text() == str(transcribe.NUCLEOS_LEVE)
    transcribe.modo_leve(s, {}, False)
    transcribe.modo_leve(s, {}, False)            # desligar duas vezes não quebra
    assert not transcribe.em_modo_leve(s)


def test_diarizar_entrega_o_caminho_do_controle_ao_processo(monkeypatch, tmp_path):
    visto = {}

    def run(cmd, **k):
        visto["env"] = k.get("env")
        return subprocess.CompletedProcess(cmd, 0, stdout='{"turnos": [], "falantes": 0, "modo": "vazio"}\n', stderr="")
    monkeypatch.setattr(transcribe.subprocess, "run", run)
    ctl = tmp_path / ".diar-processos"
    transcribe._diarizar(tmp_path / "loop.pcm", 0.7, -1, 6, diar_py=sys.executable, controle=ctl)
    assert visto["env"]["ATAS_DIAR_CONTROLE"] == str(ctl) and "PATH" in visto["env"]
    transcribe._diarizar(tmp_path / "loop.pcm", 0.7, -1, 6, diar_py=sys.executable)
    assert visto["env"] is None, "sem controle, o ambiente é o herdado, como antes"


def test_a_transcricao_aponta_o_controle_da_sessao_e_registra_que_rodou_leve(raiz, monkeypatch):
    import audio as _audio
    visto = {}
    monkeypatch.setattr(transcribe, "carregar_modelo", lambda *a, **k: (None, {"modelo": "falso", "dispositivo": "cpu"}))
    monkeypatch.setattr(_audio, "ler_audio", lambda p: np.zeros(16000, dtype="float32"))
    monkeypatch.setattr(transcribe, "_passada", lambda m, a, falante, *x, **k: [
        {"speaker": falante, "start": 1.0, "end": 3.0, "text": "oi gente bom dia"}])

    def diar(arq, thr, n, mx, py=None, referencia=None, controle=None, **teto):
        visto["controle"] = controle
        return {"turnos": [{"start": 0, "end": 4, "speaker": 0}], "falantes": 1, "modo": "teto", "brutos": 9,
                "motor": "nucleo", "motor_processos": {"teto": 8, "minimo": 3}}
    monkeypatch.setattr(transcribe, "_diarizar", diar)
    s = Sessao.criar("Reunião", "parresia", "", ["Mauro", "Ana"], raiz=raiz)
    s.mic_pcm.write_bytes(b"\x00\x00" * 16000)
    s.loop_pcm.write_bytes(b"\x00\x00" * 16000)
    logs = []
    _segs, info = transcribe.transcrever_sessao(s, {"diar_threshold": 0.7}, log=logs.append)
    assert visto["controle"] == s.caminho(transcribe.CONTROLE_DIAR)
    d = info["diarizacao"]
    assert d["leve"] is True and d["processos"] == {"teto": 8, "minimo": 3}
    assert any("modo leve" in linha for linha in logs)


def test_separacao_que_usou_tudo_nao_e_leve(raiz, monkeypatch):
    import audio as _audio
    monkeypatch.setattr(transcribe, "carregar_modelo", lambda *a, **k: (None, {"modelo": "falso", "dispositivo": "cpu"}))
    monkeypatch.setattr(_audio, "ler_audio", lambda p: np.zeros(16000, dtype="float32"))
    monkeypatch.setattr(transcribe, "_passada", lambda m, a, falante, *x, **k: [
        {"speaker": falante, "start": 1.0, "end": 3.0, "text": "oi gente bom dia"}])
    monkeypatch.setattr(transcribe, "_diarizar", lambda *a, **k: {
        "turnos": [{"start": 0, "end": 4, "speaker": 0}], "falantes": 1, "modo": "teto", "brutos": 9,
        "motor": "nucleo", "motor_processos": {"teto": 8, "minimo": 8}})
    s = Sessao.criar("Reunião", "parresia", "", ["Mauro", "Ana"], raiz=raiz)
    s.mic_pcm.write_bytes(b"\x00\x00" * 16000)
    s.loop_pcm.write_bytes(b"\x00\x00" * 16000)
    logs = []
    _segs, info = transcribe.transcrever_sessao(s, {"diar_threshold": 0.7}, log=logs.append)
    assert info["diarizacao"]["leve"] is False and not any("modo leve" in linha for linha in logs)


# ── o pipeline: limpa o controle e guarda a régua da previsão ────────────────
def test_processar_apaga_o_controle_e_guarda_quanto_levou(raiz, falsos, monkeypatch):
    monkeypatch.setattr(transcribe, "transcrever_sessao", lambda s, cfg, log=print: (segs_exemplo(), {
        "modelo": "falso", "dispositivo": "cpu", "segundos_processamento": 0,
        "diarizacao": {"status": "ok", "falantes": 2, "modo": "teto", "motor": "nucleo", "segundos": 41.5,
                       "leve": True}}))
    s = _gravada(raiz, "parresia")
    transcribe.modo_leve(s, {}, True)             # o Pedro clicou antes de a separação começar
    et = pipeline.processar(s, dict(CFG), log=_silencio)
    assert not transcribe.em_modo_leve(s), "o modo leve vale para esta ata, não para a próxima"
    assert (et["falantes"]["motor"], et["falantes"]["segundos"], et["falantes"]["leve"]) == ("nucleo", 41.5, True)
    pr = Sessao.abrir(s.pasta).m["processamento"]
    assert pr["audio_s"] == 3.0 and pr["motor"] == "nucleo" and pr["leve"] is True and pr["daily"] is False
    assert pr["segundos"] >= 0


def test_rodada_que_nao_transcreveu_nao_mexe_na_regua(raiz, falsos):
    s = _gravada(raiz, "parresia")
    pipeline.processar(s, dict(CFG), log=_silencio)
    antes = dict(Sessao.abrir(s.pasta).m["processamento"])
    m = Sessao.abrir(s.pasta)
    m.m["processamento"]["segundos"] = 777          # marca: se a segunda rodada regravar, some
    m.salvar()
    pipeline.processar(Sessao.abrir(s.pasta), dict(CFG), log=_silencio, forcar=("estrutura",))
    assert Sessao.abrir(s.pasta).m["processamento"] == {**antes, "segundos": 777}


def _antiga(raiz, quando, audio_s, segundos, **extra):
    pasta = raiz / f"2026-12-{quando}"
    pasta.mkdir(parents=True)
    escrever_json(pasta / "sessao.json", {"id": pasta.name, "processamento": {
        "segundos": segundos, "audio_s": audio_s, "motor": "nucleo", "leve": False, "daily": False, **extra}})


def _de_uma_hora(raiz, formato=None):
    s = Sessao.criar("Daily" if formato else "Reunião", "parresia", "", ["Mauro", "Ana"], raiz=raiz, formato=formato)
    s.m["audio"] = {**(s.m.get("audio") or {}), "duracao_s": 3600}
    s.salvar()
    return s


def test_sem_historico_a_previsao_e_o_palpite_medido_em_07_12(raiz):
    e = pipeline.estimar(_de_uma_hora(raiz))
    assert e == {"rapido": 720, "leve": 900, "base": 0}


def test_previsao_e_a_mediana_das_ultimas_atas_do_mesmo_jeito(raiz):
    _antiga(raiz, "01_0900_a", 1000, 100)                    # 0,10
    _antiga(raiz, "02_0900_b", 1000, 300)                    # 0,30
    _antiga(raiz, "03_0900_c", 1000, 150)                    # 0,15  → mediana 0,15
    _antiga(raiz, "04_0900_d", 1000, 900, motor="biblioteca")   # caiu na reserva: não é régua
    _antiga(raiz, "05_0900_e", 200, 190)                     # curta demais: custo fixo
    _antiga(raiz, "06_0900_f", 1000, 800, daily=True)        # daily não mede reunião comum
    _antiga(raiz, "07_0900_g", 1000, 400, leve=True)         # 0,40 no modo leve
    e = pipeline.estimar(_de_uma_hora(raiz))
    assert e == {"rapido": 540, "leve": 1440, "base": 3}
    assert pipeline.estimar(_de_uma_hora(raiz, formato="daily")) == {"rapido": 2880, "leve": 3600, "base": 1}


def test_previsao_tem_piso_e_olha_so_as_mais_recentes(raiz):
    for i in range(1, 9):
        _antiga(raiz, f"{i:02d}_0900_x", 1000, 100 if i > 3 else 900)   # as 3 mais antigas eram lentas
    e = pipeline.estimar(_de_uma_hora(raiz), usar=5)
    assert e["rapido"] == 360 and e["base"] == 5
    curta = Sessao.criar("Curta", "parresia", "", ["Mauro", "Ana"], raiz=raiz)
    assert pipeline.estimar(curta)["rapido"] == pipeline.ESTIMATIVA_MINIMA_S


# ── a janela ─────────────────────────────────────────────────────────────────
class _Rotulo:
    def __init__(self):
        self.text, self.some = "", False

    def configure(self, **kw):
        self.text = kw.get("text", self.text)

    def winfo_exists(self):
        return True

    def pack_forget(self):
        self.some = True


@pytest.fixture
def _janela(monkeypatch, tmp_path):
    """Monta a janela de mentira; o log da janela vai para a pasta do teste, não para o atas.log."""
    import app
    monkeypatch.setattr(app, "LOG", tmp_path / "atas.log")
    return _montar


def _montar(s):
    import app

    class Falsa:
        cfg, processando = {"diar_nucleos_leve": 3}, True
        TXT_LEVE_OFF, TXT_LEVE_ON = app.App.TXT_LEVE_OFF, app.App.TXT_LEVE_ON
        _espera_texto, _espera_tique = app.App._espera_texto, app.App._espera_tique
        _alternar_leve, _espera_inicio = app.App._alternar_leve, app.App._espera_inicio

        def after(self, ms, fn):
            self.agendou = ms
    f = Falsa()
    f.s, f.l_prev, f.l_leve = s, _Rotulo(), _Rotulo()
    return f


def test_a_tela_mostra_a_previsao_e_o_tempo_passado_em_toda_reuniao(raiz, _janela):
    s = _de_uma_hora(raiz)
    transcribe.modo_leve(s, {}, True)              # sobra de uma rodada que morreu no meio
    f = _janela(s)
    f._espera_inicio(s)
    assert not transcribe.em_modo_leve(s), "cada ata começa no rápido"
    assert f.l_prev.text.startswith("Deve levar uns 12 min · passaram 0:0") and f.agendou == 500
    assert f.l_leve.text == f.TXT_LEVE_OFF
    f._espera["t0"] -= 754
    f._espera_texto()
    assert f.l_prev.text == "Deve levar uns 12 min · passaram 12:34"


def test_o_clique_liga_e_desliga_o_modo_leve_e_troca_a_previsao(raiz, _janela):
    s = _de_uma_hora(raiz)
    f = _janela(s)
    f._espera_inicio(s)
    f._alternar_leve()
    assert s.caminho(transcribe.CONTROLE_DIAR).read_text() == "3"
    assert f.l_leve.text == f.TXT_LEVE_ON and f.l_prev.text.startswith("Deve levar uns 15 min")
    f._alternar_leve()
    assert not transcribe.em_modo_leve(s)
    assert f.l_leve.text == f.TXT_LEVE_OFF and f.l_prev.text.startswith("Deve levar uns 12 min")


def test_o_link_some_quando_a_transcricao_termina_e_o_clique_tardio_nao_faz_nada(raiz, _janela):
    s = _de_uma_hora(raiz)
    f = _janela(s)
    f._espera_inicio(s)
    assert not f.l_leve.some
    s.caminho("transcricao.json").write_text("{}", encoding="utf-8")
    f._espera_tique()
    assert f.l_leve.some
    f._alternar_leve()
    assert not transcribe.em_modo_leve(s)


def test_tela_fechada_para_o_relogio(raiz, _janela):
    f = _janela(_de_uma_hora(raiz))
    f._espera_inicio(f.s)
    f.processando, f.agendou = False, None
    f._espera_tique()
    assert f.agendou is None


# ── a prova com as peças de verdade: aliviada, a separação dá os mesmos turnos ──
@pytest.mark.lento
def test_com_um_processo_so_os_turnos_sao_os_mesmos(tmp_path):
    import audio
    import os
    if not DIAR_PY.exists() or not dn.SEG.exists() or not dn.EMB.exists():
        pytest.skip("venv ou modelos da diarização ausentes")
    a, b = audio.ler_audio(FX / "loop.opus"), audio.ler_audio(FX / "mic.opus")
    wav = tmp_path / "duas-vozes.wav"
    audio.escrever_wav(wav, np.concatenate([a, b, a, b]))
    ctl = tmp_path / ".diar-processos"

    def roda(env):
        r = subprocess.run([str(DIAR_PY), str(LOCAL / "diarize.py"), str(wav), "0.7"],
                           capture_output=True, text=True, timeout=900, env=env)
        assert r.stdout.strip(), r.stderr[-800:]
        return json.loads(r.stdout.strip().splitlines()[-1])
    solta = roda({**os.environ, "ATAS_DIAR_NUCLEOS": "4"})
    ctl.write_text("1", encoding="ascii")
    presa = roda({**os.environ, "ATAS_DIAR_NUCLEOS": "4", "ATAS_DIAR_CONTROLE": str(ctl)})
    assert solta["motor"] == presa["motor"] == "nucleo", (solta.get("motor_erro"), presa.get("motor_erro"))
    assert presa["motor_processos"]["minimo"] == 1 and solta["motor_processos"]["minimo"] == solta["motor_processos"]["teto"]
    assert presa["turnos"] == solta["turnos"] and len(presa["turnos"]) > 0

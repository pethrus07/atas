# -*- coding: utf-8 -*-
"""Velocidade da separação de vozes (07/12/2026): ela começa junto com a transcrição, em vez de esperar
o Whisper acabar, e usa mais de um núcleo. O resultado da ata não muda: só a ordem e o tempo."""
import os
import threading
import time

import numpy as np
import pytest

import audio as _audio
import transcribe
from sessao import Sessao

CFG = {"diar_threshold": 0.7, "daily_diar": {"max_falantes": 12, "min_fatia": 0.015, "min_segundos": 15}}


def _sessao(raiz, remotos=("Mauro",), formato="daily"):
    s = Sessao.criar("Daily", "parresia", "", list(remotos), raiz=raiz, formato=formato)
    s.mic_pcm.write_bytes(b"\x00\x00" * 16000)
    s.loop_pcm.write_bytes(b"\x00\x00" * 16000)
    return s


@pytest.fixture
def falso(monkeypatch):
    """Whisper e separação de mentira que anotam a ordem em que começam e terminam."""
    ordem, trava = [], threading.Lock()

    def marca(x):
        with trava:
            ordem.append(x)

    monkeypatch.setattr(transcribe, "carregar_modelo", lambda *a, **k: (None, {"modelo": "falso", "dispositivo": "cpu"}))
    monkeypatch.setattr(_audio, "ler_audio", lambda p: np.zeros(16000, dtype="float32"))

    def passada(m, a_, falante, hot=None, idioma="pt", *_a, **_k):
        marca(f"whisper-inicio:{falante}")
        time.sleep(0.15)
        marca(f"whisper-fim:{falante}")
        return [{"speaker": falante, "start": 1.0, "end": 3.0, "text": "oi gente bom dia"}]

    def diar(arq, thr, n, mx, py=None, referencia=None, **teto):
        marca("separacao-inicio")
        time.sleep(0.05)
        marca("separacao-fim")
        return {"turnos": [{"start": 0, "end": 2, "speaker": 0}, {"start": 2, "end": 4, "speaker": 1}],
                "falantes": 2, "modo": "teto", "brutos": 9}

    monkeypatch.setattr(transcribe, "_passada", passada)
    monkeypatch.setattr(transcribe, "_diarizar", diar)
    return ordem


def test_separacao_comeca_antes_de_a_transcricao_terminar(raiz, falso):
    logs = []
    _segs, info = transcribe.transcrever_sessao(_sessao(raiz), CFG, log=logs.append)
    assert falso.index("separacao-inicio") < falso.index("whisper-fim:Você"), falso
    assert info["diarizacao"]["status"] == "ok" and info["diarizacao"]["em_paralelo"] is True
    assert info["diarizacao"]["segundos"] >= 0 and info["segundos_transcricao"] >= 0.3
    assert info["diarizacao"]["parametros"] == {"threshold": 0.7, "max_falantes": 12, "min_fatia": 0.015,
                                                "min_segundos": 15, "calibrado": False}
    assert any("junto com a transcrição" in linha for linha in logs)


def test_ordem_antiga_com_diar_em_paralelo_desligado(raiz, falso):
    _segs, info = transcribe.transcrever_sessao(_sessao(raiz), {**CFG, "diar_em_paralelo": False}, log=lambda *a: None)
    assert falso.index("separacao-inicio") > falso.index("whisper-fim:Participante"), falso
    assert info["diarizacao"]["status"] == "ok" and info["diarizacao"]["em_paralelo"] is False


def test_o_resultado_e_o_mesmo_nas_duas_ordens(raiz, falso):
    a, ia = transcribe.transcrever_sessao(_sessao(raiz), CFG, log=lambda *a: None)
    b, ib = transcribe.transcrever_sessao(_sessao(raiz), {**CFG, "diar_em_paralelo": False}, log=lambda *a: None)
    assert a == b
    limpa = lambda d: {k: v for k, v in d.items() if k not in ("segundos", "em_paralelo")}   # noqa: E731
    assert limpa(ia["diarizacao"]) == limpa(ib["diarizacao"])


def test_falha_na_separacao_em_paralelo_nao_derruba_a_transcricao(raiz, falso, monkeypatch):
    def quebra(*a, **k):
        raise RuntimeError("venv da diarização não encontrado")
    monkeypatch.setattr(transcribe, "_diarizar", quebra)
    logs = []
    segs, info = transcribe.transcrever_sessao(_sessao(raiz), CFG, log=logs.append)
    assert info["diarizacao"]["status"] == "falhou" and "venv" in info["diarizacao"]["detalhe"]
    assert {s["speaker"] for s in segs} == {"Você", "Participante"}
    assert any("diarização falhou" in linha for linha in logs)


def test_um_remoto_fora_da_daily_nem_comeca_a_separacao(raiz, falso):
    _segs, info = transcribe.transcrever_sessao(_sessao(raiz, formato=None), CFG, log=lambda *a: None)
    assert "separacao-inicio" not in falso
    assert info["diarizacao"]["motivo"] == "1 participante remoto informado"


def test_nucleos_do_config_vao_para_o_processo_da_separacao(raiz, falso, monkeypatch):
    monkeypatch.delenv("ATAS_DIAR_NUCLEOS", raising=False)
    transcribe.transcrever_sessao(_sessao(raiz), {**CFG, "diar_nucleos": 4}, log=lambda *a: None)
    assert os.environ["ATAS_DIAR_NUCLEOS"] == "4"

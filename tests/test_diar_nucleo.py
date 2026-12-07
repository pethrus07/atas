# -*- coding: utf-8 -*-
"""O miolo da separação de vozes (07/12/2026, MELHORIAS 23): a parte cara roda UMA vez, em processos,
e o agrupamento é cortado quantas vezes for preciso, com os mesmos turnos da biblioteca.

Aqui ficam as contas que não dependem dos modelos (rodam no venv principal, só com numpy) e a escolha
do motor no diarize.py. A prova de que os turnos são idênticos aos da biblioteca é o teste lento do
fim, que roda os dois motores de verdade no venv da diarização."""
import importlib
import json
import pathlib
import struct
import subprocess
import sys
import types

import numpy as np
import pytest

import diar_nucleo as dn

META = {"sample_rate": 16000, "window_size": 160000, "window_shift": 16000, "receptive_field_size": 991,
        "receptive_field_shift": 270, "num_speakers": 3, "powerset_max_classes": 2, "num_classes": 7}
QUADROS = 589            # quadros que o modelo devolve por janela de 10 s
FX = pathlib.Path(__file__).parent / "fixtures"
DIAR_PY = pathlib.Path(r"C:\Users\olive\.venvs\diar\Scripts\python.exe")
LOCAL = pathlib.Path(__file__).resolve().parent.parent / "local"


# ── as contas ────────────────────────────────────────────────────────────────
def test_mapa_de_classes_e_o_do_modelo_ninguem_um_ou_um_par():
    assert dn.mapa_de_classes(META).tolist() == [[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1],
                                                 [1, 1, 0], [1, 0, 1], [0, 1, 1]]


def test_janelas_cobrem_o_audio_e_a_ultima_incompleta_entra():
    assert dn.janelas(100_000, META) == [0]                              # menos de uma janela
    assert dn.janelas(160_000 + 2 * 16_000, META) == [0, 16_000, 32_000]  # encaixe exato: sem sobra
    assert dn.janelas(160_000 + 2 * 16_000 + 5, META) == [0, 16_000, 32_000, 48_000]


def test_dois_maiores_segue_o_desempate_da_biblioteca_e_nao_o_da_ordenacao_estavel():
    # Em cada linha: os votos por grupo num quadro com duas pessoas falando. Onde o segundo lugar
    # empata, a biblioteca (heap de 2 do std::partial_sort) fica com quem entrou por último antes de
    # um valor maior chegar; uma ordenação estável ficaria com o índice menor. Foi a diferença de 1 a
    # 8 turnos em 228 achada em 07/12 antes desta conta.
    casos = {(3, 2, 3, 5): {2, 3},        # estável daria {3, 0}
             (2, 3, 3, 5): {3, 2},        # estável daria {3, 1}
             (0, 0, 5, 0): {2, 0},
             (5, 0, 0, 0): {0, 1},
             (0, 5, 0, 0): {1, 0},
             (3, 3, 5, 3): {0, 2},
             (5, 5, 7, 7): {2, 3},
             (0, 0, 0, 0): {0, 1},
             (1, 9, 4, 7): {1, 3}}
    topo, outro = dn.dois_maiores(np.array(list(casos), dtype=np.int32))
    assert [{int(a), int(b)} for a, b in zip(topo, outro)] == list(casos.values())


def test_dois_maiores_bate_com_o_heap_passo_a_passo_em_sorteio_cheio_de_empates():
    def passo_a_passo(v):
        topo, outro = (0, 1) if v[1] > v[0] else (1, 0)              # o pior dos dois fica no topo
        for j in range(2, len(v)):
            if v[j] > v[topo]:                                       # só entra quem é ESTRITAMENTE maior
                topo, outro = (j, outro) if v[outro] > v[j] else (outro, j)
        return {topo, outro}
    rng = np.random.default_rng(7)
    m = rng.integers(0, 4, size=(2000, 9)).astype(np.int32)           # poucos valores: muitos empates
    topo, outro = dn.dois_maiores(m)
    assert all({int(a), int(b)} == passo_a_passo(linha) for a, b, linha in zip(topo, outro, m.tolist()))
    assert all(a != b for a, b in zip(topo, outro))


def test_trechos_pulam_fala_curta_e_quadros_com_duas_pessoas():
    r = np.zeros((QUADROS, 3), dtype=np.int32)
    r[100:200, 0] = 1            # falante 0: 100 quadros…
    r[150:160, 1] = 1            # …dos quais 10 com o falante 1 por cima (saem dos dois)
    r[300:305, 2] = 1            # falante 2: 5 quadros, pouco para um vetor de voz
    pares, trechos = dn.trechos_por_falante([r], META)
    assert pares == [(0, 0)]
    (a1, b1), (a2, b2) = trechos[0]
    q = 160_000 / QUADROS
    assert (a1, b1, a2, b2) == pytest.approx((100 * q, 150 * q, 160 * q, 200 * q), abs=1)


def test_trechos_usam_a_conta_em_32_bits_da_biblioteca_no_fim_de_reuniao_longa():
    # Depois de ~17 min o início em amostras passa de 2^24 e o float de 32 bits da biblioteca só
    # representa múltiplos de 2, depois de 4: copiar esse arredondamento é parte de dar os mesmos turnos.
    vazio = np.zeros((QUADROS, 3), dtype=np.int32)
    r = vazio.copy()
    r[102:200, 1] = 1
    pares, trechos = dn.trechos_por_falante([vazio] * 3000 + [r], META)
    assert pares == [(3000, 1)]
    a, b = trechos[0][0]
    exato = 3000 * 16_000 + 102 * 160_000 / QUADROS
    assert a % 4 == 0 and b % 4 == 0 and abs(a - exato) <= 4 and a != int(exato)


def _reuniao():
    """12 s, 3 janelas: A fala de 0 a 200 (com uma pausa curta no meio), um ruído C de 10 quadros,
    B fala de 300 a 500. Em cada janela os falantes locais vêm em colunas diferentes, como no modelo."""
    total = (160_000 + 2 * 16_000) // 270 + 1
    A, B, C = (np.zeros(total, dtype=np.int32) for _ in range(3))
    A[0:101] = 1
    A[121:201] = 1               # pausa de 20 quadros (0,34 s): emenda
    C[250:260] = 1               # 0,17 s: turno curto demais, some
    B[300:501] = 1
    rot, pares, grupos = [], [], []
    for ci, colunas in enumerate(((A, B, C), (B, C, A), (C, A, B))):
        ini = dn._inicio_quadro(ci, META)
        r = np.stack([c[ini:ini + QUADROS] for c in colunas], axis=1)
        r = np.vstack([r, np.zeros((QUADROS - r.shape[0], 3), dtype=np.int32)])
        rot.append(r)
        for s, c in enumerate(colunas):
            if int(r[:, s].sum()) >= 10:
                pares.append((ci, s))
                grupos.append(0 if c is A else 1 if c is B else 2)
    return rot, pares, grupos


def test_montar_emenda_pausa_curta_descarta_turno_curto_e_junta_as_janelas():
    rot, pares, grupos = _reuniao()
    pq = dn.falantes_por_quadro(rot, META)
    turnos = dn.montar(rot, pares, grupos, pq, 160_000 + 2 * 16_000, META)
    assert turnos == [{"start": 0.03, "end": 3.42, "speaker": 0}, {"start": 5.09, "end": 8.49, "speaker": 1}]
    # o mesmo agrupamento cortado mais grosso (A e B no mesmo grupo): os mesmos trechos, um rótulo só
    juntos = dn.montar(rot, pares, [0 if g < 2 else 1 for g in grupos], pq, 160_000 + 2 * 16_000, META)
    assert [(t["start"], t["end"], t["speaker"]) for t in juntos] == [(0.03, 3.42, 0), (5.09, 8.49, 0)]


def test_montar_sem_grupo_ou_sem_fala_devolve_vazio():
    rot = [np.zeros((QUADROS, 3), dtype=np.int32)] * 3
    assert dn.montar(rot, [], [], dn.falantes_por_quadro(rot, META), 192_000, META) == []


# ── o áudio direto do disco ───────────────────────────────────────────────────
def _wav(caminho, amostras, canais=1, taxa=16000, extra=b""):
    dados = np.asarray(amostras, dtype="<i2").tobytes()
    fmt = struct.pack("<HHIIHH", 1, canais, taxa, taxa * canais * 2, canais * 2, 16)
    corpo = b"WAVE" + b"fmt " + struct.pack("<I", 16) + fmt + extra + b"data" + struct.pack("<I", len(dados)) + dados
    caminho.write_bytes(b"RIFF" + struct.pack("<I", len(corpo)) + corpo)
    return caminho


def test_mapear_le_pcm_e_wav_mesmo_com_bloco_extra_antes_dos_dados(tmp_path):
    x = np.arange(-500, 500, dtype="<i2")
    pcm = tmp_path / "loop.pcm"
    pcm.write_bytes(x.tobytes())
    assert np.array_equal(dn.mapear(pcm), x)
    lista = b"LIST" + struct.pack("<I", 5) + b"abcde" + b"\x00"       # bloco de tamanho ímpar + 1 de enchimento
    assert np.array_equal(dn.mapear(_wav(tmp_path / "a.wav", x, extra=lista)), x)


def test_mapear_recusa_o_que_nao_e_mono_16_khz(tmp_path):
    x = np.zeros(400, dtype="<i2")
    assert dn.mapear(_wav(tmp_path / "estereo.wav", x, canais=2)) is None
    assert dn.mapear(_wav(tmp_path / "oito.wav", x, taxa=8000)) is None
    (tmp_path / "lixo.wav").write_bytes(b"isto nao e um wav")
    assert dn.mapear(tmp_path / "lixo.wav") is None


# ── a escolha do motor no diarize.py ──────────────────────────────────────────
@pytest.fixture
def diarize(monkeypatch, tmp_path):
    """O diarize.py com a biblioteca trocada por uma de mentira (o venv principal não tem sherpa-onnx)."""
    monkeypatch.setitem(sys.modules, "sherpa_onnx", types.ModuleType("sherpa_onnx"))
    monkeypatch.delitem(sys.modules, "diarize", raising=False)
    monkeypatch.delenv("ATAS_DIAR_MOTOR", raising=False)
    mod = importlib.import_module("diarize")
    chamadas = {"preparar": 0, "cortes": [], "biblioteca": []}

    def cortes_de_mentira(k):
        if k == -1:              # o limiar abre 3 grupos; o terceiro tem 2 s de fala, não é uma pessoa
            return [{"start": 0, "end": 60, "speaker": 0}, {"start": 60, "end": 110, "speaker": 1},
                    {"start": 110, "end": 112, "speaker": 2}]
        return [{"start": 0, "end": 60, "speaker": 0}, {"start": 60, "end": 112, "speaker": 1}]

    def preparar(caminho, processos):
        chamadas["preparar"] += 1
        return {"tempos": {"segmentacao": 1.0, "vetores": 2.0}}

    def turnos(prep, k, thr):
        chamadas["cortes"].append(k)
        return cortes_de_mentira(k)

    def rodar(audio, thr, k):
        chamadas["biblioteca"].append(k)
        return cortes_de_mentira(k)

    monkeypatch.setattr(dn, "preparar", preparar)
    monkeypatch.setattr(dn, "turnos", turnos)
    monkeypatch.setattr(mod, "_rodar", rodar)
    pcm = tmp_path / "loop.pcm"
    pcm.write_bytes(np.zeros(16000 * 12, dtype="<i2").tobytes())
    yield mod, chamadas, pcm
    sys.modules.pop("diarize", None)


def test_modo_teto_paga_a_parte_cara_uma_vez_e_corta_duas(diarize):
    mod, chamadas, pcm = diarize
    res = mod.diarizar(pcm, 0.7)
    assert chamadas == {"preparar": 1, "cortes": [-1, 2], "biblioteca": []}
    assert (res["modo"], res["brutos"], res["falantes"], res["motor"]) == ("teto", 3, 2, "nucleo")
    assert res["motor_segundos"] == {"segmentacao": 1.0, "vetores": 2.0} and "motor_erro" not in res


def test_numero_informado_e_um_corte_so(diarize):
    mod, chamadas, pcm = diarize
    res = mod.diarizar(pcm, 0.7, num_speakers=2)
    assert chamadas == {"preparar": 1, "cortes": [2], "biblioteca": []}
    assert (res["modo"], res["motor"]) == ("informado", "nucleo")


def test_miolo_que_falha_cai_na_biblioteca_e_diz_por_que(diarize, monkeypatch):
    mod, chamadas, pcm = diarize

    def quebra(caminho, processos):
        raise ModuleNotFoundError("No module named 'onnxruntime'")
    monkeypatch.setattr(dn, "preparar", quebra)
    res = mod.diarizar(pcm, 0.7)
    assert chamadas["cortes"] == [] and chamadas["biblioteca"] == [-1, 2]
    assert (res["modo"], res["falantes"], res["motor"]) == ("teto", 2, "biblioteca")
    assert "onnxruntime" in res["motor_erro"]


def test_audio_que_o_miolo_nao_aceita_cai_na_biblioteca(diarize, monkeypatch):
    mod, chamadas, pcm = diarize
    monkeypatch.setattr(dn, "preparar", lambda caminho, processos: None)
    res = mod.diarizar(pcm, 0.7)
    assert chamadas["biblioteca"] == [-1, 2] and res["motor"] == "biblioteca" and "curto" in res["motor_erro"]


def test_motor_biblioteca_pedido_no_config_nem_tenta_o_miolo(diarize, monkeypatch):
    mod, chamadas, pcm = diarize
    monkeypatch.setenv("ATAS_DIAR_MOTOR", "biblioteca")
    res = mod.diarizar(pcm, 0.7)
    assert chamadas == {"preparar": 0, "cortes": [], "biblioteca": [-1, 2]}
    assert res["motor"] == "biblioteca" and "motor_erro" not in res


def test_config_leva_o_motor_ao_processo_da_separacao(raiz, monkeypatch):
    import audio as _audio
    import transcribe
    from sessao import Sessao
    monkeypatch.setenv("ATAS_DIAR_MOTOR", "nucleo")      # (setenv, e não delenv: assim o valor que o código grava é desfeito no fim)
    monkeypatch.setattr(transcribe, "carregar_modelo", lambda *a, **k: (None, {"modelo": "falso", "dispositivo": "cpu"}))
    monkeypatch.setattr(_audio, "ler_audio", lambda p: np.zeros(16000, dtype="float32"))
    monkeypatch.setattr(transcribe, "_passada", lambda m, a, falante, *x, **k: [
        {"speaker": falante, "start": 1.0, "end": 3.0, "text": "oi gente bom dia"}])
    monkeypatch.setattr(transcribe, "_diarizar", lambda *a, **k: {
        "turnos": [{"start": 0, "end": 4, "speaker": 0}], "falantes": 1, "modo": "teto", "brutos": 9,
        "motor": "biblioteca", "motor_erro": "ModuleNotFoundError: No module named 'onnxruntime'"})
    s = Sessao.criar("Daily", "parresia", "", ["Mauro"], raiz=raiz, formato="daily")
    s.mic_pcm.write_bytes(b"\x00\x00" * 16000)
    s.loop_pcm.write_bytes(b"\x00\x00" * 16000)
    logs = []
    _segs, info = transcribe.transcrever_sessao(s, {"diar_threshold": 0.7, "diar_motor": "biblioteca"}, log=logs.append)
    import os
    assert os.environ["ATAS_DIAR_MOTOR"] == "biblioteca"
    assert info["diarizacao"]["motor"] == "biblioteca" and "onnxruntime" in info["diarizacao"]["motor_erro"]
    assert any("caminho antigo" in linha for linha in logs) and any("motor biblioteca" in linha for linha in logs)


# ── o modelo de vetor de voz é escolhível (07/12/2026, MELHORIAS 24) ──────────
def test_modelo_de_voz_padrao_pedido_e_reserva(monkeypatch, tmp_path):
    pasta = tmp_path / "models" / "diar"
    pasta.mkdir(parents=True)
    novo, antigo, outro = pasta / "nemo_en_titanet_small.onnx", pasta / "embedding.onnx", tmp_path / "outro.onnx"
    monkeypatch.setattr(dn, "BASE", tmp_path)
    monkeypatch.setattr(dn, "EMB", novo)
    monkeypatch.setattr(dn, "EMB_ANTIGO", antigo)
    monkeypatch.delenv("ATAS_DIAR_MODELO_VOZ", raising=False)
    assert dn.modelo_voz() == antigo, "sem o modelo novo na máquina, a separação segue com o antigo em vez de quebrar"
    novo.write_bytes(b"x")
    assert dn.modelo_voz() == novo, "o padrão"
    antigo.write_bytes(b"x")
    monkeypatch.setenv("ATAS_DIAR_MODELO_VOZ", "embedding.onnx")           # nome de arquivo = dentro de models/diar
    assert dn.modelo_voz() == antigo, "uma linha no config volta ao antigo"
    outro.write_bytes(b"x")
    monkeypatch.setenv("ATAS_DIAR_MODELO_VOZ", str(outro))                 # caminho inteiro
    assert dn.modelo_voz() == outro
    monkeypatch.setenv("ATAS_DIAR_MODELO_VOZ", "nao-existe.onnx")
    assert dn.modelo_voz() == novo, "pedido que não existe não derruba a separação: vale o padrão"


def test_o_padrao_e_o_titanet_e_o_antigo_e_a_reserva():
    assert dn.EMB.name == "nemo_en_titanet_small.onnx" and dn.EMB_ANTIGO.name == "embedding.onnx"


def test_a_saida_da_separacao_diz_qual_modelo_de_voz_rodou(diarize, monkeypatch, tmp_path):
    mod, _chamadas, pcm = diarize
    modelo = tmp_path / "voz-de-teste.onnx"
    modelo.write_bytes(b"x")
    monkeypatch.setenv("ATAS_DIAR_MODELO_VOZ", str(modelo))
    assert mod.diarizar(pcm, 0.7)["modelo_voz"] == "voz-de-teste.onnx"


def test_config_leva_o_modelo_de_voz_ao_processo_e_a_ata_guarda_qual_foi(raiz, monkeypatch):
    import os
    import audio as _audio
    import transcribe
    from sessao import Sessao
    monkeypatch.setenv("ATAS_DIAR_MODELO_VOZ", "sobra-de-outra-rodada.onnx")
    monkeypatch.setattr(transcribe, "carregar_modelo", lambda *a, **k: (None, {"modelo": "falso", "dispositivo": "cpu"}))
    monkeypatch.setattr(_audio, "ler_audio", lambda p: np.zeros(16000, dtype="float32"))
    monkeypatch.setattr(transcribe, "_passada", lambda m, a, falante, *x, **k: [
        {"speaker": falante, "start": 1.0, "end": 3.0, "text": "oi gente bom dia"}])
    visto = []

    def diar(*a, **k):
        visto.append(os.environ.get("ATAS_DIAR_MODELO_VOZ"))
        return {"turnos": [{"start": 0, "end": 4, "speaker": 0}], "falantes": 1, "modo": "teto", "brutos": 9,
                "motor": "nucleo", "modelo_voz": "nemo_en_titanet_small.onnx"}
    monkeypatch.setattr(transcribe, "_diarizar", diar)

    def sessao():
        s = Sessao.criar("Daily", "parresia", "", ["Mauro"], raiz=raiz, formato="daily")
        s.mic_pcm.write_bytes(b"\x00\x00" * 16000)
        s.loop_pcm.write_bytes(b"\x00\x00" * 16000)
        return s
    _segs, info = transcribe.transcrever_sessao(sessao(), {"diar_threshold": 0.7, "diar_em_paralelo": False},
                                                log=lambda *a: None)
    assert visto == [None], "config sem a chave limpa a variável: vale o padrão do miolo, não a sobra"
    assert info["diarizacao"]["modelo_voz"] == "nemo_en_titanet_small.onnx"
    transcribe.transcrever_sessao(sessao(), {"diar_threshold": 0.7, "diar_em_paralelo": False,
                                             "diar_modelo_voz": "embedding.onnx"}, log=lambda *a: None)
    assert visto[-1] == "embedding.onnx"


# ── a prova: os dois motores de verdade, mesmos turnos ────────────────────────
@pytest.mark.lento
def test_os_dois_motores_dao_os_mesmos_turnos_com_as_pecas_de_verdade(tmp_path):
    """As duas vozes sintéticas das fixtures, uma depois da outra e de novo, pelos dois motores no
    venv da diarização: corte pelo limiar e cravando 2 e 4 grupos, comparados turno a turno."""
    import audio
    if not DIAR_PY.exists() or not dn.SEG.exists() or not dn.EMB.exists():
        pytest.skip("venv ou modelos da diarização ausentes")
    a, b = audio.ler_audio(FX / "loop.opus"), audio.ler_audio(FX / "mic.opus")
    wav = tmp_path / "duas-vozes.wav"
    audio.escrever_wav(wav, np.concatenate([a, b, a, b]))
    r = subprocess.run([str(DIAR_PY), str(LOCAL / "diarize.py"), "conferir", str(wav), "0.7"],
                       capture_output=True, text=True, timeout=900)
    saida = json.loads(r.stdout.strip().splitlines()[-1]) if r.stdout.strip() else {"erro": r.stderr[-800:]}
    assert saida.get("identico") is True, saida
    assert all(c["turnos"] > 0 for c in saida["cortes"]), saida

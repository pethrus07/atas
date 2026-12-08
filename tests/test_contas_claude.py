"""Troca de conta do Claude quando a atual bate o limite (defeito de 27/11/2026: duas atas sem estrutura)."""
import json
import subprocess
import types

import config


def _resp(texto, erro=True):
    return types.SimpleNamespace(stdout=json.dumps({"is_error": erro, "result": texto}).encode("utf-8"),
                                 stderr=b"", returncode=1 if erro else 0)


def test_sem_vaga_reconhece_limite_e_login():
    assert config._sem_vaga(json.dumps({"is_error": True, "result": "You've hit your weekly limit · resets Nov 29, 6pm"}))
    assert config._sem_vaga(json.dumps({"is_error": True, "result": "Invalid API key · Please run /login"}))
    # 08/12/2026: login vencido, texto literal que deixou a ata das 09:00 sem estrutura
    assert config._sem_vaga(json.dumps({"is_error": True, "result": (
        "Failed to authenticate: this login reached its time limit and cannot be renewed. Run `claude auth "
        "login` to sign in again, or use `claude setup-token` and set CLAUDE_CODE_OAUTH_TOKEN for unattended jobs")}))
    # erro de outro tipo não troca de conta; resposta boa também não; lixo também não
    assert not config._sem_vaga(json.dumps({"is_error": True, "result": "prompt too long"}))
    assert not config._sem_vaga(json.dumps({"is_error": False, "result": "limit of the weekly plan"}))
    assert not config._sem_vaga("isto não é json")


def test_contas_padrao_e_depois_as_outras_com_login(tmp_path, monkeypatch):
    monkeypatch.setattr(config.pathlib.Path, "home", lambda: tmp_path)
    (tmp_path / ".claude-conta2").mkdir()
    (tmp_path / ".claude-conta2" / ".credentials.json").write_text("{}")
    (tmp_path / ".claude-conta3").mkdir()                     # sem login: fica fora
    assert config.contas_claude({}) == ["", str(tmp_path / ".claude-conta2")]
    assert config.contas_claude({"claude_config_dirs": ["x", ""]}) == ["x", ""]


def test_rodar_claude_tenta_a_proxima_conta_no_limite(monkeypatch):
    vistos, falas = [], []

    def falso(cmd, env=None, **kw):
        vistos.append(env.get("CLAUDE_CONFIG_DIR"))
        return _resp("You've hit your weekly limit") if len(vistos) == 1 else _resp("ok", erro=False)

    monkeypatch.setattr(subprocess, "run", falso)
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", "herdado-da-janela")
    r = config.rodar_claude(["claude"], {"claude_config_dirs": ["", "C:/conta2"]}, falas.append)
    assert vistos == [None, "C:/conta2"]          # a padrão roda SEM a variável herdada; a segunda, com a pasta
    assert json.loads(r.stdout)["result"] == "ok"
    assert any("sem vaga" in f for f in falas)


def test_rodar_claude_nao_troca_em_erro_comum_nem_na_ultima(monkeypatch):
    vistos = []

    def falso(cmd, env=None, **kw):
        vistos.append(env.get("CLAUDE_CONFIG_DIR"))
        return _resp("prompt too long")

    monkeypatch.setattr(subprocess, "run", falso)
    r = config.rodar_claude(["claude"], {"claude_config_dirs": ["", "C:/conta2"]}, lambda *_: None)
    assert vistos == [None] and json.loads(r.stdout)["result"] == "prompt too long"
    vistos.clear()
    monkeypatch.setattr(subprocess, "run", lambda cmd, env=None, **kw: (vistos.append(1), _resp("You've hit your weekly limit"))[1])
    r = config.rodar_claude(["claude"], {"claude_config_dirs": ["", "C:/conta2"]}, lambda *_: None)
    assert len(vistos) == 2 and "limit" in json.loads(r.stdout)["result"]      # as duas sem vaga: devolve o erro

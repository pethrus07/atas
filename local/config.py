# -*- coding: utf-8 -*-
"""
Configuração: `local/config.json` (fora do git) por cima dos padrões abaixo.

Nenhuma chave é obrigatória para gravar: `worker_url` e `upload_token` só são
exigidos na hora de PUBLICAR uma reunião de cliente. Reunião interna não precisa
de nada remoto — e não deve precisar (decisão 1 de 30/09/2026).
"""
import glob
import json
import os
import pathlib
import shutil

BASE = pathlib.Path(__file__).parent
CONFIG = BASE / "config.json"

PADROES = {
    "meu_nome": "Pedro",
    "worker_url": "",
    "upload_token": "",
    # transcrição
    "model": "auto",              # auto = large-v3-turbo na GPU, small na CPU
    "dispositivo": "auto",        # auto | cuda | cpu
    "vocabulario": True,
    "idioma": "pt",
    # condition_on_previous_text do Whisper: desligado desde 22/10/2026 (MELHORIAS 10): ligado, um trecho
    # "Palavra Por Palavra" vira prompt da janela seguinte e o defeito se arrasta por horas
    "whisper_condicionar": False,
    # diarização
    "diarizar": True,
    "diar_threshold": 0.7,       # calibrado 30/09 (corpus sintético); recalibrar com áudio real: atas.py calibrar
    "diar_max_falantes": 6,
    "diar_python": None,
    # Velocidade da separação de vozes (07/12/2026, medido em reunião real). Nada aqui muda o
    # resultado, só o tempo:
    #   diar_motor       = "nucleo": a parte cara roda uma vez, repartida entre processos, e o segundo
    #                      corte do modo teto sai de graça (62 min de reunião: 159 s contra 1.236 s, com
    #                      os turnos idênticos). "biblioteca": o caminho antigo, que também é a reserva
    #                      automática se o miolo não puder rodar.
    #   diar_nucleos     = quantos núcleos ela usa (None = metade dos lógicos, no máximo 8).
    #   diar_em_paralelo = começa junto com a transcrição (ela usa o processador; o Whisper, a placa
    #                      de vídeo), em vez de esperar a transcrição acabar.
    #   diar_nucleos_leve = quantos núcleos ela usa no MODO LEVE, que o Pedro liga na tela "Gerando a
    #                      ata" quando vai usar o PC (com 8 a máquina ficou travada por 5 min). Troca na
    #                      hora, no meio da separação; a ata demora mais e sai igual.
    #   diar_modelo_voz  = o modelo de vetor de voz, arquivo em local/models/diar/. ESTE muda o resultado:
    #                      é ele que decide quem é quem. None = o padrão (TitaNet-small desde
    #                      07/12/2026); "embedding.onnx" volta ao CAM++ antigo.
    "diar_modelo_voz": None,
    "diar_motor": "nucleo",
    "diar_nucleos": None,
    "diar_nucleos_leve": 3,
    "diar_em_paralelo": True,
    "microfone": None,
    # ata estruturada pelo Claude
    "estruturar": True,
    # reunião longa é estruturada em blocos de 40 min; os blocos vão ao Claude ao mesmo tempo
    # (07/12/2026). 1 = um depois do outro, como antes.
    "estruturar_em_paralelo": 3,
    "claude_cli": None,           # None = procura o claude.exe da extensão do VS Code
    "claude_modelo": None,        # None = o padrão da conta
    "claude_timeout_s": 1200,
    # retenção
    "audio_reter_dias": 30,
    "publicacao_reter_dias": 90,
    # ao vivo (R9)
    "ao_vivo": False,
    "ao_vivo_janela_s": 30,
    # intervencionista (22/10/2026, ARQUITETURA §22): ligado na janela, reunião a reunião (nunca daqui).
    # Estes são só os limites; o resto dos padrões está em intervencionista.PADRAO.
    "intervencionista": {"max_chamadas": 20, "intervalo_min_s": 45},
    # daily da Parresia (19/10/2026, docs/ARQUITETURA.md §21): fora de toda medição; quem falou sai
    # da diarização com parâmetros próprios + a rodada ("Rogério, e você?"), sem digitar nomes.
    # A equipe é o universo de nomes da rodada e entra como vocabulário do Whisper. Lista inicial
    # tirada da daily de 09/10 (43:53, a lista de contas do Vértice Suite) e das memórias: o Pedro
    # completa UMA vez no config.json.
    "daily_equipe": ["Otávio", "Mauro", "Rogério", "Caio", "Téo", "Augusto", "Davi",
                     "Helena", "Vítor", "Raul", "Breno"],
    # PALPITE até calibrar com `atas.py calibrar <id> --daily` numa daily real de 1 h: o teto da
    # reunião normal (≥5% da fala e ≥20 s) apagaria quem fala 1 min numa daily de 1 h com 8 pessoas.
    "daily_diar": {"max_falantes": 12, "min_fatia": 0.015, "min_segundos": 15},
    # acima disso a daily é estruturada em blocos (a reunião normal usa estruturar_blocos_acima_min)
    "daily_blocos_acima_min": 100,
    # frentes que o Pedro acompanha: a fala que cita um card ou uma palavra delas vai ao Claude como
    # lista obrigatória, e card citado que não virou item vira lacuna "menção não tratada"
    "frentes_rastreadas": [
        {"nome": "Frota WP",
         "palavras": ["frota", "MainWP", "wp-log1n", "file manager", "contas plantadas",
                      "segurança dos sites", "malware"],
         "cards": ["SUP-953", "SUP-954", "SUP-955", "SUP-956", "SUP-957", "SUP-958", "SUP-959"]},
    ],
}


def carregar(caminho=CONFIG):
    cfg = dict(PADROES)
    p = pathlib.Path(caminho)
    if p.exists():
        dado = json.loads(p.read_text(encoding="utf-8"))
        cfg.update({k: v for k, v in dado.items() if not k.startswith("_")})
    # compatibilidade: o config de antes da v2 tinha "model": "small" fixo, que
    # desperdiça a GPU. "small" continua valendo se for escolha explícita nova.
    return cfg


def pode_publicar(cfg):
    return bool(cfg.get("worker_url") and cfg.get("upload_token"))


def _versao(caminho):
    import re
    m = re.search(r"claude-code-(\d+)\.(\d+)\.(\d+)", caminho)
    return tuple(int(x) for x in m.groups()) if m else (0, 0, 0)


def claude_cli(cfg):
    """Caminho do claude.exe: config → PATH → extensão do VS Code mais nova."""
    if cfg.get("claude_cli") and pathlib.Path(cfg["claude_cli"]).exists():
        return cfg["claude_cli"]
    achado = shutil.which("claude")
    if achado:
        return achado
    padrao = os.path.join(os.path.expanduser("~"), ".vscode", "extensions",
                          "anthropic.claude-code-*", "resources", "native-binary", "claude.exe")
    candidatos = sorted(glob.glob(padrao), key=_versao)
    return candidatos[-1] if candidatos else None


# --- contas do Claude Code -------------------------------------------------------------------
# Em 27/11/2026 duas atas ficaram sem estrutura porque a conta padrão bateu o limite semanal
# ("You've hit your weekly limit"), com outra conta logada e livre na mesma máquina
# (~/.claude-conta2). Desde então o claude -p tenta a próxima conta quando a atual não pode responder.
# Em 08/12/2026 a ata das 09:00 ficou sem estrutura do mesmo jeito: o login da conta padrão venceu
# ("Failed to authenticate: this login reached its time limit… Run `claude auth login`") e esse aviso
# não estava na lista, então a outra conta nem foi tentada.

_SEM_VAGA = ("hit your", "usage limit", "weekly limit", "limit reached", "please run /login",
             "invalid api key", "credit balance", "failed to authenticate", "claude auth login")


def contas_claude(cfg):
    """Pastas de configuração do Claude Code a tentar, na ordem. "" é a conta padrão (~/.claude).
    Vem de 'claude_config_dirs' no config.json; sem a chave, a padrão e depois toda
    ~/.claude-conta* que tenha login."""
    if cfg.get("claude_config_dirs"):
        return [str(p) for p in cfg["claude_config_dirs"]]
    casa = pathlib.Path.home()
    outras = sorted(str(p) for p in casa.glob(".claude-conta*") if (p / ".credentials.json").exists())
    return [""] + outras


def _sem_vaga(saida):
    """True se a resposta do claude -p é a conta dizendo que não pode atender (limite ou login)."""
    try:
        dado = json.loads(saida)
    except (json.JSONDecodeError, TypeError):
        return False
    if not isinstance(dado, dict) or not dado.get("is_error"):
        return False
    texto = str(dado.get("result") or "").lower()
    return any(m in texto for m in _SEM_VAGA)


def rodar_claude(cmd, cfg, log=print, **kw):
    """subprocess.run do claude -p, conta por conta: se a conta responde limite ou falta de login e
    há outra, tenta a outra. Devolve o resultado da última tentativa (quem chama trata o erro)."""
    import subprocess
    contas = contas_claude(cfg)
    r = None
    for i, pasta in enumerate(contas):
        env = dict(os.environ)
        if pasta:
            env["CLAUDE_CONFIG_DIR"] = pasta
        else:
            env.pop("CLAUDE_CONFIG_DIR", None)
        r = subprocess.run(cmd, env=env, **kw)
        if i + 1 < len(contas) and _sem_vaga(r.stdout.decode("utf-8", "replace") if r.stdout else ""):
            log(f"  conta do Claude {'padrão' if not pasta else pathlib.Path(pasta).name} sem vaga "
                f"(limite ou login); tentando {pathlib.Path(contas[i + 1]).name or 'a padrão'}…")
            continue
        break
    return r

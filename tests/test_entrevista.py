# -*- coding: utf-8 -*-
"""Modo entrevista (09/12/2026, ARQUITETURA §23): corte por pausa do ao vivo, filtro de pergunta, turnos
do entrevistador, Claude vivo falso e o registro. Sem GPU, sem Claude de verdade, sem Tk."""
import threading
import time

import numpy as np
import pytest

import ao_vivo
import entrevista
import intervencionista as iv
from sessao import Sessao

SR = ao_vivo.SR
CFG = {"meu_nome": "Pedro"}


def s_(seg):
    return int(seg * SR)


# ── ao_vivo.cortar_por_pausa ────────────────────────────────────────────────
def test_sem_fala_curto_nao_consome_nada():
    assert ao_vivo.cortar_por_pausa(s_(0.5), []) == (0, None, False)


def test_sem_fala_longo_descarta_o_silencio_e_guarda_um_resto():
    consumir, trecho, falando = ao_vivo.cortar_por_pausa(s_(3), [])
    assert trecho is None and falando is False
    assert consumir == s_(3) - s_(0.3)              # 0,3 s ficam: a próxima fala pode começar ali


def test_sem_fala_no_fechamento_consome_tudo():
    assert ao_vivo.cortar_por_pausa(s_(0.5), [], final=True) == (s_(0.5), None, False)
    assert ao_vivo.cortar_por_pausa(s_(3), [], final=True) == (s_(3), None, False)


def test_fala_com_pausa_corta_e_devolve_o_trecho_com_folga():
    falas = [{"start": s_(0.5), "end": s_(1.5)}]
    consumir, trecho, falando = ao_vivo.cortar_por_pausa(s_(2.5), falas)       # 1 s de silêncio >= 0,55
    assert falando is False
    assert trecho == (s_(0.5) - ao_vivo._BORDA, s_(1.5) + ao_vivo._BORDA)
    assert consumir == trecho[1]                    # o pendente recomeça logo depois da fala


def test_fala_no_comeco_do_trecho_nao_tem_inicio_negativo():
    _, trecho, _ = ao_vivo.cortar_por_pausa(s_(2), [{"start": 100, "end": s_(1)}])
    assert trecho[0] == 0


def test_fala_sem_pausa_ainda_espera():
    falas = [{"start": s_(0.5), "end": s_(1.5)}]
    assert ao_vivo.cortar_por_pausa(s_(1.75), falas) == (0, None, True)        # 0,25 s de silêncio: ainda fala


def test_pausa_no_limite_exato_fecha():
    falas = [{"start": s_(0.5), "end": s_(1.0)}]
    n = s_(1.0) + int(ao_vivo.PAUSA_S * SR)
    consumir, trecho, falando = ao_vivo.cortar_por_pausa(n, falas)
    assert falando is False and trecho == (s_(0.5) - ao_vivo._BORDA, s_(1.0) + ao_vivo._BORDA) and consumir == trecho[1]
    assert ao_vivo.cortar_por_pausa(n - 1, falas) == (0, None, True)        # uma amostra a menos: ainda espera


def test_fechamento_transcreve_a_fala_mesmo_sem_pausa():
    falas = [{"start": s_(0.5), "end": s_(1.5)}]
    consumir, trecho, falando = ao_vivo.cortar_por_pausa(s_(1.6), falas, final=True)
    assert trecho == (s_(0.5) - ao_vivo._BORDA, s_(1.6)) and consumir == s_(1.6) and falando is False


def test_fala_longa_com_brecha_corta_no_meio_da_maior_brecha():
    falas = [{"start": 0, "end": s_(6)}, {"start": s_(6.2), "end": s_(9)}, {"start": s_(9.4), "end": s_(13)}]
    consumir, trecho, falando = ao_vivo.cortar_por_pausa(s_(13.1), falas)      # 13 s sem pausa de 0,55
    assert falando is True                           # o que sobrou ainda tem voz
    assert consumir == (s_(9) + s_(9.4)) // 2 and trecho == (0, consumir)     # a brecha de 0,4 s, não a de 0,2


def test_fala_longa_sem_brecha_corta_seco():
    falas = [{"start": s_(0.2), "end": s_(13)}]
    n = s_(13.1)
    assert ao_vivo.cortar_por_pausa(n, falas) == (n, (s_(0.2) - ao_vivo._BORDA, n), True)


def test_brecha_nos_3_primeiros_segundos_nao_serve_de_corte():
    # cortar em 1 s deixaria um pedaço de uma palavra e a fala longa inteira de novo no pendente
    falas = [{"start": 0, "end": s_(1)}, {"start": s_(1.4), "end": s_(13)}]
    n = s_(13.1)
    assert ao_vivo.cortar_por_pausa(n, falas) == (n, (0, n), True)


def test_silencio_comprido_antes_da_fala_sai_do_pendente():
    falas = [{"start": s_(2.5), "end": s_(2.8)}]
    consumir, trecho, falando = ao_vivo.cortar_por_pausa(s_(2.9), falas)
    assert trecho is None and falando is True
    assert consumir == s_(2.5) - ao_vivo._BORDA      # a fala continua inteira no pendente, com a folga


# ── o filtro: parece pergunta? ──────────────────────────────────────────────
@pytest.mark.parametrize("txt", [
    "Você já trabalhou com Lambda em produção?",
    "Qual é a diferença entre o DynamoDB e um banco relacional como o PostgreSQL? Quando você usaria cada um?",
    "E sobre testes, como você garante a qualidade do que você entrega?",
    "A gente usa bastante AWS aqui. Como você faria para processar um vídeo de trinta segundos?",
])
def test_pergunta_com_interrogacao_passa(txt):
    assert entrevista.parece_pergunta(txt, "pt", ["Pedro"])


@pytest.mark.parametrize("txt", [
    "me conta um pouco sobre você",
    "Pra começar, me conta um pouco sobre você e sobre o que você faz hoje.",
    "fala um pouco da sua experiência com AWS",
    "você já trabalhou com Lambda em produção",
    "Queria entender a diferença entre SQS e SNS.",
    "Pode me explicar como funciona o Cognito.",
    "Se apresenta pra gente, por favor.",
])
def test_pedido_sem_interrogacao_passa(txt):
    assert entrevista.parece_pergunta(txt, "pt", ["Pedro"])


@pytest.mark.parametrize("txt", [
    "Legal.",
    "Uhum.",
    "A gente trabalha com agricultura de precisão desde 2016.",
    "O elemento pode ser desse tamanho, mas a navegação não, você entendeu?",
    "tá?",
    "Beleza, Pedro?",
    "Obrigado por participar. Eu sou o Fernando, da Phenosync.",
])
def test_conversa_e_tique_nao_passam(txt):
    assert not entrevista.parece_pergunta(txt, "pt", ["Pedro"])


@pytest.mark.parametrize("txt", ["Oi Pedro, tudo bem?", "Bom dia, Pedro, tudo bem?", "Você está me ouvindo bem, Pedro?",
                                 "Tá me ouvindo?", "Consegue me ver?"])
def test_cumprimento_e_teste_de_som_nao_sao_pergunta(txt):
    assert not entrevista.parece_pergunta(txt, "pt", ["Pedro"])


def test_cumprimento_seguido_de_pergunta_de_verdade_passa():
    assert entrevista.parece_pergunta("Oi Pedro, tudo bem? Você já trabalhou com Lambda?", "pt", ["Pedro"])
    assert entrevista.parece_pergunta("Tudo bem. Qual banco você prefere?", "pt", ["Pedro"])
    assert entrevista.parece_pergunta("Tudo bem, e por que você quer trabalhar com a gente aqui?", "pt", ["Pedro"])


def test_tudo_bem_virgula_pergunta_curta_deveria_passar():
    assert entrevista.parece_pergunta("Tudo bem, qual banco você prefere?", "pt", ["Pedro"])


@pytest.mark.parametrize("txt", ["Tell me about yourself.", "Have you worked with Lambda in production",
                                 "What is the difference between SQS and SNS"])
def test_pedido_em_ingles_passa_com_idioma_en(txt):
    assert entrevista.parece_pergunta(txt, "en")


@pytest.mark.parametrize("txt", ["E sobre testes, como você garante a qualidade do que você entrega",
                                 "Por que você quer essa vaga",
                                 "Qual é a sua pretensão salarial"])
def test_interrogativo_sem_ponto_de_interrogacao_deveria_passar(txt):
    assert entrevista.parece_pergunta(txt, "pt", ["Pedro"])


# ── calibração com a 1ª entrevista real (09/12/2026): as frases como o ao vivo as escreveu ──
@pytest.mark.parametrize("txt", [
    "Então, esse é um tipo de barra que a gente usa. Tá vendo essa barra aqui de alumínio?",
    "É longe de ti, né, cara?",
    "Eu e o Vini fomos pra lá em outubro, acho que foi, né Vini?",
    "Às vezes 50, tem muitos lotes que é 50 também, né, Vini?",
    "Ok? Ah não, show de bola Hum?",
    "Tá escutando bem aí, Pedro?",
    "e também como ele faz em uma hora a gente consegue contar todos os dias essas plantas",
    "Eu só sei como agrônomo, só sei o que precisa fazer, o que o agrônomo precisa",
    "Como o nosso sistema ele funciona, ele tem uma movimentação mecânica muito grande",
    "tu tem meu WhatsApp, qualquer coisa, tu manda mensagem",
])
def test_ruido_da_entrevista_real_nao_passa(txt):
    assert not entrevista.parece_pergunta(txt, "pt", ["Pedro"])


@pytest.mark.parametrize("txt", [
    "Tu tem algum contato com o Agro então?",
    "E que informação o pessoal busca?",
    "Ah, e qual que é o objetivo dessa aplicação?",
    "e da parte de desenvolvimento de IoT, ali pensando em Python? Já chegou a lidar com alguma coisa?",
    "se tu quiser começar introduzindo-te aí, como tu chegou até aqui também, os principais desafios que tu pegou",
    "já chegou a lidar com esses pipelines, como foi",
    "o que que tu chegou a mexer já Pedro",
])
def test_perguntas_da_entrevista_real_passam(txt):
    assert entrevista.parece_pergunta(txt, "pt", ["Pedro"])


@pytest.mark.parametrize("txt", [
    "é um lote excelente. E como o pessoal sabe se está acima de 95, se está abaixo de 95?",
    "Quantas unidades vai aqui dentro, Vini? Nessa estufa aqui, tu sabe?",
    "A gente tem várias stacks também. Como é que funciona a estrutura? Tudo em microsserviço.",
    "Quando a gente compra, compra e vai montando. Qual é o segredo? É a lente.",
])
def test_no_monologo_pergunta_retorica_nao_passa(txt):
    assert not entrevista.parece_pergunta(txt, "pt", ["Pedro"], so_dirigida=True)


def test_a_mesma_retorica_fora_do_monologo_e_pergunta():
    assert entrevista.parece_pergunta("E como o pessoal sabe se está acima de 95, se está abaixo de 95?", "pt", ["Pedro"])


@pytest.mark.parametrize("txt", [
    "não tem nada de monolito aqui. Em relação às responsabilidades ali de QA, Pedro, quais são suas principais "
    "responsabilidades ali?",
    "eu não tô vendo aqui no seu currículo. Já chegou a desenvolver modelo utilizando algum framework específico ou "
    "nessa parte tu não chegou a mexer?",
    "isso aqui é uma estufa agrícola. Você já viu uma estufa alguma vez na vida?",
    "se tu quiser começar introduzindo-te aí, como tu chegou até aqui também, os principais desafios que tu pegou",
    "Eu não sei se você tem alguma dúvida, Pedro, em relação à empresa",
    "E por isso que a gente chegou em ti aí, Pedro. Beleza? Então, pode falar",
])
def test_no_monologo_pergunta_feita_a_ele_passa(txt):
    assert entrevista.parece_pergunta(txt, "pt", ["Pedro"], so_dirigida=True)


def test_dirigida_e_segunda_pessoa_ou_o_nome():
    assert entrevista.dirigida("qual que é o teu conhecimento", ["Pedro"])
    assert entrevista.dirigida("O que acha disso, Pedro?", ["Pedro"])
    assert not entrevista.dirigida("E como o pessoal sabe se está acima de 95?", ["Pedro"])


# ── limpar, termos e mensagem ───────────────────────────────────────────────
@pytest.mark.parametrize("linha", [
    "Não é pergunta para mim; \"bom dia\" e cumprimento",
    "Conversa de apresentação e localização; nada para responder agora",
    "Pergunta pessoal sobre experiência de campo; só ele responde",
    "Pergunta aberta: me apresentar e dizer por que estou aqui",
    "Não está no currículo; o nome da empresa não consta no dossiê",
    "Diga: é uma empresa de automação e robótica da região",
    "Pergunte o que roda em Lambda e o que roda em EC2",
    "Se perguntarem: \"Não sei dizer quem acessa\"",
    "Contato com agro: sem projeto de campo no currículo; não diga experiência",
    "Ligue ao Rufus: automação com IAM e OIDC",
    "Estágio em 2024, efetivação em jun/2025 até fev/2026; Pedro tem 20 anos",
])
def test_linha_que_nao_e_fala_dele_nao_vai_para_a_tela(linha):
    """Todas saíram no painel na entrevista de 09/12: comentário, instrução e terceira pessoa."""
    assert entrevista.nao_e_fala(linha, "Pedro")
    assert entrevista.limpar("• " + linha, "Pedro") == ""


@pytest.mark.parametrize("linha", [
    "Uso Claude Code no dia a dia, com revisão antes de produção",
    "Conta de emergência: plântulas nascidas sobre sementes semeadas",
    "O que roda em Lambda e o que roda em EC2 hoje?",
    "Kubernetes ainda não usei; conheço o conceito",
    "Modbus TCP e MQTT no Ware IoT, publicado na Play",
])
def test_fala_dele_fica(linha):
    assert not entrevista.nao_e_fala(linha, "Pedro")


def test_limpar_tira_so_a_linha_ruim_e_completa_com_a_seguinte():
    bruto = ("• Não está no currículo; o nome da empresa não consta no dossiê\n• Celiware, de São Paulo\n"
             "• Diga: posso mandar pelo chat\n• Automação industrial\n• Cliente desde 2025")
    assert entrevista.limpar(bruto, "Pedro") == "• Celiware, de São Paulo\n• Automação industrial\n• Cliente desde 2025"
    assert entrevista.limpar_cru(bruto).count("\n") == 2 and "dossiê" in entrevista.limpar_cru(bruto)


def test_mensagem_de_turno_comprido_separa_o_que_vinha_antes_da_pergunta():
    antes = " ".join(["a gente tem várias stacks e tudo em microsserviço"] * 8)
    foco = "Em relação a QA, Pedro, quais são suas principais responsabilidades?"
    turno = {"t": 100, "texto": antes + " " + foco, "foco": foco}
    linhas = entrevista.mensagem([], turno, "Pedro").splitlines()
    assert linhas[0] == f"O entrevistador vinha dizendo [01:40]: {antes}"
    assert linhas[-1] == f"PERGUNTA AGORA, Entrevistador: {foco}"
    curto = {"t": 100, "texto": "Beleza. " + foco, "foco": foco}
    assert entrevista.mensagem([], curto, "Pedro") == f"PERGUNTA AGORA [01:40], Entrevistador: Beleza. {foco}"


def test_ler_dossie_junta_o_base_antes_da_vaga(tmp_path):
    (tmp_path / "base.md").write_text("QUEM-E-ELE\n", encoding="utf-8")
    cfg = {"entrevista": {"dossie": str(tmp_path / "vaga.md")}}
    assert entrevista.ler_dossie(cfg)[0] == "QUEM-E-ELE"                 # só o base: já serve
    (tmp_path / "vaga.md").write_text("A-VAGA\n", encoding="utf-8")
    assert entrevista.ler_dossie(cfg)[0] == "QUEM-E-ELE\n\nA-VAGA"


def test_limpar_normaliza_marcadores_e_corta_em_3_linhas():
    bruto = "- Lambda em produção ainda não\n* Mesmo modelo no Cloudflare Workers\n\n• Curso de CDK em 04/12\nquarta linha"
    assert entrevista.limpar(bruto) == ("• Lambda em produção ainda não\n• Mesmo modelo no Cloudflare Workers\n"
                                        "• Curso de CDK em 04/12")


@pytest.mark.parametrize("txt", ["—", " — ", "-", "–", "", None])
def test_limpar_de_nao_era_pergunta_fica_vazio(txt):
    assert entrevista.limpar(txt) == ""


def test_limpar_texto_parcial_de_uma_linha_ganha_marcador():
    assert entrevista.limpar("Lambda é função sob dem") == "• Lambda é função sob dem"


def test_termos_do_dossie_le_a_linha_termos_e_junta_os_do_config():
    dossie = "# Dossiê\n\nTermos: Phenosync, FastAPI, AWS, Lambda, fastapi.\n\n## A vaga\n- Termos de uso não é a linha\n"
    assert entrevista.termos_do_dossie(dossie, ["CDK", "aws"]) == ["CDK", "aws", "Phenosync", "FastAPI", "Lambda"]
    assert entrevista.termos_do_dossie("", []) == []
    assert entrevista.termos_do_dossie("- **Termos**: Cognito, DynamoDB") == ["Cognito", "DynamoDB"]
    assert len(entrevista.termos_do_dossie("Termos: " + ", ".join(f"t{i}" for i in range(100)))) == 60


def test_ler_dossie_sem_arquivo_devolve_vazio(tmp_path):
    texto, caminho = entrevista.ler_dossie({"entrevista": {"dossie": str(tmp_path / "nao-existe.md")}})
    assert texto == "" and caminho.name == "nao-existe.md"
    (tmp_path / "d.md").write_text("\nTermos: AWS\n", encoding="utf-8")
    assert entrevista.ler_dossie({"entrevista": {"dossie": str(tmp_path / "d.md")}})[0] == "Termos: AWS"


def test_sistema_leva_o_dossie_e_as_regras():
    txt = entrevista.sistema("Pedro", "FATO-DO-DOSSIE")
    assert "FATO-DO-DOSSIE" in txt and "SÓ o que está no DOSSIÊ" in txt and "responda só: —" in txt
    assert "sem dossiê" in entrevista.sistema("Pedro", "")


def test_mensagem_traz_o_contexto_com_os_nomes_e_a_pergunta():
    ctx = [{"t": 0, "rotulo": "Participante", "texto": "Oi Pedro."}, {"t": 2, "rotulo": "Você", "texto": "Oi, tudo bem."}]
    turno = {"t": 31.4, "texto": "Você já usou Lambda?"}
    msg = entrevista.mensagem(ctx, turno, "Pedro")
    assert msg.splitlines() == ["Transcrição desde a última mensagem:", "[00:00] Entrevistador: Oi Pedro.",
                                "[00:02] Pedro: Oi, tudo bem.", "",
                                "PERGUNTA AGORA [00:31], Entrevistador: Você já usou Lambda?"]
    so = entrevista.mensagem([], turno, "Pedro")
    assert so == "PERGUNTA AGORA [00:31], Entrevistador: Você já usou Lambda?"
    forcada = entrevista.mensagem([], turno, "Pedro", forcar=True)
    assert forcada.startswith(so) and "pediu ajuda" in forcada and "não devolva —" in forcada


def test_config_padrao_e_sobreposicao():
    assert entrevista.config({})["modelo"] == "haiku" and entrevista.config({})["silencio_s"] == 0.8
    assert entrevista.config({"entrevista": {"modelo": "sonnet"}})["modelo"] == "sonnet"
    assert entrevista.config(None)["atalho"] == "ctrl+alt+r"


# ── a thread: turnos, portões e registro (ao vivo e Claude falsos) ──────────
class AoVivoFalso:
    def __init__(self):
        self.linhas = []
        self.falando = {"mic": False, "loop": False}
        self.silencio = 5.0
        self.pronto = threading.Event()
        self.pronto.set()
        self.erro = None

    def linhas_desde(self, n):
        return list(self.linhas[n:])

    def silencio_s(self, nome="loop"):
        return 0.0 if self.falando.get(nome) else self.silencio

    def disse(self, t, fim, rotulo, texto, ha_s=2.0):
        self.linhas.append({"t": float(t), "fim": float(fim), "fim_em": time.time() - ha_s, "rotulo": rotulo,
                            "texto": texto, "escrito_em": time.time(), "transcrever_s": 0.3})


class ClaudeFalso:
    conta = "x"

    def __init__(self, respostas=None, erro=None):
        self.respostas = list(respostas or [])
        self.erro = erro
        self.recebidas = []
        self.fechado = False

    def vivo(self):
        return True

    def abrir(self):
        raise AssertionError("o falso já está vivo: abrir() não deveria ser chamado")

    def perguntar(self, texto, parcial=None, timeout=25):
        self.recebidas.append(texto)
        if self.erro:
            raise RuntimeError(self.erro)
        resp = self.respostas.pop(0) if self.respostas else "• resposta direta\n• prova do projeto"
        if parcial:
            parcial(resp[:len(resp) // 2])
            parcial(resp)
        return {"texto": resp, "primeiro_s": 0.5, "segundos": 1.0, "custo_usd": 0.001 * len(self.recebidas)}

    def fechar(self):
        self.fechado = True


@pytest.fixture
def sessao(raiz):
    return Sessao.criar("entrevista phenosync", "carreira", "", ["Fernando"], raiz=raiz)


def montar(sessao, claude=None, cfg=None):
    av, eventos = AoVivoFalso(), []
    claude = claude or ClaudeFalso()
    ev = entrevista.Entrevista(sessao, cfg or dict(CFG), av, ao_evento=eventos.append, claude=claude)
    return ev, av, claude, eventos


def tipos(eventos):
    return [e["tipo"] for e in eventos]


Q1 = "Você já trabalhou com Lambda em produção?"


def test_pergunta_com_o_entrevistador_calado_chama_uma_vez_e_mostra(sessao):
    ev, av, claude, eventos = montar(sessao)
    av.disse(10, 14, "Participante", Q1)
    item = ev.passo()
    assert len(claude.recebidas) == 1 and Q1 in claude.recebidas[0]
    assert item["evento"] == "entrevista" and item["mostrado"] is True and item["origem"] == "auto"
    assert item["resposta"] == "• resposta direta\n• prova do projeto"
    assert tipos(eventos) == ["ouvindo", "pensando", "parcial", "parcial", "final", "estado"]
    final = next(e for e in eventos if e["tipo"] == "final")
    assert final["id"] == 1 and final["pergunta"] == Q1 and final["t"] == "00:10" and final["texto"] == item["resposta"]
    assert eventos[-1] == {"tipo": "estado", "texto": "Ouvindo", "erro": False}
    assert ev.respostas == 1 and ev.chamadas == 1 and ev.ultimo is item


def test_a_mesma_pergunta_nao_chama_de_novo(sessao):
    ev, av, claude, eventos = montar(sessao)
    av.disse(10, 14, "Participante", Q1)
    ev.passo()
    n = len(eventos)
    for _ in range(5):
        assert ev.passo() is None
    assert len(claude.recebidas) == 1 and len(eventos) == n


def test_entrevistador_ainda_falando_nao_chama(sessao):
    ev, av, claude, _ = montar(sessao)
    av.disse(10, 14, "Participante", Q1)
    av.falando["loop"] = True
    assert ev.passo() is None and claude.recebidas == []
    av.falando["loop"] = False
    av.silencio = 0.3                                # calou há menos que silencio_s (0,8)
    assert ev.passo() is None and claude.recebidas == []
    av.silencio = 0.9
    assert ev.passo()["mostrado"] is True and len(claude.recebidas) == 1


def test_turno_que_cresce_chama_de_novo_com_o_mesmo_id(sessao):
    ev, av, claude, eventos = montar(sessao)
    av.disse(10, 14, "Participante", Q1)
    ev.passo()
    av.disse(15, 18, "Participante", "E como foi essa experiência?")
    item = ev.passo()
    assert len(claude.recebidas) == 2
    assert item["pergunta"] == Q1 + " E como foi essa experiência?"
    assert f"Entrevistador: {Q1} E como foi essa experiência?" in claude.recebidas[1]
    finais = [e for e in eventos if e["tipo"] == "final"]
    assert [e["id"] for e in finais] == [1, 1]       # o painel troca a resposta, não empilha outra
    assert ev.passo() is None and len(claude.recebidas) == 2


def test_complemento_de_uma_palavra_nao_refaz_a_resposta(sessao):
    ev, av, claude, _ = montar(sessao)
    av.disse(10, 14, "Participante", Q1)
    ev.passo()
    av.disse(15, 15.5, "Participante", "Né?")
    assert ev.passo() is None and len(claude.recebidas) == 1


def test_pedro_ja_comecou_a_responder_nao_chama(sessao):
    ev, av, claude, _ = montar(sessao)
    av.disse(10, 14, "Participante", Q1)
    av.disse(14.5, 18, "Você", "Já trabalhei sim com isso")
    assert ev.passo() is None and claude.recebidas == []
    assert ev.passo() is None


def test_fala_do_pedro_por_cima_da_pergunta_nao_fecha_o_turno(sessao):
    # eco da chamada no microfone ou ele começando antes do fim: a fala começa ANTES do fim da pergunta
    ev, av, claude, _ = montar(sessao)
    av.disse(10, 14, "Participante", Q1)
    av.disse(11, 13.5, "Você", "você já trabalhou com Lambda em produção")
    assert ev.passo()["mostrado"] is True and len(claude.recebidas) == 1


def test_uhum_do_pedro_no_meio_nao_quebra_o_turno(sessao):
    ev, av, claude, _ = montar(sessao)
    av.disse(10, 14, "Participante", "Então, pra começar, me conta um pouco")
    av.disse(14.2, 14.6, "Você", "Uhum.")
    av.disse(15, 18, "Participante", "sobre a sua experiência com AWS.")
    item = ev.passo()
    assert item["pergunta"] == "Então, pra começar, me conta um pouco sobre a sua experiência com AWS."
    assert len(claude.recebidas) == 1 and "[00:14] Pedro: Uhum." in claude.recebidas[0]


def test_resposta_do_pedro_separa_duas_perguntas(sessao):
    ev, av, claude, eventos = montar(sessao)
    av.disse(10, 14, "Participante", Q1)
    ev.passo()
    av.disse(14.5, 16, "Você", "Em produção ainda não usei.")
    av.disse(17, 20, "Participante", "E com CDK, você já fez deploy?")
    item = ev.passo()
    assert item["pergunta"] == "E com CDK, você já fez deploy?"       # só a segunda, não as duas coladas
    assert [e["id"] for e in eventos if e["tipo"] == "final"] == [1, 2]
    assert "[00:14] Pedro: Em produção ainda não usei." in claude.recebidas[1]


def test_silencio_longo_separa_dois_turnos(sessao):
    ev, av, claude, _ = montar(sessao)
    av.disse(10, 14, "Participante", "A gente usa bastante AWS aqui na empresa.")
    assert ev.passo() is None                        # explicação: não é pergunta
    av.disse(30, 33, "Participante", "Você conhece o Cognito?")
    item = ev.passo()
    assert item["pergunta"] == "Você conhece o Cognito?" and item["t"] == "00:30"
    assert "[00:10] Entrevistador: A gente usa bastante AWS aqui na empresa." in claude.recebidas[0]


def test_explicacao_comprida_que_termina_em_pergunta_passa_e_vai_inteira(sessao):
    ev, av, claude, _ = montar(sessao)
    av.disse(10, 20, "Participante", "A gente faz fenotipagem digital com imagem.")
    av.disse(21, 30, "Participante", "O vídeo sobe do campo e é processado na nuvem.")
    assert ev.passo() is None
    av.disse(31, 35, "Participante", "Como você desenharia esse processamento?")
    item = ev.passo()
    assert item["pergunta"].startswith("A gente faz fenotipagem") and item["pergunta"].endswith("esse processamento?")
    assert item["t"] == "00:10"


def test_turno_curto_ou_sem_cara_de_pergunta_nao_chama(sessao):
    ev, av, claude, _ = montar(sessao)
    av.disse(10, 11, "Participante", "Legal.")
    assert ev.passo() is None
    av.disse(30, 34, "Participante", "A gente trabalha com agricultura de precisão desde 2016.")
    assert ev.passo() is None
    av.disse(60, 61, "Participante", "Tá bom?")     # tique e menos de 4 palavras
    assert ev.passo() is None and claude.recebidas == []


def test_apresentacao_da_empresa_com_pergunta_retorica_nao_chama(sessao):
    """09/12: a apresentação do produto rendeu 14 chamadas em 6 minutos. Turno com mais de `monologo_s`
    só passa pergunta feita a ele."""
    ev, av, claude, _ = montar(sessao)
    av.disse(10, 22, "Participante", "A gente desenvolveu aquele hardware, tem os trilhos e a câmera.")
    av.disse(22.3, 40, "Participante", "São três repetições de cada lote. E como o pessoal sabe se está acima de 95?")
    assert ev.passo() is None and claude.recebidas == []
    av.disse(40.4, 47, "Participante", "Tem que plantar e contar. Tu já viu uma estufa alguma vez na vida, Pedro?")
    item = ev.passo()
    assert item is not None and len(claude.recebidas) == 1
    assert "Tu já viu uma estufa" in claude.recebidas[0]


def test_a_mesma_retorica_em_turno_curto_chama(sessao):
    ev, av, claude, _ = montar(sessao)
    av.disse(10, 14, "Participante", "E como o pessoal sabe se está acima de 95?")
    assert ev.passo() is not None and len(claude.recebidas) == 1


def test_monologo_s_e_configuravel(sessao):
    cfg = {**CFG, "entrevista": {**(CFG.get("entrevista") or {}), "monologo_s": 600}}
    ev, av, claude, _ = montar(sessao, cfg=cfg)
    av.disse(10, 22, "Participante", "A gente desenvolveu aquele hardware, tem os trilhos e a câmera.")
    av.disse(22.3, 40, "Participante", "São três repetições de cada lote. E como o pessoal sabe se está acima de 95?")
    assert ev.passo() is not None


def test_resposta_que_e_so_comentario_nao_aparece_e_fica_no_registro(sessao):
    ev, av, claude, eventos = montar(sessao, ClaudeFalso(
        respostas=["• Pergunta pessoal sobre experiência de campo; só ele responde"]))
    av.disse(10, 14, "Participante", Q1)
    item = ev.passo()
    assert item["mostrado"] is False and item["resposta"] == "" and item["bruto"].startswith("• Pergunta pessoal")
    assert "final" not in tipos(eventos) and tipos(eventos)[-2:] == ["nada", "estado"]
    assert ev.respostas == 0


def test_resposta_com_uma_linha_de_instrucao_mostra_as_outras(sessao):
    ev, av, claude, _ = montar(sessao, ClaudeFalso(
        respostas=["• Lambda em produção ainda não\n• Diga que fez os cursos\n• Workers em produção na Cloudflare"]))
    av.disse(10, 14, "Participante", Q1)
    item = ev.passo()
    assert item["resposta"] == "• Lambda em produção ainda não\n• Workers em produção na Cloudflare"
    assert item["mostrado"] is True and "Diga que" in item["bruto"]


def test_resposta_travessao_vira_evento_nada_e_nada_e_mostrado(sessao):
    ev, av, claude, eventos = montar(sessao, ClaudeFalso(respostas=["—"]))
    av.disse(10, 14, "Participante", "Como é que funciona o almoço aqui? A gente sai meio-dia, vida de escritório.")
    item = ev.passo()
    assert item["mostrado"] is False and item["resposta"] == "" and item["sabe"] is False
    assert "final" not in tipos(eventos) and {"tipo": "nada", "id": 1} in eventos
    assert all(e.get("texto") == "" for e in eventos if e["tipo"] == "parcial")      # o "—" nunca vai para a tela
    assert ev.respostas == 0 and ev.chamadas == 1
    assert ev.passo() is None and len(claude.recebidas) == 1                          # e não pergunta de novo


@pytest.mark.parametrize("resp", ["—.", "— (não é pergunta)"])
def test_travessao_com_enfeite_tambem_deveria_ser_nada(sessao, resp):
    ev, av, claude, _ = montar(sessao, ClaudeFalso(respostas=[resp]))
    av.disse(10, 14, "Participante", Q1)
    item = ev.passo()
    assert item is not None and len(claude.recebidas) == 1          # chegou ao Claude: o defeito é só o que vem depois
    assert item["mostrado"] is False


def test_pedir_agora_forca_mesmo_sem_cara_de_pergunta(sessao):
    ev, av, claude, eventos = montar(sessao)
    av.disse(10, 14, "Participante", "A gente trabalha com agricultura de precisão desde 2016.")
    assert ev.passo() is None and claude.recebidas == []
    ev.pedir_agora()
    item = ev.passo()
    assert item["origem"] == "atalho" and item["mostrado"] is True
    assert "pediu ajuda" in claude.recebidas[0] and "final" in tipos(eventos)
    assert ev.passo() is None and len(claude.recebidas) == 1          # o pedido vale uma vez


def test_pedir_agora_vale_mesmo_com_ele_falando_e_o_pedro_ja_respondendo(sessao):
    ev, av, claude, _ = montar(sessao)
    av.disse(10, 14, "Participante", Q1)
    av.disse(14.5, 18, "Você", "Então, deixa eu pensar aqui")
    av.falando["loop"] = True
    assert ev.passo() is None
    ev.pedir_agora()
    assert ev.passo()["origem"] == "atalho" and Q1 in claude.recebidas[0]


def test_pedir_agora_refaz_a_resposta_do_mesmo_turno_com_o_mesmo_id(sessao):
    ev, av, claude, eventos = montar(sessao)
    av.disse(10, 14, "Participante", Q1)
    ev.passo()
    ev.pedir_agora()
    ev.passo()
    assert len(claude.recebidas) == 2 and [e["id"] for e in eventos if e["tipo"] == "final"] == [1, 1]


def test_pedir_agora_sem_nenhuma_fala_do_outro_lado_nao_quebra(sessao):
    ev, av, claude, _ = montar(sessao)
    ev.pedir_agora()
    assert ev.passo() is None and claude.recebidas == []
    av.disse(1, 3, "Você", "Alô, alguém me ouve aí?")
    ev.pedir_agora()
    assert ev.passo() is None and claude.recebidas == []
    av.disse(10, 14, "Participante", "A gente trabalha com agricultura de precisão desde 2016.")
    assert ev.passo() is None                        # o pedido antigo não ficou guardado


def test_erro_do_claude_registra_tenta_de_novo_uma_vez_e_nao_entra_em_laco(sessao):
    ev, av, claude, eventos = montar(sessao, ClaudeFalso(erro="sem resposta em 25 s"))
    av.disse(10, 14, "Participante", Q1)
    primeiro = ev.passo()
    assert "sem resposta em 25 s" in primeiro["erro"] and primeiro["mostrado"] is False
    assert {"tipo": "nada", "id": 1} in eventos and eventos[-1]["tipo"] == "estado" and eventos[-1]["erro"] is True
    segundo = ev.passo()                             # a rodada seguinte tenta de novo
    assert segundo is not None and "erro" in segundo
    for _ in range(10):
        assert ev.passo() is None                    # e para: duas chamadas, não um laço
    assert len(claude.recebidas) == 2 and ev.chamadas == 2 and ev.respostas == 0
    reg = iv.ler_registro(sessao)
    assert [r["evento"] for r in reg] == ["entrevista", "entrevista"] and all(r.get("erro") for r in reg)
    assert ev.erro.startswith("entrevista: RuntimeError")


def test_depois_do_erro_a_segunda_tentativa_que_da_certo_mostra_e_limpa_o_erro(sessao):
    claude = ClaudeFalso(erro="o Claude fechou a sessão")
    ev, av, _, eventos = montar(sessao, claude)
    av.disse(10, 14, "Participante", Q1)
    ev.passo()
    claude.erro = None
    item = ev.passo()
    assert item["mostrado"] is True and ev.erro is None and ev.respostas == 1
    assert eventos[-1] == {"tipo": "estado", "texto": "Ouvindo", "erro": False}
    assert [e["id"] for e in eventos if e["tipo"] in ("nada", "final")] == [1, 2]


def test_erro_na_pergunta_que_cresceu_deveria_tentar_de_novo(sessao):
    claude = ClaudeFalso()
    ev, av, _, _ = montar(sessao, claude)
    av.disse(10, 14, "Participante", Q1)
    ev.passo()
    av.disse(15, 18, "Participante", "E como foi essa experiência?")
    claude.erro = "sem resposta em 25 s"
    assert "erro" in ev.passo()
    claude.erro = None
    item = ev.passo()
    assert item is not None and item["mostrado"] is True


def test_teto_de_chamadas(sessao):
    ev, av, claude, eventos = montar(sessao, cfg={**CFG, "entrevista": {"max_chamadas": 1}})
    av.disse(10, 14, "Participante", Q1)
    assert ev.passo()["mostrado"] is True
    av.disse(15, 25, "Você", "Em produção ainda não, só em curso.")
    av.disse(40, 44, "Participante", "E com DynamoDB, você já modelou alguma tabela?")
    assert ev.passo() is None and len(claude.recebidas) == 1
    assert eventos[-1]["tipo"] == "estado" and eventos[-1]["erro"] is True and "Teto de 1" in eventos[-1]["texto"]
    n = len(eventos)
    assert ev.passo() is None and len(eventos) == n   # o aviso do teto sai uma vez só


def test_registro_em_intervencoes_jsonl_com_o_atraso(sessao):
    ev, av, claude, _ = montar(sessao)
    av.disse(10, 14, "Participante", Q1, ha_s=2.0)   # a pergunta acabou há 2 s; 1º texto 0,5 s depois de perguntar
    ev.passo()
    reg = iv.ler_registro(sessao)
    assert len(reg) == 1
    r = reg[0]
    assert r["evento"] == "entrevista" and r["versao_prompt"] == entrevista.VERSAO_PROMPT
    assert {"em", "t", "t_s", "pergunta", "resposta", "origem", "chamada", "sabe", "segundos", "primeiro_s",
            "atraso_s", "custo_usd", "modelo", "mostrado"} <= set(r)
    assert r["t"] == "00:10" and r["t_s"] == 10.0 and r["chamada"] == 1 and r["modelo"] == "haiku"
    assert r["primeiro_s"] == 0.5 and r["segundos"] == 1.0
    assert 2.4 <= r["atraso_s"] <= 3.5               # do fim da pergunta ao 1º texto
    assert "enviada" not in r and "linhas" not in r


def test_sem_fim_em_o_atraso_fica_vazio_e_nao_quebra(sessao):
    ev, av, _, _ = montar(sessao)
    av.linhas.append({"t": 10.0, "fim": 14.0, "rotulo": "Participante", "texto": Q1})
    assert ev.passo()["atraso_s"] is None


def test_contexto_vai_uma_vez_so(sessao):
    ev, av, claude, _ = montar(sessao)
    av.disse(0, 1, "Participante", "Oi Pedro, tudo bem?")
    av.disse(2, 4, "Você", "Tudo bem sim, e você?")
    av.disse(10, 14, "Participante", Q1)
    ev.passo()
    assert claude.recebidas[0].splitlines()[:3] == ["Transcrição desde a última mensagem:",
                                                    "[00:00] Entrevistador: Oi Pedro, tudo bem?",
                                                    "[00:02] Pedro: Tudo bem sim, e você?"]
    av.disse(15, 25, "Você", "Em produção ainda não, só em curso.")
    av.disse(40, 44, "Participante", "E com DynamoDB, você já modelou alguma tabela?")
    ev.passo()
    assert "Oi Pedro" not in claude.recebidas[1] and Q1 not in claude.recebidas[1]
    assert "[00:15] Pedro: Em produção ainda não, só em curso." in claude.recebidas[1]


def test_fala_do_pedro_transcrita_depois_entra_no_contexto_seguinte(sessao):
    # o canal do microfone fecha a fala mais tarde: a linha chega com tempo anterior ao da pergunta já respondida
    ev, av, claude, _ = montar(sessao)
    av.disse(10, 14, "Participante", Q1)
    ev.passo()
    av.disse(5, 9, "Você", "Eu trabalho com Python há dois anos.")
    av.disse(14.5, 20, "Você", "Lambda em produção ainda não.")
    av.disse(40, 44, "Participante", "E com DynamoDB, você já modelou alguma tabela?")
    ev.passo()
    assert "[00:05] Pedro: Eu trabalho com Python há dois anos." in claude.recebidas[1]


def test_desde_t_ignora_o_que_foi_dito_antes(sessao):
    av, claude = AoVivoFalso(), ClaudeFalso()
    ev = entrevista.Entrevista(sessao, dict(CFG), av, claude=claude, desde_t=100)
    av.disse(10, 14, "Participante", Q1)
    assert ev.passo() is None and claude.recebidas == []
    av.disse(120, 124, "Participante", "Você conhece o Cognito?")
    assert ev.passo()["t"] == "02:00"


def test_parar_fecha_o_claude(sessao):
    ev, _, claude, _ = montar(sessao)
    ev.parar()
    assert claude.fechado and ev._parar.is_set()


def test_evento_que_quebra_no_painel_nao_derruba_a_resposta(sessao):
    av, claude = AoVivoFalso(), ClaudeFalso()

    def quebra(_e):
        raise RuntimeError("painel fechado")
    ev = entrevista.Entrevista(sessao, dict(CFG), av, ao_evento=quebra, claude=claude)
    av.disse(10, 14, "Participante", Q1)
    assert ev.passo()["mostrado"] is True and len(iv.ler_registro(sessao)) == 1


# ── ClaudeVivo.perguntar com o processo falso (sem subir nada) ───────────────
class _EntradaFalsa:
    """stdin do processo falso: ao receber a mensagem, põe na fila os eventos que o claude devolveria."""

    def __init__(self, fila, eventos):
        self.fila, self.eventos, self.escrito, self.fechada = fila, eventos, [], False

    def write(self, b):
        self.escrito.append(b)

    def flush(self):
        for e in self.eventos:
            self.fila.put(e)

    def close(self):
        self.fechada = True


class _ProcessoFalso:
    def __init__(self, fila, eventos):
        self.stdin = _EntradaFalsa(fila, eventos)
        self.morto = False

    def poll(self):
        return 1 if self.morto else None

    def kill(self):
        self.morto = True


def _delta(txt):
    return {"type": "stream_event", "event": {"type": "content_block_delta", "delta": {"type": "text_delta", "text": txt}}}


def _vivo(tmp_path, eventos):
    c = entrevista.ClaudeVivo({}, tmp_path / "sistema.md")
    c.p = _ProcessoFalso(c.q, eventos)
    return c


def test_claude_vivo_junta_os_pedacos_e_entrega_parciais(tmp_path):
    import json
    c = _vivo(tmp_path, [{"type": "system"}, _delta("• Lambda "), _delta("ainda não"),
                         {"type": "result", "is_error": False, "result": "• Lambda ainda não", "total_cost_usd": 0.002}])
    c.q.put(_delta("sobra da resposta anterior"))    # não é desta pergunta: tem de ser descartada
    parciais = []
    r = c.perguntar("PERGUNTA AGORA: x", parcial=parciais.append, timeout=5)
    assert parciais == ["• Lambda ", "• Lambda ainda não"]
    assert r["texto"] == "• Lambda ainda não" and r["custo_usd"] == 0.002 and r["primeiro_s"] <= r["segundos"]
    enviado = json.loads(c.p.stdin.escrito[0].decode("utf-8"))
    assert enviado == {"type": "user", "message": {"role": "user", "content": [{"type": "text", "text": "PERGUNTA AGORA: x"}]}}
    assert c.p.stdin.escrito[0].endswith(b"\n") and c.vivo()


def test_claude_vivo_sem_pedacos_usa_o_texto_do_resultado(tmp_path):
    c = _vivo(tmp_path, [{"type": "result", "is_error": False, "result": " ok \n", "total_cost_usd": 0.0}])
    assert c.perguntar("teste", timeout=5)["texto"] == "ok"


def test_claude_vivo_erro_de_conta_levanta_e_fecha_a_sessao(tmp_path):
    c = _vivo(tmp_path, [{"type": "result", "is_error": True, "result": "Failed to authenticate: this login reached its time limit"}])
    p = c.p
    with pytest.raises(RuntimeError, match="Failed to authenticate"):
        c.perguntar("teste", timeout=5)
    assert not c.vivo() and p.morto                  # a reabertura tenta a outra conta


def test_claude_vivo_processo_que_fecha_no_meio_levanta_e_fecha(tmp_path):
    c = _vivo(tmp_path, [_delta("• come"), None])
    with pytest.raises(RuntimeError, match="fechou a sessão"):
        c.perguntar("teste", timeout=5)
    assert not c.vivo()


def test_claude_vivo_sem_resposta_estoura_o_tempo_e_fecha(tmp_path):
    c = _vivo(tmp_path, [])
    t0 = time.time()
    with pytest.raises(RuntimeError, match="sem resposta em 0 s"):
        c.perguntar("teste", timeout=0.3)
    assert time.time() - t0 < 3 and not c.vivo()


def test_claude_vivo_fechado_nao_aceita_pergunta(tmp_path):
    c = entrevista.ClaudeVivo({}, tmp_path / "sistema.md")
    with pytest.raises(RuntimeError, match="não está aberta"):
        c.perguntar("teste")
    c.fechar()                                       # fechar duas vezes não quebra


# ── o ao vivo por pausa: fala curta inventada não vira linha (09/12/2026) ───
class _Seg:
    def __init__(self, text, avg_logprob=-0.4, compression_ratio=1.0):
        self.text, self.avg_logprob, self.compression_ratio = text, avg_logprob, compression_ratio


class _ModeloDeFalas:
    def __init__(self, segs):
        self.segs, self.kw = segs, None

    def transcribe(self, x, **kw):
        self.kw = kw
        return iter(self.segs), None


def _av(termos=()):
    return ao_vivo.AoVivo(None, {}, modo="pausa", modelo="x", idioma="pt", hotwords=list(termos))


@pytest.mark.parametrize("texto, logprob", [("e-mail.", -1.2), ("S3RDRISE", -1.23), ("Toothpaste", -1.81)])
def test_fala_curta_com_confianca_baixa_e_descartada(texto, logprob):
    """Medido no áudio da entrevista de 09/12: 13 linhas "e-mail." no canal da chamada, todas abaixo de -1."""
    curta = np.zeros(int(1.5 * ao_vivo.SR), dtype=np.float32)
    assert _av()._transcrever_fala(_ModeloDeFalas([_Seg(texto, logprob)]), curta) == ""


def test_fala_curta_de_verdade_fica():
    curta = np.zeros(int(1.5 * ao_vivo.SR), dtype=np.float32)
    assert _av()._transcrever_fala(_ModeloDeFalas([_Seg("Tu fez", -0.42)]), curta) == "Tu fez"
    assert _av()._transcrever_fala(_ModeloDeFalas([_Seg("Isso aí!", -0.68)]), curta) == "Isso aí!"


def test_e_mail_sozinho_em_fala_curta_e_descartado_mesmo_com_confianca():
    curta = np.zeros(int(1.0 * ao_vivo.SR), dtype=np.float32)
    assert _av()._transcrever_fala(_ModeloDeFalas([_Seg("e-mails.", -0.5)]), curta) == ""
    assert _av()._transcrever_fala(_ModeloDeFalas([_Seg("Me manda por e-mail.", -0.5)]), curta) == "Me manda por e-mail."


def test_fala_comprida_nao_passa_pelo_corte_de_confianca():
    longa = np.zeros(int(6 * ao_vivo.SR), dtype=np.float32)
    m = _ModeloDeFalas([_Seg("qual que é o teu conhecimento em relação a fluxo de CI, CD?", -1.1)])
    assert _av(["CDK"])._transcrever_fala(m, longa).startswith("qual que é o teu conhecimento")
    assert m.kw["hotwords"] == "CDK" and m.kw["temperature"] == 0.0


def test_trecho_repetitivo_continua_descartado():
    longa = np.zeros(int(6 * ao_vivo.SR), dtype=np.float32)
    assert _av()._transcrever_fala(_ModeloDeFalas([_Seg("10, 12, 12, 12, 13", -0.3, 2.9)]), longa) == ""

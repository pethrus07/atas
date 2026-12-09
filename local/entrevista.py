# -*- coding: utf-8 -*-
"""
Modo entrevista (09/12/2026, docs/ARQUITETURA.md §23).

Pedido do Pedro no dia da primeira entrevista com o Ágora: "respostas mais rápidas para responder as
perguntas da entrevista", num painel ao lado do Meet. O intervencionista (§22) não serve para isso: a
resposta dele chega 40 a 60 s depois da fala (janela de 30 s do ao vivo + um `claude -p` novo, com
leitura de arquivos, a cada gatilho) e a pergunta com "você" só dispara depois que o Pedro COMEÇA a
responder. Aqui o caminho inteiro é outro:

    ao vivo no modo "pausa" (ao_vivo.py): a fala do outro lado vira texto ~1 s depois que ele para
      → esta thread junta as falas num TURNO do entrevistador e espera ele calar (`silencio_s`)
      → se o fim do turno parece pergunta ou pedido (filtro sem IA), manda para o Claude
      → Claude em SESSÃO VIVA (um processo só, `--input-format stream-json`), modelo rápido, sem
        ferramentas, com o DOSSIÊ no prompt de sistema: nada de subir processo nem ler arquivo na hora
      → a resposta entra no painel enquanto é escrita: no máximo 3 tópicos curtos
      → Ctrl+Alt+R pede resposta na hora para o que o entrevistador acabou de dizer (o filtro errou)

Regra 3 do CLAUDE.md continua valendo, do jeito que cabe aqui: experiência, número e cargo só saem do
dossiê (nunca "já fiz" o que ele não fez); pergunta técnica o modelo responde com o que sabe. Nunca
fala, nunca envia nada além da própria chamada ao Claude, nunca escreve fora da pasta da sessão. Cada
chamada vai para `intervencoes.jsonl` (evento "entrevista"), com o atraso medido.
"""
import json
import pathlib
import queue
import re
import subprocess
import threading
import time

import ata as _ata
import intervencionista as _iv

VERSAO_PROMPT = "entrevista-2"                         # 09/12: calibrado com a 1ª entrevista real (§23)
BASE = pathlib.Path(__file__).parent
DOSSIE_PADRAO = BASE / "entrevista" / "dossie.md"       # fora do git: é a vida profissional dele
DOSSIE_BASE = "base.md"                                 # ao lado do dossiê: quem ele é, vale para toda vaga
PADRAO = {
    "modelo": "haiku",           # medido em 09/12: 1º texto em ~1 s (sonnet: 2,3 a 4,5 s)
    "esforco": "low",            # sem ele o haiku pensa antes e o 1º texto vai para ~2,5 s
    "idioma": "pt",              # idioma da entrevista (transcrição ao vivo)
    "ao_vivo_modelo": "large-v3-turbo",   # +0,4 s que o small, e entende "CPF, CNPJ" onde o small ouve "CPF100PJ"
    "dossie": None,              # caminho do dossiê; None = local/entrevista/dossie.md
    "max_chamadas": 150,         # teto por entrevista (haiku é barato; o teto é só freio de defeito)
    "silencio_s": 0.8,           # o entrevistador calou há tanto: o turno acabou
    "monologo_s": 20.0,          # turno dele mais comprido que isso é explicação: só passa pergunta feita AO Pedro
    "leitura_s": 0.1,            # de quanto em quanto tempo esta thread olha as falas novas
    "min_palavras": 4,           # turno menor que isso não é pergunta ("Legal.", "Uhum.")
    "timeout_s": 25,             # resposta que passa disso é cortada e a sessão do Claude é refeita
    "atalho": "ctrl+alt+r",      # "responder agora"
    "termos": [],                # termos da vaga para o Whisper acertar (além dos do dossiê)
}
VAZIO = ("—", "-", "–", "")
_BREQUE_S = 8.0                  # silêncio do entrevistador maior que isso separa dois turnos
_TURNO_MAX_S = 90.0


def config(cfg):
    return {**PADRAO, **((cfg or {}).get("entrevista") or {})}


# ── o dossiê e o prompt ─────────────────────────────────────────────────────
def ler_dossie(cfg):
    """(texto, caminho). Sem arquivo, texto vazio: o painel avisa e as respostas saem só do que o
    modelo sabe, sem nada da vida dele. Se houver um `base.md` na mesma pasta, ele vem antes: é a vida
    profissional inteira (todo cliente, todo projeto), que não muda de uma vaga para outra. Na entrevista
    de 09/12 o dossiê foi escrito a partir do currículo e o painel negou o que ele tinha feito fora dele
    ("IoT em produção, ainda não", com o app de IHM por Modbus publicado na Play)."""
    p = pathlib.Path(config(cfg).get("dossie") or DOSSIE_PADRAO).expanduser()
    partes = []
    for arq in (p.with_name(DOSSIE_BASE), p):
        try:
            t = arq.read_text(encoding="utf-8").strip()
        except OSError:
            t = ""
        if t:
            partes.append(t)
    return "\n\n".join(partes), p


def termos_do_dossie(texto, extra=()):
    """Termos técnicos para o Whisper (hotwords): a linha "Termos: a, b, c" do dossiê + os do config."""
    out = [str(x).strip() for x in extra if str(x).strip()]
    for ln in str(texto or "").splitlines():
        m = re.match(r"^\s*(?:[-*]\s*)?\**termos\**\s*:\s*(.+)$", ln, re.I)
        if m:
            out += [x.strip(" .*") for x in m.group(1).split(",") if x.strip(" .*")]
    vistos, final = set(), []
    for t in out:
        if t.lower() not in vistos:
            vistos.add(t.lower())
            final.append(t)
    return final[:60]


def sistema(meu, dossie):
    return "\n".join([
        f"Você é o ponto de apoio de {meu} numa ENTREVISTA DE EMPREGO, ao vivo. Você recebe a transcrição "
        "da conversa aos poucos (é preliminar e pode trazer palavra errada: deduza pelo contexto, "
        f"sobretudo nome de tecnologia) e, a cada PERGUNTA do entrevistador, devolve o que {meu} precisa "
        "para bater o olho e responder bem.",
        "",
        "FORMATO, sempre:",
        "- no máximo 3 linhas, cada uma começando com \"• \";",
        "- CADA LINHA TEM NO MÁXIMO 10 PALAVRAS, uma ideia só. Ele lê de relance, falando com outra pessoa: "
        "linha comprida não serve. Corte artigo e conectivo, fique com o substantivo, o número e o nome da "
        "ferramenta. Se passou de 10, corte a segunda metade;",
        "- a primeira linha é a resposta direta; as outras são a prova (projeto, número, ferramenta) ou o "
        "complemento;",
        "- TODA linha é uma frase que ELE DIZ, em primeira pessoa (\"Lambda em produção ainda não usei\"). "
        f"Nunca instrução para ele (\"diga\", \"pergunte\", \"ligue\", \"se perguntarem\", \"não afirme\"), "
        f"nunca ele em terceira pessoa (\"{meu} tem 20 anos\"), nunca a palavra \"dossiê\", nunca comentário "
        "sobre a pergunta (\"pergunta aberta\", \"pergunta pessoal\");",
        "- quando o entrevistador abre para as perguntas dele, cada linha é uma pergunta pronta para ele "
        "fazer (\"O que roda em Lambda e o que roda em EC2 hoje?\");",
        "- tópicos para ele falar com as palavras dele, não um texto para ler; sem introdução, sem "
        "negrito, sem aspas, sem travessão;",
        "- no idioma da pergunta.",
        "Exemplo de tamanho certo:",
        "• Lambda em produção ainda não; serverless no ar na Cloudflare",
        "• Mesmo modelo: função por evento, banco gerenciado, objetos",
        "• 15 cursos AWS feitos; prova CLF-C02 em fevereiro",
        "",
        "A MENSAGEM traz a transcrição desde a última vez (inclusive o que ele mesmo falou), às vezes o que o "
        "entrevistador \"vinha dizendo\", e por último a PERGUNTA AGORA. Responda à PERGUNTA AGORA; o resto é "
        "contexto.",
        "",
        "REGRAS:",
        "1. Experiência, projeto, cargo, data e número: SÓ o que está no DOSSIÊ. Nunca invente nem aumente. "
        "Se o dossiê diz que ele não fez aquilo, a primeira linha diz o mais próximo que ele fez de verdade e "
        "a segunda, como isso cobre a lacuna. Nunca escreva que ele já usou em produção o que o dossiê não diz.",
        "2. O dossiê não é a vida inteira dele. Só escreva \"ainda não usei\" ou \"não fiz\" para o que o "
        "dossiê NEGA com todas as letras. Assunto que o dossiê não cita: não afirme e não negue; dê a parte "
        "técnica certa (regra 3) ou —. E nunca contradiga o que ele acabou de dizer na transcrição: se ele "
        "contou algo que o dossiê não tem, quem está incompleto é o dossiê.",
        "3. Pergunta técnica ou conceitual (o que é, diferença entre, como funciona, como você faria): "
        "responda certo e direto com o seu conhecimento, e ligue a um projeto do dossiê quando houver.",
        "4. Pergunta pessoal ou de opinião (salário, disponibilidade, por que a vaga, ponto fraco): use o "
        "que o dossiê disser. Se ele não disser, dê a ESTRUTURA da resposta em vez de inventar o "
        "conteúdo.",
        "5. Pergunta curta de continuação (\"e que tipo de máquina é?\", \"qual o objetivo dessa aplicação?\", "
        "\"e quem acessa?\") é sobre o que ELE acabou de falar, não sobre a empresa do entrevistador. Se a "
        "resposta é um detalhe que só ele sabe e o dossiê não tem, responda só: — (não chute com conhecimento "
        "geral). O mesmo para pergunta sobre a vida dele fora do trabalho (\"já viu uma estufa?\", \"conhece "
        "a região?\"): só ele sabe, responda só: —",
        "6. Responda só: — quando o trecho não é pergunta nem pedido PARA ELE: o entrevistador explicando a "
        "empresa, o produto ou a arquitetura deles (mesmo com pergunta no meio, que ele mesmo responde: \"e "
        "como o pessoal sabe? tem que contar\", \"como funciona a nossa estrutura? a gente tem…\"), comentário "
        "de quem está encerrando (\"deu para entender bem o que você já lidou\"), pergunta feita a um colega (\"né, Vini?\"), conversa de chegada (cidade, viagem, "
        "tempo), cumprimento (\"tudo bem?\"), teste de som (\"está me ouvindo?\"), \"está vendo aqui?\", "
        "fechamento (\"do meu lado está tranquilo\", \"a gente volta a conversar\"). Nesses casos a resposta "
        "inteira é o travessão, sozinho: não explique por que não respondeu.",
        "7. Se a pergunta veio cortada e depois continuou, responda de novo, à pergunta completa.",
        "",
        "DOSSIÊ:",
        dossie or "(sem dossiê: responda só o que for técnico; para experiência, dê a estrutura da resposta)",
    ])


_TURNO_LONGO = 60                # palavras: acima disso a pergunta vai separada do que veio antes dela


def mensagem(contexto, turno, meu, forcar=False):
    """O que vai para a sessão a cada pergunta: as falas que ela ainda não viu e o turno do entrevistador.
    Turno comprido vai partido em dois: o que ele vinha dizendo e o FIM (`turno["foco"]`), que é a
    pergunta. Em 09/12 a pergunta ia no fim de um bloco de 600 caracteres e o modelo respondia ao bloco
    ("que tipo de máquina é?" ganhou a descrição do equipamento da empresa)."""
    def quem(f):
        return meu if _iv._e_voce(f["rotulo"]) else "Entrevistador"
    partes = []
    if contexto:
        partes += ["Transcrição desde a última mensagem:",
                   *[f"[{_ata.fmt_t(f['t'])}] {quem(f)}: {f['texto']}" for f in contexto], ""]
    texto, foco = turno["texto"], str(turno.get("foco") or "").strip()
    if foco and foco != texto.strip() and texto.rstrip().endswith(foco) and _palavras(texto) > _TURNO_LONGO:
        partes += [f"O entrevistador vinha dizendo [{_ata.fmt_t(turno['t'])}]: {texto.rstrip()[:-len(foco)].strip()}", ""]
        partes.append(f"PERGUNTA AGORA, Entrevistador: {foco}")
    else:
        partes.append(f"PERGUNTA AGORA [{_ata.fmt_t(turno['t'])}], Entrevistador: {texto}")
    if forcar:
        partes.append(f"({meu} pediu ajuda com isso agora: responda mesmo que não pareça pergunta; não devolva —.)")
    return "\n".join(partes)


# ── o filtro: o fim do turno parece pergunta? ───────────────────────────────
_PEDIDO = {
    "pt": re.compile(
        r"\b(?:me (?:conta|conte|fala|fale|diz|diga|explica|explique|descreve)|(?:conta|conte|fala|fale|falar)"
        r" (?:um pouco|um pouquinho|mais|sobre|pra|para)|pode(?:ria)? (?:me )?(?:falar|contar|explicar|dizer|descrever"
        r"|comentar|apresentar)|consegue me (?:falar|contar|explicar|dizer)"
        r"|(?:voce|tu) consegue (?:falar|contar|explicar|dizer)|que(?:ria|ro) (?:saber|entender|ouvir"
        r"|que voce)|gostaria (?:de saber|de entender|de ouvir|que voce)|explica|explique|descreve|descreva|comenta"
        r"|comente|se apresent\w*|apresent[ae] (?:voce|se)|ja (?:trabalhou|usou|utilizou|teve|mexeu|fez|atuou|lidou)"
        r"|tem experiencia|(?:voce|tu) (?:conhece|usa|usou|trabalha|trabalhou|faria|lidaria|resolveria"
        r"|mexeu|mexe)|diferenca entre|alguma (?:duvida|pergunta)|quer perguntar|fica a vontade"
        # o jeito de perguntar da entrevista de 09/12 (entrevistador do Sul): "tu já chegou a mexer com…",
        # "se tu quiser começar…", "como tu chegou até aqui", "destaca aí o que tu mais mexeu"
        r"|chegou a (?:trabalhar|mexer|usar|utilizar|lidar|fazer|desenvolver|treinar|estudar|ter|ler|ver|olhar)"
        r"|se (?:voce|tu) quiser (?:comecar|falar|contar|apresentar|se apresentar)|(?:pode|quer) comecar"
        r"|destaca|destaque ai|como (?:voce|tu) chegou"
        r"|o que (?:que )?(?:voce|tu) (?:ja |mais )?(?:mexeu|usou|conhece|fez|trabalhou|teve|chegou|foca|busca)"
        r"|principais (?:desafios|responsabilidades))\b"),
    "en": re.compile(
        r"\b(?:tell me|walk me|talk about|describe|explain|could you|can you|would you|have you|do you|did you"
        r"|are you|what is|what's|what are|how do|how did|how would|why did|why do|difference between"
        r"|any questions|introduce yourself)\b"),
}


# cumprimento e teste de som têm "?" e não são pergunta de entrevista (ensaio de 09/12: "Oi Pedro, tudo
# bem?" ganhou resposta no painel)
_CUMPRIMENTO = re.compile(
    r"\b(?:tudo bem|tudo bom|tudo certo|tudo joia|como vai|como voce esta|como esta|bom dia|boa tarde|boa noite"
    r"|me ouv\w+|(?:esta|ta|estao|consegue|conseguem) me (?:ouvindo|ouvir|vendo|ver|escutando|escutar)"
    r"|(?:esta|ta|tas|estao) (?:ouvindo|escutando)(?: bem)?|escutando bem"
    r"|da pra (?:ouvir|ver)|ouvindo bem|how are you|can you hear me)\b")


# a pergunta é PARA ELE: tem segunda pessoa (ou o nome dele, conferido à parte)
_DIRIGIDA = re.compile(r"\b(?:voce|voces|vc|ce|tu|te|ti|contigo|teu|tua|teus|tuas|seu|sua|seus|suas|you|your)\b")
# "tá vendo essa barra aqui?", "consegue ver?": o entrevistador mostrando a tela, não perguntando
_OLHA = re.compile(r"\b(?:ta|tas|esta|estao|consegue|conseguem|da pra|deu pra) (?:vendo|ver|enxergando|enxergar)\b")
# "…, né, Vini?": a confirmação é pedida a um colega (nome que não é o dele depois da tag)
_PARA_OUTRO = re.compile(r"\b(?:n[eé]|hein|viu|sabe|t[aá]|certo)[, ]+([A-ZÀ-Ý][a-zà-ÿ]{2,})\s*\?\s*$")
_VOCATIVO_SOLTO = re.compile(r"(?: (?:cara|velho|mano|meu|rapaz|bicho|irmao|gente|pessoal))+$")
_CONECTIVO = {"e", "mas", "entao", "agora", "ai", "ta", "bom", "beleza", "certo", "ok", "show", "legal", "tipo",
              "assim", "ne", "nao", "ah", "so"}
# sem "?": só o que abre a oração. "como", "quando", "onde" e "o que" sozinhos são conjunção e pronome
# na fala corrida ("como o nosso sistema funciona, ele tem…", "o que a gente faz é…") e por isso só valem
# com segunda pessoa na mesma oração
_INTERROGATIVO = re.compile(r"(?:como|qual|quais|por que|porque voce|o que|que tipo|quando|quanto|quantos|quantas|onde"
                            r"|what|how|why|which|when|where)\b")
_INTERROGATIVO_FORTE = re.compile(r"(?:qual|quais|por que|quem|que tipo|quantos|quantas|como (?:funciona|e que|seria|faz)"
                                  r"|what|why|which|who|how (?:do|does|would|did))\b")


def dirigida(frase, nomes=()):
    """A frase fala COM ele: tem o nome dele ou segunda pessoa ("tu", "você", "teu", "seu")."""
    n = _ata.norm(frase)
    return bool(_DIRIGIDA.search(n)) or any(
        re.search(r"\b" + re.escape(_ata.norm(x)) + r"\b", n) for x in nomes if _ata.norm(x))


def parece_pergunta(texto, idioma="pt", nomes=(), so_dirigida=False):
    """True se o trecho tem uma pergunta de verdade (frase com "?" que não é tique de confirmação nem
    cumprimento) ou um pedido ("me conta…", "fala um pouco sobre…", "já chegou a mexer com…"). Sem IA: é
    o portão do custo e do ruído; o que escapar o Ctrl+Alt+R cobre.

    `so_dirigida` é o modo do MONÓLOGO: o entrevistador está explicando a empresa há um tempo e só passa
    o que é dito a ele (segunda pessoa ou o nome). Na entrevista de 09/12 a apresentação do produto, cheia
    de pergunta retórica ("e como o pessoal sabe se está acima de 95?"), rendeu 14 chamadas em 6 minutos e
    10 respostas inúteis no painel."""
    texto = str(texto or "")

    def serve(p):                                # p é uma frase terminada em "?"
        n = _VOCATIVO_SOLTO.sub("", _ata.norm(p))
        if _palavras(n) < 3 or _iv._TAG_FINAL.search(n):    # "Hum?", "é longe de ti, né, cara?"
            return False
        if re.search(r" (?:hum|hein|ahn|han|ue|opa)$", n):  # "Ah não, show de bola. Hum?" sem o ponto
            return False
        if _CUMPRIMENTO.search(n) and _palavras(_CUMPRIMENTO.sub(" ", n)) <= 3:
            return False                         # "Tudo bem, qual banco você prefere?" não é só cumprimento
        if _OLHA.search(n) and _palavras(n) <= 10:
            return False
        m = _PARA_OUTRO.search(p.strip())
        if m and _ata.norm(m.group(1)) not in {_ata.norm(x) for x in nomes}:
            return False
        return dirigida(p, nomes) if so_dirigida else True
    if any(serve(p) for p in _iv.perguntas_de_verdade(texto, nomes)):
        return True
    padrao = _PEDIDO.get((idioma or "pt")[:2]) or _PEDIDO["pt"]
    if padrao.search(_ata.norm(texto)) and (not so_dirigida or dirigida(texto, nomes)):
        return True
    # o Whisper nem sempre põe o "?": oração que COMEÇA por interrogativo também é pergunta ("Por que você
    # quer essa vaga", "E sobre testes, como você garante a qualidade")
    for frase in re.split(r"[.!?]+", texto):
        for i, oracao in enumerate(re.split(r"[,;:]", frase)):
            pal = _ata.norm(oracao).split()
            while pal and pal[0] in _CONECTIVO:
                pal.pop(0)
            if len(pal) < 4:
                continue
            inicio = " ".join(pal[:3])
            if _INTERROGATIVO.match(inicio) and dirigida(oracao, nomes):
                return True
            if i == 0 and not so_dirigida and _INTERROGATIVO_FORTE.match(inicio):
                return True
    return False


def e_vazio(texto):
    """O Claude disse que não era pergunta: "—", sozinho ou com enfeite ("—.", "— (não é pergunta)")."""
    s = str(texto or "").strip().lstrip("•* ").strip()
    return not s or s[0] in "—–" or s in ("-", "--")


def _palavras(texto):
    return len(str(texto or "").split())


# linhas que não são fala dele e por isso não vão para a tela (todas saíram no painel em 09/12):
# comentário sobre a pergunta ("Não é pergunta para mim", "Pergunta aberta: me apresentar", "o dossiê não
# diz") e instrução ("Diga: é uma empresa…", "Pergunte o que roda em Lambda", "Se perguntarem: …")
_META = re.compile(
    r"^(?:nao e (?:uma )?pergunta|sem pergunta|nada (?:para|a) responder|pergunta(?: (?:aberta|pessoal|retorica|sobre"
    r"|para|de \w+))?\b|conversa de|cumprimento|comentario d|explicacao d|apresentacao da empresa)"
    r"|\bdossie\b|\bso ele responde\b|\bnada (?:para|a) responder\b|\bnao e pergunta\b")
_INSTRUCAO = re.compile(
    r"^(?:diga|pergunte|ligue|responda|fale|cite|mencione|evite|lembre|use|conte)\b"
    r"|^nao (?:diga|afirme|cite|fale|invente)\b|\bse (?:ele |ela |eles )?perguntar(?:em)?\b|\bnao (?:diga|afirme)\b")


def nao_e_fala(linha, meu=None):
    """A linha comenta a pergunta, dá ordem a ele ou fala dele em terceira pessoa, em vez de ser a fala."""
    n = _ata.norm(linha)
    if _META.search(n) or _INSTRUCAO.search(n):
        return True
    m = _ata.norm(meu or "")
    return bool(m) and bool(re.search(r"(?:^|\b)" + re.escape(m) + r" (?:tem|e|fez|faz|usa|usou|nao|ja|trabalh\w+)\b", n))


def _topicos(texto):
    return ["• " + ln for ln in (x.strip().lstrip("•*-–— ").strip() for x in str(texto or "").splitlines()) if ln]


def limpar_cru(texto):
    """Só a forma: até 3 tópicos, cada um numa linha com "• "."""
    return "\n".join(_topicos(texto)[:3])


def limpar(texto, meu=None):
    """A resposta como vai para a tela: até 3 tópicos, cada um numa linha com "• ". "—" (não era
    pergunta) vira texto vazio; linha que não é fala dele (`nao_e_fala`) sai, e se não sobrar nenhuma a
    resposta toda vira vazio."""
    return "\n".join([ln for ln in _topicos(texto) if not nao_e_fala(ln[2:], meu)][:3])


# ── o Claude em sessão viva ─────────────────────────────────────────────────
class ClaudeVivo:
    """Um `claude -p` que fica de pé a entrevista inteira (`--input-format stream-json`): cada pergunta
    é uma mensagem na mesma sessão, sem subir processo, e o texto volta aos pedaços. Medido em
    09/12/2026 (haiku, esforço low, dossiê de ~4 mil tokens): 1º texto em 0,9 a 1,5 s e resposta inteira
    em 1,4 a 2 s, contra 5 a 13 s de um `claude -p` por pergunta com leitura de arquivo.

    A conta é escolhida na abertura: tenta cada uma de `config.contas_claude` até uma responder (em
    08/12 a padrão estava com o login vencido e o intervencionista falhou as 14 chamadas do dia)."""

    def __init__(self, cfg, arquivo_sistema, modelo="haiku", esforco="low"):
        self.cfg = cfg
        self.arquivo_sistema = str(arquivo_sistema)
        self.modelo = modelo
        self.esforco = esforco
        self.p = None
        self.q = queue.Queue()
        self.conta = None
        self.custo_usd = None
        self._trava = threading.Lock()
        self._stderr = []

    def vivo(self):
        return self.p is not None and self.p.poll() is None

    def _subir(self, pasta):
        import os
        import config as _config
        exe = _config.claude_cli(self.cfg)
        if not exe:
            raise RuntimeError("claude.exe não encontrado")
        cmd = [exe, "-p", "--input-format", "stream-json", "--output-format", "stream-json", "--verbose",
               "--include-partial-messages", "--tools", "", "--system-prompt-file", self.arquivo_sistema,
               "--no-session-persistence", "--strict-mcp-config", "--setting-sources", ""]
        if self.modelo:
            cmd += ["--model", str(self.modelo)]
        if self.esforco:
            cmd += ["--effort", str(self.esforco)]
        env = dict(os.environ)
        if pasta:
            env["CLAUDE_CONFIG_DIR"] = pasta
        else:
            env.pop("CLAUDE_CONFIG_DIR", None)
        self.q = queue.Queue()
        self._stderr = []
        self.p = p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                      env=env, cwd=str(pathlib.Path.home()),
                                      creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        fila, erros = self.q, self._stderr

        def ler():
            for ln in p.stdout:
                try:
                    fila.put(json.loads(ln.decode("utf-8", "replace")))
                except ValueError:
                    pass
            fila.put(None)                       # o processo fechou a saída

        def ler_erro():
            for ln in p.stderr:
                erros.append(ln.decode("utf-8", "replace").strip())
                del erros[:-5]
        threading.Thread(target=ler, daemon=True, name="claude-vivo").start()
        threading.Thread(target=ler_erro, daemon=True, name="claude-vivo-erro").start()

    def abrir(self):
        """Sobe a sessão na primeira conta que responde. Devolve o resultado da mensagem de teste."""
        import config as _config
        ultimo = None
        contas = _config.contas_claude(self.cfg)
        if self.conta in contas:                     # a que já respondeu vai primeiro (reabertura no meio)
            contas = [self.conta, *[c for c in contas if c != self.conta]]
        for pasta in contas:
            try:
                self._subir(pasta)
                r = self.perguntar("Teste de ligação antes da entrevista. Responda só: ok", timeout=45)
                self.conta = pasta
                return r
            except Exception as e:
                ultimo = e
                self.fechar()
        raise RuntimeError(f"nenhuma conta do Claude respondeu: {ultimo}")

    def perguntar(self, texto, parcial=None, timeout=25):
        """Manda uma mensagem e espera o fim da resposta. `parcial(texto_ate_agora)` a cada pedaço.
        Devolve {texto, primeiro_s, segundos, custo_usd}. Levanta com o motivo (e fecha a sessão quando
        ela fica em estado desconhecido: quem chama abre de novo)."""
        with self._trava:
            if not self.vivo():
                raise RuntimeError("a sessão do Claude não está aberta")
            while True:                              # sobra de uma resposta anterior não é desta pergunta
                try:
                    if self.q.get_nowait() is None:
                        raise RuntimeError("o Claude fechou a sessão")
                except queue.Empty:
                    break
            msg = {"type": "user", "message": {"role": "user", "content": [{"type": "text", "text": texto}]}}
            t0 = time.time()
            try:
                self.p.stdin.write((json.dumps(msg, ensure_ascii=False) + "\n").encode("utf-8"))
                self.p.stdin.flush()
            except OSError as e:
                self.fechar()
                raise RuntimeError(f"não consegui falar com o Claude: {e}")
            acumulado, primeiro = "", None
            while True:
                falta = t0 + timeout - time.time()
                try:
                    if falta <= 0:
                        raise queue.Empty
                    d = self.q.get(timeout=falta)
                except queue.Empty:
                    self.fechar()
                    raise RuntimeError(f"sem resposta em {timeout:.0f} s")
                if d is None:
                    self.fechar()
                    raise RuntimeError(f"o Claude fechou a sessão: {' | '.join(self._stderr)[-300:]}")
                tipo = d.get("type")
                if tipo == "stream_event":
                    ev = d.get("event") or {}
                    delta = ev.get("delta") or {}
                    if ev.get("type") == "content_block_delta" and delta.get("type") == "text_delta":
                        if primeiro is None:
                            primeiro = time.time() - t0
                        acumulado += delta.get("text") or ""
                        if parcial:
                            try:
                                parcial(acumulado)
                            except Exception:
                                pass
                elif tipo == "result":
                    if d.get("is_error"):
                        self.fechar()                # limite ou login: a reabertura tenta a outra conta
                        raise RuntimeError(f"claude não respondeu: {str(d.get('result'))[:300]}")
                    self.custo_usd = d.get("total_cost_usd")
                    fim = time.time() - t0
                    return {"texto": (acumulado or str(d.get("result") or "")).strip(),
                            "primeiro_s": round(primeiro if primeiro is not None else fim, 2),
                            "segundos": round(fim, 2), "custo_usd": self.custo_usd}

    def fechar(self):
        p, self.p = self.p, None
        if p is None:
            return
        try:
            p.stdin.close()
        except Exception:
            pass
        try:
            p.kill()
        except OSError:
            pass


# ── a thread ────────────────────────────────────────────────────────────────
class Entrevista(threading.Thread):
    """Junta as falas do ao vivo (modo pausa) em turnos do entrevistador, decide quando o turno acabou
    e é pergunta, chama o Claude e entrega os eventos do painel por `ao_evento(dict)`:
        {tipo: "estado", texto, erro}            a linha de estado
        {tipo: "ouvindo", texto}                 a última fala do entrevistador
        {tipo: "pensando"|"parcial"|"final", id, t, pergunta, texto, ...}
        {tipo: "nada", id}                       o Claude disse que não era pergunta
    `av` é o AoVivo (precisa de `linhas_desde`, `falando`, `silencio_s`, `pronto`, `erro`); `claude` é
    injetável (testes)."""

    def __init__(self, sessao, cfg, av, ao_evento=None, claude=None, desde_t=0.0):
        super().__init__(daemon=True, name="entrevista")
        self.s = sessao
        self.cfg = cfg
        self.c = config(cfg)
        self.av = av
        self.ao_evento = ao_evento or (lambda ev: None)
        self.claude = claude
        self.meu = cfg.get("meu_nome", "Pedro")
        self.nomes = [self.meu, *_iv.config(cfg).get("nomes", [])]
        self.desde_t = float(desde_t or 0.0)
        self.falas = []
        self.n = 0
        self.turnos = {}                 # início do turno → {texto, id}: o que já foi perguntado
        self.chamadas = 0
        self.respostas = 0
        self.ultimo = None               # último item registrado
        self.erro = None
        self.sem_dossie = False
        self._id = 0
        self._falhas = {}
        self._parar = threading.Event()
        self._forcar = threading.Event()
        self._estado_txt = None

    # controle de fora
    def pedir_agora(self):
        """Ctrl+Alt+R ou o link do painel: responder já ao que o entrevistador acabou de dizer."""
        self._forcar.set()

    def parar(self):
        self._parar.set()
        c = self.claude
        if c is not None:
            c.fechar()

    def _evento(self, ev):
        try:
            self.ao_evento(ev)
        except Exception:
            pass

    def _estado(self, texto, erro=False):
        if (texto, erro) != self._estado_txt:
            self._estado_txt = (texto, erro)
            self._evento({"tipo": "estado", "texto": texto, "erro": bool(erro)})

    # o Claude
    def _abrir_claude(self):
        if self.claude is None:
            dossie, caminho = ler_dossie(self.cfg)
            self.sem_dossie = not dossie
            arq = self.s.caminho("entrevista-sistema.md")
            arq.write_text(sistema(self.meu, dossie), encoding="utf-8")
            self.claude = ClaudeVivo(self.cfg, arq, self.c.get("modelo"), self.c.get("esforco"))
        if not self.claude.vivo():
            primeira = self.claude.conta is None
            self.claude.abrir()
            if primeira:
                # na medição de 09/12 a primeira pergunta de verdade levou ~4 s e as seguintes ~1 s:
                # o ensaio gasta essa primeira vez antes de a entrevista começar
                try:
                    self.claude.perguntar("PERGUNTA AGORA [00:00], Entrevistador: (ensaio antes de a entrevista "
                                          "começar, não conta) Me fala um pouco sobre você.", timeout=45)
                except Exception:
                    pass

    # os turnos
    def _voce_cheio(self, f):
        return _iv._e_voce(f["rotulo"]) and _palavras(f["texto"]) >= 4

    def _turno(self, forcar=False):
        """O turno aberto do entrevistador: as falas dele desde a última resposta do Pedro, até
        `_BREQUE_S` de silêncio para trás. None se não há, ou se o Pedro já começou a responder (fala
        dele com 4+ palavras que começa DEPOIS do fim da pergunta; fala por cima é "uhum" ou eco)."""
        part = [f for f in self.falas if not _iv._e_voce(f["rotulo"]) and f["t"] >= self.desde_t]
        if not part:
            return None
        ult = part[-1]
        if not forcar and any(self._voce_cheio(f) and f["t"] >= ult["fim"] - 0.2 for f in self.falas):
            return None
        linhas = [ult]
        cheias = [f for f in self.falas if self._voce_cheio(f)]
        for f in reversed(part[:-1]):
            prox = linhas[0]
            if prox["t"] - f["fim"] > _BREQUE_S or ult["fim"] - f["t"] > _TURNO_MAX_S:
                break
            if any(f["fim"] - 0.2 <= v["t"] <= prox["t"] for v in cheias):
                break
            linhas.insert(0, f)
        return {"t": linhas[0]["t"], "fim": ult["fim"], "fim_em": ult.get("fim_em"),
                "texto": " ".join(x["texto"] for x in linhas), "linhas": linhas}

    def passo(self):
        """Uma rodada: lê as falas novas, vê se o turno do entrevistador fechou e é pergunta, e responde.
        Devolve o item registrado ou None."""
        novas = self.av.linhas_desde(self.n)
        self.n += len(novas)
        if novas:
            self.falas += [dict(x) for x in novas]
            self.falas.sort(key=lambda f: f["t"])
            do_outro = [x for x in novas if not _iv._e_voce(x["rotulo"])]
            if do_outro:
                self._evento({"tipo": "ouvindo", "texto": do_outro[-1]["texto"]})
        forcar = self._forcar.is_set()
        if forcar:
            self._forcar.clear()
        turno = self._turno(forcar)
        if turno is None:
            return None
        chave = round(turno["t"], 1)
        ja = self.turnos.get(chave)
        if not forcar:
            novo = turno["texto"][len(ja["texto"]):] if ja and turno["texto"].startswith(ja["texto"]) else turno["texto"]
            if ja and _palavras(novo) < 2:
                return None                              # este turno já foi respondido
            if self.av.falando.get("loop") or self.av.silencio_s("loop") < float(self.c["silencio_s"]):
                return None                              # ele ainda está falando
            # o portão olha o FIM do turno: explicação comprida que termina em pergunta passa; explicação
            # que só tem "como a gente trabalha" no meio, não. E turno comprido (ele está explicando a
            # empresa) só passa pergunta feita ao Pedro: a retórica do meio da apresentação fica de fora
            fim = novo if ja else " ".join(x["texto"] for x in turno["linhas"][-2:])
            monologo = turno["fim"] - turno["t"] > float(self.c["monologo_s"])
            if _palavras(turno["texto"]) < int(self.c["min_palavras"]) or not parece_pergunta(
                    fim, self.c.get("idioma"), self.nomes, so_dirigida=monologo):
                return None
        # o que vai como PERGUNTA AGORA: o fim do turno (3 falas, ou tudo o que é novo se for mais que isso)
        foco = " ".join(x["texto"] for x in turno["linhas"][-3:])
        if ja and turno["texto"].startswith(ja["texto"]) and len(turno["texto"]) - len(ja["texto"]) > len(foco):
            foco = turno["texto"][len(ja["texto"]):].strip()
        turno["foco"] = foco
        if self.chamadas >= int(self.c["max_chamadas"]):
            self._estado(f"Teto de {self.c['max_chamadas']} respostas nesta entrevista", erro=True)
            return None
        return self._responder(turno, chave, ja, forcar)

    def _responder(self, turno, chave, ja, forcar):
        self.chamadas += 1
        if ja:
            ident = ja["id"]
        else:
            self._id += 1
            ident = self._id
        self.turnos[chave] = {"texto": turno["texto"], "id": ident}
        do_turno = {id(x) for x in turno["linhas"]}
        contexto = [f for f in self.falas if not f.get("enviada") and id(f) not in do_turno and f["t"] <= turno["fim"]]
        base = {"id": ident, "t": _ata.fmt_t(turno["t"]), "pergunta": turno["texto"]}
        item = {"evento": "entrevista", "em": _iv._agora(), "t": base["t"], "t_s": round(turno["t"], 1),
                "pergunta": turno["texto"], "origem": "atalho" if forcar else "auto", "chamada": self.chamadas,
                "versao_prompt": VERSAO_PROMPT}
        self._evento({"tipo": "pensando", **base})
        try:
            self._abrir_claude()
            t0 = time.time()
            r = self.claude.perguntar(mensagem(contexto, turno, self.meu, forcar),
                                      parcial=lambda txt: self._evento(
                                          {"tipo": "parcial", **base,
                                           "texto": "" if e_vazio(txt) else limpar(txt, self.meu)}),
                                      timeout=float(self.c["timeout_s"]))
        except Exception as e:
            item.update({"erro": f"{type(e).__name__}: {e}"[:300], "mostrado": False})
            self.erro = f"entrevista: {item['erro']}"[:200]
            self._falhas[chave] = self._falhas.get(chave, 0) + 1
            if self._falhas[chave] < 2:              # a próxima rodada tenta de novo, uma vez só
                if ja:
                    self.turnos[chave] = ja          # pergunta que cresceu: volta ao que já tinha resposta
                else:
                    self.turnos.pop(chave, None)
            _iv.registrar(self.s, item)
            self._evento({"tipo": "nada", "id": ident})
            self._estado("Claude sem resposta: tentando de novo", erro=True)
            self.ultimo = item
            return item
        for f in self.falas:
            if f["t"] <= turno["fim"]:
                f["enviada"] = True
        texto = "" if e_vazio(r["texto"]) else limpar(r["texto"], self.meu)
        if not e_vazio(r["texto"]) and texto != limpar_cru(r["texto"]):
            item["bruto"] = r["texto"][:600]             # linha cortada por não ser fala dele: fica para calibrar
        atraso = None
        if turno.get("fim_em"):
            atraso = round(t0 + r["primeiro_s"] - turno["fim_em"], 2)     # do fim da pergunta ao 1º texto
        item.update({"resposta": texto, "sabe": bool(texto), "segundos": r["segundos"],
                     "primeiro_s": r["primeiro_s"], "atraso_s": atraso, "custo_usd": r.get("custo_usd"),
                     "modelo": self.c.get("modelo"), "mostrado": bool(texto)})
        _iv.registrar(self.s, item)
        self.erro = None
        self.ultimo = item
        if texto:
            self.respostas += 1
            self._evento({"tipo": "final", **base, "texto": texto, "segundos": r["segundos"], "atraso_s": atraso})
        else:
            self._evento({"tipo": "nada", "id": ident})
        self._estado(self._ouvindo())
        return item

    def _ouvindo(self):
        return "Ouvindo" + (" · sem dossiê: só respostas técnicas" if self.sem_dossie else "")

    def run(self):
        self._estado("Preparando: carregando a transcrição e o Claude…")
        try:
            self._abrir_claude()
        except Exception as e:
            self.erro = f"entrevista: {e}"[:200]
            self._estado(f"Claude não respondeu: {e}"[:160], erro=True)
        self.av.pronto.wait(180)
        if getattr(self.av, "erro", None):
            self._estado(str(self.av.erro)[:160], erro=True)
        elif not self.erro:
            self._estado(self._ouvindo())
        while not self._parar.wait(float(self.c["leitura_s"])):
            try:
                self.passo()
            except Exception as e:
                self.erro = f"entrevista: {type(e).__name__}: {e}"[:200]


# ── o painel (Tk) ───────────────────────────────────────────────────────────
FUNDO, TEXTO, APAGADO, ALERTA = _iv.FUNDO, _iv.TEXTO, _iv.APAGADO, "#FFB454"
_ANTIGA = "#B8B8B2"


class Painel:
    """A janela que fica ao lado do Meet. A resposta atual em cima, grande; as anteriores embaixo,
    menores. Em cada uma, o fim da pergunta que o Ágora ouviu (para ele ver que entendeu certo). A linha
    de cima diz o estado; a de baixo, a última fala do entrevistador. Não rouba o foco ao atualizar."""

    def __init__(self, raiz, escala=1.0, ao_pedir=None, atalho_txt="Ctrl+Alt+R"):
        import tkinter as tk
        p = lambda n: int(round(n * escala))           # noqa: E731
        self.itens = []                                 # o mais novo primeiro: {id, t, pergunta, texto, final}
        self.top = top = tk.Toplevel(raiz)
        top.withdraw()
        top.title("Entrevista — Ágora")
        top.configure(bg=FUNDO)
        area = _iv._area_de_trabalho() or (0, 0, top.winfo_screenwidth(), top.winfo_screenheight())
        larg = max(p(420), int((area[2] - area[0]) * 0.34))
        alt = area[3] - area[1] - p(40)
        top.geometry(f"{larg}x{alt}+{area[2] - larg}+{area[1]}")
        top.minsize(p(320), p(300))
        topo = tk.Frame(top, bg=FUNDO)
        topo.pack(fill="x", padx=p(18), pady=(p(12), 0))
        self.l_estado = tk.Label(topo, text="", bg=FUNDO, fg=APAGADO, font=("Segoe UI", 9), anchor="w")
        self.l_estado.pack(side="left")
        pedir = tk.Label(topo, text=f"Responder agora ({atalho_txt})" if atalho_txt else "Responder agora",
                         bg=FUNDO, fg=APAGADO, font=("Segoe UI", 9, "underline"), cursor="hand2")
        pedir.pack(side="right")
        if ao_pedir:
            pedir.bind("<Button-1>", lambda _e: ao_pedir())
        self.l_ouvindo = tk.Label(top, text="", bg=FUNDO, fg=APAGADO, font=("Segoe UI", 9), anchor="w",
                                  justify="left", wraplength=larg - p(36))
        self.l_ouvindo.pack(side="bottom", fill="x", padx=p(18), pady=(0, p(12)))
        self.txt = tk.Text(top, wrap="word", bg=FUNDO, fg=TEXTO, bd=0, highlightthickness=0, padx=p(18),
                           pady=p(10), cursor="arrow", font=("Segoe UI", 16), spacing1=p(2), spacing3=p(4))
        self.txt.pack(fill="both", expand=True)
        self.txt.tag_configure("perg", foreground=APAGADO, font=("Segoe UI", 9), spacing3=p(6))
        self.txt.tag_configure("resp", foreground=TEXTO, font=("Segoe UI", 16), lmargin2=p(18), spacing3=p(8))
        self.txt.tag_configure("espera", foreground=APAGADO, font=("Segoe UI", 16))
        self.txt.tag_configure("antiga", foreground=_ANTIGA, font=("Segoe UI", 11), lmargin2=p(12), spacing3=p(4))
        self.txt.tag_configure("folga", font=("Segoe UI", 6))
        self.txt.configure(state="disabled")
        top.bind("<Configure>", lambda e: self.l_ouvindo.configure(wraplength=max(p(200), top.winfo_width() - p(36))))
        top.protocol("WM_DELETE_WINDOW", top.iconify)   # fechar sem querer no meio da entrevista só minimiza
        top.deiconify()
        top.attributes("-topmost", True)
        self._desenhar()

    def vivo(self):
        try:
            return bool(self.top.winfo_exists())
        except Exception:
            return False

    def evento(self, ev):
        """Na thread do Tk."""
        if not self.vivo():
            return
        tipo = ev.get("tipo")
        if tipo == "estado":
            self.l_estado.configure(text=ev.get("texto") or "", fg=ALERTA if ev.get("erro") else APAGADO)
            return
        if tipo == "ouvindo":
            self.l_ouvindo.configure(text="Ele disse: " + _fim_de(ev.get("texto"), 220))
            return
        atual = next((x for x in self.itens if x["id"] == ev.get("id")), None)
        if tipo == "nada":
            if atual is not None and not atual.get("final"):
                self.itens.remove(atual)
            elif atual is not None:
                atual["pensando"] = False
        else:
            if atual is None:
                atual = {"id": ev["id"], "texto": "", "final": False}
                self.itens.insert(0, atual)
            atual.update({"t": ev.get("t"), "pergunta": ev.get("pergunta") or "", "pensando": tipo != "final"})
            if tipo in ("parcial", "final") and (ev.get("texto") or tipo == "final"):
                atual["texto"] = ev.get("texto") or atual["texto"]
            if tipo == "final":
                atual["final"] = True
            if self.itens[0] is not atual:              # resposta refeita de um turno antigo volta para cima
                self.itens.remove(atual)
                self.itens.insert(0, atual)
        del self.itens[30:]
        self._desenhar()

    def _desenhar(self):
        t = self.txt
        t.configure(state="normal")
        t.delete("1.0", "end")
        if not self.itens:
            t.insert("end", "As respostas aparecem aqui quando o entrevistador terminar a pergunta.\n", "antiga")
        for i, it in enumerate(self.itens):
            atual = i == 0
            t.insert("end", f"{it.get('t') or ''}  {_fim_de(it.get('pergunta'), 170)}\n", "perg")
            corpo = it.get("texto") or ""
            if corpo:
                t.insert("end", corpo + "\n", "resp" if atual else "antiga")
            elif it.get("pensando"):
                t.insert("end", "…\n", "espera")
            t.insert("end", "\n", "folga")
        t.configure(state="disabled")
        t.yview_moveto(0.0)

    def fechar(self):
        try:
            self.top.destroy()
        except Exception:
            pass


def _fim_de(texto, n):
    """O FIM do texto (é onde a pergunta está), cortado em palavra, com reticências na frente."""
    s = " ".join(str(texto or "").split())
    if len(s) <= n:
        return s
    return "…" + s[-n:].split(" ", 1)[-1]

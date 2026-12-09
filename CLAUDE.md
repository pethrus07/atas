# CLAUDE.md — atas (produto: **Ágora**)

O nome visível é **Ágora** desde 22/10/2026 (janela, atalho, docs); repo/pasta `atas`, `atas.py` e a
skill `/ata` continuam com o nome antigo de propósito — não renomear.

Gravador de reunião do Pedro: grava no disco enquanto a reunião acontece, transcreve local
(faster-whisper na GPU), separa falantes e o Claude monta uma ata estruturada e auditada
(`ata.json`). Só reunião de **cliente** poderia sair da máquina (PDF RYZE e página com senha no
Worker), mas desde 22/10/2026 a publicação não é usada: tudo fica local (ver "Estado").

## Onde está a arquitetura

- `README.md` (inglês) e `README.pt-BR.md`: visão geral, stack, testes, montar do zero.
- `docs/USO.md` — manual do dia a dia (daily, marcar, intervencionista, celular, treino, CLI).
- `docs/ARQUITETURA.md` — fonte da verdade: pipeline (§4), venvs (§5), falantes (§6), ata (§7),
  dados e retenção (§8), Worker (§10), **receitas (§11)**, /ata (§12), **armadilhas (§14)**,
  Raio-X calibrado (§17), celular (§18), modo treino (§19), marcar momento (§20), daily (§21),
  intervencionista (§22), modo entrevista (§23).
  Não copiar daqui: ler lá.
- `docs/MELHORIAS.md` — backlog e status por item. `docs/BRIEFING-V2.md` — requisitos R1–R9.
- Skill `/ata`: `claude/skills/ata/SKILL.md` (junction em `~/.claude/skills/ata`).

## Rodar e testar (sempre com o Python do venv, nunca o do PATH)

```powershell
# testes Python — tests/conftest.py:4
C:\Users\olive\.venvs\faster-whisper\Scripts\python.exe -m pytest tests -q
# pular os lentos (Whisper/Chrome/dispositivo real) — tests/conftest.py:5
C:\Users\olive\.venvs\faster-whisper\Scripts\python.exe -m pytest tests -q -m "not lento"
# testes do Worker (Miniflare) — worker/package.json:7
cd worker; npm test
```

CLI (docs/USO.md, "Linha de comando"):

```powershell
$A = "C:\Users\olive\.venvs\faster-whisper\Scripts\python.exe C:\Users\olive\Projetos\atas\local\atas.py"
Invoke-Expression "$A listar"
Invoke-Expression "$A mostrar ultima"
Invoke-Expression "$A --help"
```

Demais comandos (`processar`, `falantes`, `confirmar`, `publicar`, `tipo`, `fala`, `calibrar`…)
estão em `docs/ARQUITETURA.md` §11. `diarize.py` roda no venv `C:\Users\olive\.venvs\diar`,
não no principal (§5 e §14).

## Estado que muda o que você faz

- **Worker v2 no ar e VAZIO; publicação não é usada** (decisão do Pedro, 22/10/2026: "não vejo
  motivo para esse de publicar atas"; tudo fica só na máquina). Deploy em 22/10 às 17:10 UTC (versão
  `e80b6b7d…`, conta ryzecode08), migrações 0001 (no-op) e 0002 aplicadas no D1 `atas`; backup do D1
  antes (28 atas) em `atas-salvas/_backup-d1-atas-2026-10-22.sql`. No mesmo dia, a pedido dele, tudo
  saiu do ar: `despublicar` nas 26 da v1 (`publicacao.apagada_em` no `sessao.json` de cada uma) e
  DELETE das 2 linhas órfãs de julho sem sessão local. Conferido: `GET /api/atas` = 0 e `/r/<id>` = 404.
  As 3 atas com publicação `pendente` **ficam locais**: não ofereça publicar. `legado-proteger` não
  tem mais alvo. O código de publicação continua lá, sem uso.
- **Separação de vozes no motor `nucleo` desde 07/12/2026**: a parte cara roda uma vez, em 8
  processos, com os mesmos turnos da biblioteca, que ficou de reserva automática. A tela "Gerando a
  ata" tem o **modo leve** (3 processos, troca na hora) e a previsão de tempo em toda reunião
  (`docs/ARQUITETURA.md` §6, `docs/MELHORIAS.md` §23). Mudança em `local/` só vale depois de fechar
  e abrir a janela do Ágora. **Nunca tocar numa ata em andamento** nem disputar processador com ela:
  antes de medir qualquer coisa, olhar o fim de `local/atas.log` e o `estado` da última sessão.
- **Modelo de voz da separação = TitaNet-small desde 07/12/2026** (`local/models/diar/`, fora do git).
  O antigo (`embedding.onnx`) punha 48% da fala no grupo errado contra gabarito; o novo, 8%, no mesmo
  tempo. Não há gabarito de chamada em português: a conferência de ouvido do Pedro está pendente
  (`docs/MELHORIAS.md` §24). As atas anteriores a essa data têm a separação antiga.
- **Modo entrevista desde 09/12/2026** (`local/entrevista.py`, `docs/ARQUITETURA.md` §23): resposta em ~2 s
  num painel ao lado do Meet, com Claude em sessão viva e o ao vivo cortado por pausa. Usado e calibrado na
  primeira entrevista real, no mesmo dia. Em `local/entrevista/`, **fora do git**: `base.md` (a vida
  profissional inteira dele, vale para toda vaga) e `dossie.md` (a vaga da vez). São a única fonte de
  experiência, cargo e número: o base tem de ter TODO cliente e projeto, não só o currículo (o painel negou
  o que ficou de fora), e o que o Pedro NÃO fez com todas as letras. Antes de dizer que o intervencionista ou a entrevista
  "funcionam", ler o `intervencoes.jsonl` das últimas reuniões: em 04/12 e 08/12 foram 34 chamadas e 34
  erros de conta sem ninguém ver.
- Login padrão do wrangler desta máquina = conta pessoal (`docs/ARQUITETURA.md` §14); o
  `wrangler.toml` tem `account_id` fixo, então deploy com o login errado falha. Antes de afirmar algo
  sobre o que está no ar, conferir com `npx wrangler deployments list` e `GET /api/atas`.
- Deploy em produção, na ordem de `docs/ARQUITETURA.md:371`: `npm test` →
  `npx wrangler deployments list` → `npx wrangler d1 migrations apply atas --remote` →
  `npx wrangler deploy`. Só com o OK do Pedro.

## Regras do Pedro (não negociáveis)

1. **Publicação nunca é automática.** O Claude propõe; o Pedro aprova na hora, a cada vez.
   Vale para página do cliente (`publicar <id>`), ClickUp, memória, Sinapse e log de decisões.
   OK de uma reunião não vale para a próxima (skill `/ata`, regra 1).
2. **Só as falas rotuladas "Você" são do Pedro.** "Participante N" é o áudio da chamada e a
   diarização erra; tarefa sem dono confirmado não vira tarefa do Pedro.
3. **Nada inventado.** Item sem citação achada é suspeito, não fato; prazo não dito é lacuna.
4. **Métrica vem com leitura, nunca só o dado** (o que é, faixa, onde ele ficou, o que fazer).
   Vale para Raio-X, voz e qualquer número que o Pedro vá ler.
5. **Avaliação interna nunca vai ao cliente** (`avaliacao-interna*.md` fica na pasta da sessão).
   Ela confere as afirmações do Pedro, **erradas primeiro**, e só chama de errado o que foi
   conferido (código, memória, número medido); valores contra o piso de hora; negociação;
   postura com números do Raio-X.
6. **Parresia fora do Sinapse.** Tipo `parresia` vai para
   `~/Projetos/qa-parresia/rotinas/decisoes.jsonl`. A única escrita automática no vault é
   `08-CRESCIMENTO/fala-raio-x.md` (etapa `raio_x`, sem título de reunião).
7. **ClickUp só pelos wrappers com o token dele** (`~/Projetos/qa-parresia/scripts`), nunca
   pelo MCP.
8. **Credencial nunca no chat nem em arquivo versionado.** Senha da página fica no
   `sessao.json`; diga onde está, não imprima.

## Dados fora do git (LGPD) — `.gitignore`

`local/config.json` (segredos), `atas-salvas/`, `fala-analise/`, `local/out/`, `local/models/`.
Nunca forçar esses caminhos para dentro de um commit.

## Armadilhas (detalhe em `docs/ARQUITETURA.md` §14)

- Gravação se testa com **dispositivo real** na mesma sequência de threads da janela: o falso
  não pega o erro de COM (`tests/test_dispositivos_reais.py`, lento).
- Não tirar o `word_timestamps` do turbo com vocabulário.
- `os.replace` no Windows falha com leitor aberto; `sessao.json` já tem lock e retentativa.
- **Escape em script gerado por script** (§14): `\b`/`\x00` viraram caractere de controle.
  Patch com regex ou contrabarra vai por **Write/Edit**, nunca `node -e`/`python -` inline no
  Bash (o Git Bash come as contrabarras e pode gerar código válido e errado).
- Python do PATH é stub da Store; transcrição só no venv `faster-whisper`.

## Commits e hooks

- Mensagens em **português**, **sem** trailer `Co-Authored-By` e sem "Generated with Claude
  Code" (sobrepõe o default do harness).
- Hook de segredos: o pre-commit global de gitleaks (`C:\Users\olive\.git-hooks\pre-commit`,
  via `core.hooksPath` global) roda antes do commit e encadeia o hook do repo. **Nunca usar
  `--no-verify`**; se ele barrar, tire o segredo, não o hook.
- Fluxo: revisão → commit/push (e deploy, quando houver e ele aprovar) → o Claude registra no
  Sinapse o que for conhecimento/projeto.

## Como relatar

Três estados, nunca dois: **por relato · verificado por medição/teste · não feito**. "Testado
no Miniflare" não é "no ar"; "commitado" não é "deployado".

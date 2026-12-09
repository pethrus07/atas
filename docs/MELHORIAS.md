# Atas · problemas e melhorias

Backlog do sistema. Cada item diz o que aconteceu, onde, e o que precisa mudar. A ordem é
de prioridade. Fonte: a primeira reunião longa real da v2 (05/10/2026, 3h09, alinhamento com o
cliente, sessão `2026-10-05_2303_alinhamento-cliente`), conferida item a item contra a transcrição.

## Status em 06/10/2026 · tudo no `main` (`21d5bdd` v2.1, `51c602c` v2.2, `6ba25d1` voz)

| # | Item | Estado | Onde |
|---|---|---|---|
| 1 | Editar a ata publicava sozinho | ✅ corrigido + teste que pega o defeito antigo | `atas.py::_reaplicar`, `tests/test_v21.py` |
| 2 | PDF do cliente com a transcrição inteira | ✅ o cliente recebe só os **trechos citados**; a interna segue inteira | `render.html` |
| 3 | Raio-X invisível | ✅ cartão na tela final + `atas.py fala <id>` | `app.py::_cartao_fala`, `atas.py::c_fala` |
| 4 | Ata rasa em reunião longa | ✅ acima de 60 min, estrutura em **blocos de 40 min** + consolidação | `estruturar.py` |
| 5 | Avaliação interna | ✅ etapa `avaliacao` (cliente/Parresia, ≥ 15 min) + passo 4c do /ata | `avaliar.py`, skill |
| 6 | Raio-X mais completo | ✅ ritmo, turnos, maior monólogo, interrupções, resposta, perguntas, cansaço por 30 min, voz (volume e entonação), metas | `analise_fala.py` |
| 7 | Prazo relativo | ✅ "N dias", "N semanas", faixa "4 5 dias", por extenso | `ata._data_coerente` |
| 8 | Lacunas demais | ✅ revisão de decisão não é mais lacuna automática | `ata.lacunas` |
| 9 | Valores, escopo, resumo por tema | ✅ listas auditadas `valores` (V) e `escopo` (S) + `por_tema` | `ata.py`, `render.py` |
| 10 | Trechos "Palavra Por Palavra" do turbo | ✅ 22/10 · causa medida: `condition_on_previous_text` (não as hotwords); Whisper sem condicionar + região picada refeita ou marcada `baixa_confianca` | `transcribe._passada/regioes_picadas`, `ARQUITETURA.md` §5, `tests/test_transcricao_picada.py` |
| 11 | Raio-X grava no Sinapse sem perguntar | ✅ documentado como a única exceção (regra 7 do /ata) | skill |
| 12 | Tema escuro RYZE em tudo (ata, entregável, Raio-X, avaliação) | ✅ v2.2 | `tema.py` |
| 13 | Raio-X com postura, frases para revisar e página por reunião | ✅ v2.2 | `analise_fala.postura`, `raio_x_html.py` |
| 14 | Voz com leitura: o que é, faixas, zona, o que fazer; evolução por bloco de 30 min ("st, volume e tom não significam nada pra mim") | ✅ `6ba25d1` | `analise_fala.leitura_voz`, `raio_x_html._secao_voz`, `tests/test_voz.py` |
| 15 | Raio-X calibrado com fonte: muleta pura × marcador, "tá" verbo fora, confirmação só com "?", "aí" em degraus, "a gente" sem meta, tomou a vez × apoio, fatia por tipo, sílabas/s, paciência, perguntas abertas, compromisso com dono e prazo, limiar de 1.000 palavras, mediana das últimas 5, `fala --recalcular` | ✅ 14/10 | `analise_fala.py` (v3), `ARQUITETURA.md` §17, `tests/test_raio_x_calibrado.py` |
| 16 | Formato da reunião de cliente (descoberta/demo/alinhamento) na janela, opcional e só em cliente; `atas.py formato`; o /ata propõe | ✅ 14/10 | `app.py::inicio`, `atas.py::c_formato`, `tests/test_formato.py` |
| 17 | Recalcular o histórico real do Raio-X com as regras v3 | ✅ 14/10 · 4 reuniões, backup `historico.jsonl.bak-2026-10-14`, vault intocado | `ARQUITETURA.md` §17 |
| 18 | Reunião presencial gravada no celular: `importar`, `vigiar`, "Você" pela amostra de voz e a confirmar, tipo pendente | ✅ 14/10 · ⏳ falta calibrar em áudio de celular real | `celular.py`, `ARQUITETURA.md` §18, `tests/test_celular.py` |
| 19 | Modo treino: ensaio sozinho (reunião ou explicar tema), só o microfone, Raio-X de monólogo (ritmo, pausas, muletas, entonação) contra o alvo, o último treino e as reuniões, retorno do Claude auditado; fora do Raio-X das reuniões e do vault | ✅ 14/10 · ✅ 22/10 "Ler em voz alta" (texto com barras, pausa nas barras) e ritmo ao vivo (small na GPU, ±0,18 sílaba/s do turbo) · ⏳ falta o primeiro treino real | `treino.py`, `app.py::treino_*`, `ARQUITETURA.md` §19, `tests/test_treino.py` |
| 20 | Marcar momento (ideia do Granola): Ctrl+Alt+M global ou botão durante a gravação → `marcas` no sessao.json; o Claude prioriza o trecho (45 s antes, 15 s depois); seção "Momentos marcados" auditada no topo da ata interna, fora do entregável; `marcar`/`marcas` no CLI, `importar --marcas`; desde 22/10, `[mm:ss] ★ MARCA` no `ao-vivo.md` no ponto certo | ✅ 14/10 · ✅ 22/10 marca no ao vivo · ⏳ falta a primeira reunião real marcada ao vivo | `marcas.py`, `atalho.py`, `app.py::_ligar_atalho`, `ARQUITETURA.md` §20, `tests/test_marcas.py` |
| 21 | Daily da Parresia: `formato daily` (formato por tipo), fora de toda medição com trava no ponto de escrita; ata `atas/daily@1` (com você, frentes rastreadas, por pessoa, card conferido a ±60 s, menção não tratada); quem falou sem digitar nomes (teto próprio + rodada); "Gravar a próxima daily"; `atas.py daily` | ✅ 19/10 · ⏳ não calibrado: falta a primeira daily de 1 h gravada de verdade | `daily.py`, `sessao.fora_da_medicao`, `ARQUITETURA.md` §21, `tests/test_daily.py` |
| 22 | Ao vivo intervencionista: liga reunião a reunião (Mais opções, só com GPU; liga o ao vivo junto; liga/desliga no meio); filtro sem IA (pergunta para ele, card/frente, valor/prazo, projeto; daily só os dois primeiros); Claude só leitura, 2 linhas com fonte ou "não sei"; teto 20 e 45 s, uma por vez; cartão sem foco no canto; `intervencoes.jsonl` | ✅ 22/10 · ⏳ falta a primeira reunião real com ele ligado | `intervencionista.py`, `app.py::_ligar_interv`, `ARQUITETURA.md` §22, `tests/test_intervencionista.py` |
| — | Worker v2 no ar | ✅ 22/10/2026 17:10 UTC (`e80b6b7d…`, ryzecode08) · **vazio**: o Pedro decidiu não publicar ("não vejo motivo para esse de publicar atas") e tirou tudo do ar (26 da v1 despublicadas + 2 órfãs apagadas; backup do D1 em `atas-salvas/_backup-d1-atas-2026-10-22.sql`). As 3 atas `pendente` ficam locais; `legado-proteger` sem alvo | `worker/`, `ARQUITETURA.md` §14 |
| — | Marcar trechos fora de pauta | ⏳ parcial: o prompt tira de resumo e itens; falta marcar na transcrição interna | — |

Medido na reunião de 05/10 com a v2.1: ritmo **193 pal/min** (meta 130–180), muletas
**36,9 → 53,5 por mil** do primeiro ao último bloco (cansaço), entonação **3,2 semitons**.

## 🔴 Problemas (corrigir antes do próximo uso com cliente)

### 1. Editar a ata publicava a página do cliente sozinho · ✅ **corrigido e com teste (v2.1)**
`atas.py render`, `falantes` e `confirmar` chamavam `pipeline.reaplicar(publicar_=not sem_publicar)`,
ou seja, `True`, que é **pedido explícito** de publicação. Em 06/10 o `render` tentou publicar a
ata do cliente; só não saiu porque o Worker v2 não está no ar (HTTP 404). Corrigido em
`local/atas.py::_reaplicar` para `False if sem_publicar else None` (só atualiza a página se ela
**já** estiver no ar), igual ao `processar`. O teste de regressão está em `tests/test_v21.py`.

### 2. O entregável do cliente leva a transcrição inteira
`render.html(cliente=True)` inclui a transcrição completa (`<details class="transc">`). A ata de
05/10 virou um PDF de **179 páginas** com 15 minutos de conversa pessoal fora de pauta.
Um clique em "Publicar" mandaria isso ao cliente.
**Mudar:** por padrão, o entregável do cliente **não** leva transcrição; ou leva só os trechos
citados pelos itens verificados. Transcrição completa só na ata interna, ou por opção explícita.
Junto: marcar trechos **fora de pauta** (pessoal, político) para nunca saírem da máquina.

### 3. O Raio-X da Fala calcula, mas ninguém vê
`analise_fala.py` roda (etapa `raio_x`) e grava `fala-analise/` e a nota
`08-CRESCIMENTO/fala-raio-x.md`, mas a v2 **não mostra nem abre nada**. A v1 abria o painel
`raio-x.html` sozinha no fim (`run.py::abrir`). O Pedro achou que a função tinha sumido.
**Mudar:** no fim do processamento, a janela mostra um cartão com os números da reunião
(fatia de fala, confirmações/min, muletas/1k, tendência) e um botão "Ver Raio-X"; e um comando
`atas.py fala <id|ultima>` que imprime o relatório e abre o painel.

### 4. A estrutura automática fica rasa em reunião longa
190 min de reunião foram estruturados em 86 s, numa passada só. Ficaram de fora: os R$ 550 da
primeira parcela, a lista de funcionalidades do IoT, as regras do pacote de conteúdo (mês
corrido, artigo interno × de convidado, manual só PDF) e os pontos do Instituto. Tudo isso
estava na transcrição e foi acrescentado à mão.
**Mudar:** acima de ~60 min, estruturar **por blocos** (30–40 min, com sobreposição) e
consolidar; ou uma segunda passada só para "o que ficou de fora" com a lista do que a primeira já
pegou.

## 🟡 Melhorias pedidas

### 5. Avaliação interna junto da ata (pedido do Pedro, 06/10)
Toda reunião de negociação ou cliente deve sair com uma **parte interna**, nunca no entregável:
- **Afirmações conferidas:** o que o Pedro afirmou que estava certo, errado ou exagerado, com o
  timestamp e o que é verdade (cruzando com código, memória e números medidos).
- **Valores e negociação:** se os preços fecham contra o piso de hora dele, as concessões feitas e
  com ou sem contrapartida, a ancoragem, o que ficou mal precificado.
- **Postura:** o que funcionou e o que trabalhar, com os números do Raio-X.
- **O que corrigir com o cliente:** promessas erradas que ele vai testar.

Modelo pronto: `atas-salvas/2026-10-05_2303_alinhamento-cliente/avaliacao-interna.md`.
Como a conferência exige cruzar com código e memória, ela é trabalho do **/ata** (Claude Code com
acesso aos repositórios), não do `estruturar.py`. O /ata deve oferecer a avaliação sempre que o
tipo for `cliente` ou `parresia`.

### 6. Raio-X da fala mais completo ("análise da minha voz")
Hoje conta palavras (muletas, confirmações, bordões, fatia). Dá para medir também, com o que já
temos (timestamps por palavra e o áudio do microfone guardado 30 dias):
- **ritmo** (palavras por minuto) e a variação dele ao longo da reunião;
- **pausas** e silêncios longos; **turno médio** e o **maior monólogo**;
- **interrupções**: fala do Pedro começando com o outro ainda falando (sobreposição mic × loop);
- **cansaço**: muletas e confirmações por bloco de 30 min (a reunião de 05/10 foi das 23h às 2h);
- **voz** (do áudio): volume e variação de entonação, para "falo monótono?" e "falo baixo?";
- comparação com as **metas** da nota `fala-e-apresentacao` (ex.: "aí" e "a gente").

### 7. Prazo relativo na auditoria
"Limite máximo de 15 dias", "em 4 ou 5 dias" e "semana que vem" viram lacuna mesmo ditos, porque
`ata._data_coerente` só entende "dia N", dia da semana e "N/M". **Mudar:** aceitar "N dias" e
"N semanas" contados da reunião, com tolerância de ±1 dia.

### 8. Lacunas demais
A ata de 05/10 tem 26 lacunas, 15 delas "data de revisão" de decisão. Vira ruído e esconde a
lacuna que importa (prazo de pagamento, por exemplo). **Mudar:** `revisar_em` vazio não vira
lacuna por padrão; só o prazo de encaminhamento com dono.

### 9. Campos que faltam no esquema da ata
- **Valores e pagamentos** (quanto, quando, condição: "R$ 450 na publicação na Play Store").
  Hoje ficam escondidos dentro do texto de uma decisão.
- **Itens de escopo / requisitos** (a lista de funcionalidades do IoT não tinha onde entrar).
- **Resumo por tema**: a reunião tratou de 3 projetos (conteúdo, Instituto, IoT) e a ata tem um
  só `projeto` (vazio). O resumo para o cliente que o Pedro prometeu é **por tema**.

### 10. Transcrição do áudio da chamada com trechos "Palavra Por Palavra"
Entre 1:47:28 e 1:57:00 (o cliente compartilhando tela e mexendo em loja) o turbo devolveu falas
com cada palavra em maiúscula e quebrada ("Ele Ter Um Site Já Que Descreve…"). Investigar se é o
vocabulário (hotwords) num trecho de áudio ruim, e marcar trecho de baixa confiança.
**✅ 22/10/2026 — medido numa cópia da sessão (a original conferida por hash, intacta).** A hipótese das
hotwords **não** se confirmou; a causa é o `condition_on_previous_text` do Whisper.
- O defeito não era só de 1:47 a 1:57: no canal da chamada, a fração de palavras em maiúscula fora do começo de
  frase sobe a partir de ~0:38 e fica em 33–49% até o fim (3h09), com o pior em 1:45–1:55 (71–89%, 1 palavra por
  trecho). O canal do microfone, na mesma reunião, ficou normal.
- O trecho 1:46:20–1:58:00 transcrito **sozinho**, com e sem hotwords, com e sem condicionar: 0–11% em todos os
  4 casos, e mais palavras que a produção (1.460–1.782 × 1.252). Sozinho, ele não reproduz.
- Do 0:35 ao 1:58 com as configurações de produção: 3%. O arquivo **inteiro** com as configurações de produção:
  o modo voltou, mas noutro ponto (2:15 até o fim, 31–43%). Sem condicionar, mesmas hotwords: 2–14% em todas as
  janelas, 14,7 mil palavras (produção 14,5 mil) e 399 s × 1.002 s de GPU.
- Conclusão: o modo começa num ponto aleatório e o texto anterior, usado como prompt, o carrega até o fim.
**Feito:** `whisper_condicionar: false` por padrão (config) e rede de segurança `regioes_picadas` (fala > 70% em
maiúscula ou janela de 5 min > 30%) → refaz a região sozinha sem hotwords e fica a melhor; se continuar picada,
`baixa_confianca` no trecho e aviso na sessão; o detalhe da etapa de transcrição diz quantos trechos foram
refeitos. Nas transcrições de outubro o detector achou 05/10, 19/10 (2,6 min no fim de 4h47) e 09/10 (0,3 min de
"Alô, Alô…"). **Não feito:** retranscrever as reuniões antigas (só com o Pedro pedindo; a de 05/10 tem áudio até
04/11: `processar <id> --forcar transcricao,estrutura` refaz a ata inteira).

### 11. A etapa `raio_x` grava no Sinapse sem perguntar
É de propósito (nota auto, sem título), mas contradiz a regra do /ata "nada no Sinapse sem OK".
Deixar escrito na skill que a nota `fala-raio-x.md` é a **única** exceção.

## Já anotados em outros lugares
- ~~Worker v2 não deployado~~ → no ar desde 22/10/2026 e vazio; publicação não é usada (decisão do Pedro): `ARQUITETURA.md` §14.
- Ao vivo nunca testado em reunião real: `ARQUITETURA.md` §13.

## 15. Raio-X calibrado (14/10/2026) · ✅
Pesquisa de referências (ritmo de João Pessoa, Gong, Abralin, CoDAS) mostrou que parte das metas
media a régua errada: em 13/10 as "muletas" eram 77,2/1k, mas boa parte era "tá" verbo e marcador;
"a gente" é pronome padrão; o "aí" ≤8 era inalcançável; reunião de 600 palavras era julgada igual a
uma de 13 mil. Regras, fontes e limites em `ARQUITETURA.md` §17. Recalcular o histórico real:
`atas.py fala --recalcular` (não escreve no vault) — **rodado em 14/10** (item 17).
~~Pendente: a janela não pergunta o `formato`~~ → ✅ item 16.

## 16–18. Formato, recálculo e celular (14/10/2026) · ✅
- **Formato** na tela de partida, só em cliente, "não sei" de padrão; `atas.py formato` corrige.
- **Recálculo** do histórico real: 4 reuniões. Base da próxima: muleta pura 31,4/1k, "aí" 17,9/1k,
  confirmação 1,56/min, fatia 49%, 200 ppm, 5,92 sílabas/s, compromisso com dono e prazo 56%.
- **Celular**: `atas.py importar <arquivo>` / `vigiar <pasta>`. Passo a passo no README; como acha o
  Pedro, números medidos e limites em `ARQUITETURA.md` §18.
  **Pendente:** calibrar os limiares (0,45 / margem 0,10) com a primeira reunião presencial real;
  testar o gravador do celular 10 min com a tela apagada antes dela.

## 19. Modo treino (14/10/2026) · ✅
Pedido do Pedro ("gosto do modo treino para reunião"). Janela: link "Treinar" → 3 telas. CLI:
`treinar`, `treino <áudio>`, `treinos [--manter <id>]`. O que mede, réguas, isolamento e limites em
`ARQUITETURA.md` §19. Conferido em 14/10 com voz sintética pt-BR (7 de 7 pausas achadas) e o
`claude -p` real (US$ 0,07 e ~21 s por treino curto).
**Pendente:**
- **Primeiro treino real** com o fone: conferir se a faixa de pausas (8 a 15/min, heurística) e o
  limiar de 0,5 s fazem sentido na voz dele (o Whisper encurta a pausa em ~0,2 s).
- ~~Ritmo ao vivo~~ ✅ 22/10: `ao_vivo.RitmoAoVivo`, `small` na GPU com o tempo de cada palavra, últimos 20 s a
  cada 5 s. Medido contra o turbo em 30 janelas da voz real do Pedro: diferença média 0,18 sílaba/s (p90 0,45),
  2,3 s de GPU por estimativa. Só com GPU. `ARQUITETURA.md` §19.
- ~~Texto pronto para a leitura ritmada~~ ✅ 22/10: tipo "Ler em voz alta", texto da nota de `02-ESTUDO` ou de 3
  embutidos, barras a cada 5–8 palavras e a medida "pausa nas barras" no lugar das muletas.
- Ainda pendente dos exercícios guiados: o **roteiro de 3 tópicos a 5,0** (hoje só o alvo à mão em "Mais opções").
- Calibrar com os primeiros treinos reais: limiar de 0,3 s e meta de 70% da pausa nas barras.

## 21. Daily da Parresia (19/10/2026) · ✅ · ⏳ não calibrado
Pedido do Pedro: dailies de >1 h com 7+ pessoas, rodada pelo nome, ele fala pouco (09/10: 8,9%); quer achar
quem disse o quê sobre qual card (o SUP-953 de um colega se perdeu numa daily não gravada) sem digitar nomes, e
tem duas dailies seguidas. Feito: `formato daily` (formato por tipo), fora de toda medição com trava no ponto
de escrita (`sessao.fora_da_medicao`), ata `atas/daily@1`, teto próprio da diarização + rodada como pista,
"Gravar a próxima daily", `atas.py daily`, `formato <id> daily` para reunião já medida, `/ata` com roteiro
curto (passo 1e). Detalhe, números e limites em `ARQUITETURA.md` §21.
**Pendente:**
- **Calibrar** na primeira daily de 1 h gravada de verdade, sabendo quantas pessoas falaram: `calibrar <id>
  --daily` (teto 1,5% / 15 s / 12 vozes), a janela da rodada (10 s) e a do card (±60 s) são palpite.
- **Completar `daily_equipe`** no `config.json` (lista inicial de 11 nomes, com apelidos usados: "Lena"…).
- ~~Decidir a 09/10~~ ✅ 19/10: o Pedro confirmou que era um trecho da daily; `formato daily` aplicado (linha
  fora do Raio-X, backup `historico.jsonl.bak-2026-10-19`, avaliação guardada como `*.antes-daily.*`). A ata
  ainda é a de reunião normal: `processar <id> --forcar transcricao,estrutura` refaz no formato daily.
- A rodada não foi medida numa rodada de verdade (a 09/10 é a apresentação do método: 2 pistas, 1 em
  conflito com o nome deduzido pelo texto).
- A diarização da daily roda na CPU: ~835 s para 46 min de áudio (09/10), ou seja ~18 min a mais numa daily de
  1 h antes da ata sair.

## 22. Ao vivo intervencionista (pedido de 21/10, feito em 22/10/2026) · ✅ · ⏳ não calibrado (não usado numa reunião real)
Feedback do Pedro depois de usar o ao vivo numa reunião, com o Claude lendo `ao-vivo.md` pelo chat: "muito muito
bom". O pedido: um modo que fica ouvindo o tempo todo e traz a resposta **sem ele pedir**. Decidido em 21/10: o
Pedro liga reunião a reunião, desligado por padrão, em qualquer tipo.
Feito: "Intervencionista" em "Mais opções" (só com GPU; liga o ao vivo junto) e uma linha discreta na gravação que
liga/desliga no meio; filtro determinístico (pergunta dirigida a ele sem contar "você entendeu?", card/frente,
valor/prazo, afirmação sobre projeto do Sinapse; na daily só os dois primeiros); `claude -p` só leitura (memória,
Sinapse, repos, atas) com resposta de até 2 linhas e fonte, ou "não sei" (só no registro); teto `max_chamadas` 20,
`intervalo_min_s` 45, uma chamada por vez; cartão sem foco no canto inferior direito que some em 25 s;
`intervencoes.jsonl` na pasta da sessão, que o `/ata` lê. Medidas, regras e limites em `ARQUITETURA.md` §22.
**Pendente:**
- **Primeira reunião real** com ele ligado: ler o `intervencoes.jsonl` com o Pedro e calibrar o que foi útil.
- **04/11/2026, 23:01 (acompanhamento Valdir), primeiro uso real:** o Pedro achou interessante o formato em cartão; "revemos o ideal depois". Calibrar com o `intervencoes.jsonl` dessa sessão.
- **Teto**: no ao vivo de 19/10 (4h47 com o cliente) o filtro acharia 127 gatilhos e o teto de 20 acabaria em
  ~1h58. Decidir com o uso se sobe o teto, aperta o filtro ou reserva chamadas para pergunta.
- Atraso medido de ~40–60 s da fala ao cartão (janela do ao vivo + 7–10 s do Claude).

## 23. Velocidade do processamento depois da reunião (07/12/2026) · ✅ medido numa reunião real · ⏳ modo leve ainda não usado numa
Pedido do Pedro: "está funcionando plenamente, mas muito lento; estou tendo reuniões muito longas".
**Medido antes de mexer** (reunião de 62 min, 07/12, 09:00): transcrição 3 min (12%), **separação de
participantes 20 min 36 s (78%)**, ata com o Claude 2 min 35 s (10%). O Whisper não é o gargalo. Na
de 98 min do mesmo dia a transcrição levou 7 min 27 s. Nas 13 reuniões desde 26/11, todas em modo `teto`.

Três causas na separação, todas medidas:
1. **1 núcleo de 16** (padrão da biblioteca; medido com a etapa rodando).
2. **Roda duas vezes inteira** no modo `teto` (número de participantes não informado): agrupa, conta os
   grupos relevantes e refaz tudo cravando esse número.
3. **Esperava a transcrição acabar**, embora uma use o processador e a outra a placa de vídeo.

Feito (as duas mudanças que não alteram o resultado):
- `diar_nucleos` (padrão: metade dos núcleos lógicos, no máximo 8). Trecho real de 10 min: 118 s com 1
  núcleo, 105 com 4, 85 com 6, 82 com 8; com 12 foi mais lento que com 8. **Resultado idêntico**, turno
  por turno, em todas. Na reunião inteira de 62 min, duas passadas: **1.088 s** (antes, em produção,
  1.236 s com uma gravação rodando junto). O ganho real é modesto: os modelos são chamados trecho a
  trecho e paralelizam mal.
- `diar_em_paralelo` (padrão ligado): a separação começa junto com o Whisper. Tira do total o tempo da
  transcrição (3 a 7 min). Testes em `tests/test_separacao_em_paralelo.py`; `false` volta à ordem antiga.
- O log e o `transcricao.json` passam a guardar `segundos_transcricao` e `diarizacao.segundos`.

Com essas duas, a estimativa para 62 min era de ~26 min para ~21 min: ganho modesto. O ganho grande veio
à tarde, a seguir.

### Uma passada só, com os MESMOS turnos (07/12, tarde) · ✅
Pergunta do Pedro: "por que não podemos dispensar a segunda passada?". Podemos, e sem aproximar nada.
Lendo o código-fonte da biblioteca (sherpa-onnx 1.13.4, `offline-speaker-diarization-pyannote-impl.h`):
as duas passadas do modo `teto` calculam exatamente os mesmos vetores de voz. Só o último passo muda
(o agrupamento é cortado pelo limiar na primeira e em n grupos na segunda), e ele custa décimos de
segundo. Como a biblioteca não devolve os vetores, o Ágora pagava a parte cara duas vezes.

`local/diar_nucleo.py` refaz o miolo fora da biblioteca: a segmentação e os vetores de voz rodam UMA
vez, repartidos entre processos de 1 núcleo cada (os modelos da biblioteca quase não ganham com
threads: 8 davam 1,4x), e o agrupamento é cortado quantas vezes for preciso. Usa os mesmos modelos, o
mesmo extrator de vetor de voz e o mesmo agrupador da biblioteca; as contas do meio copiam o C++ linha
a linha, inclusive a aritmética em 32 bits e o desempate quando duas pessoas falam juntas (foi a única
diferença no caminho: 1 a 8 turnos em 228, até copiar o desempate do `std::partial_sort`).

**Medido** na daily de 62 min de 07/12 (09:00), parâmetros da daily:

| | Tempo da separação | Turnos |
|---|---|---|
| Produção até 07/12 de manhã (1 núcleo, duas passadas) | 1.236 s (20 min 36 s) | (não guardados) |
| Biblioteca com 8 núcleos, duas passadas | 1.088 s | 845 no limiar, 661 cravando 12 |
| Miolo novo, 8 processos | **159 s** com a máquina fria; **249 s** depois de 1 h 30 de testes pesados seguidos | os mesmos 845 e 661, comparados um a um |

Leitura: de 18 a 20 minutos para 2 min 40 s a 4 min, conforme o notebook estiver quente. Os turnos são
idênticos, então a ata não muda. A separação deixou de ser o gargalo: fica do tamanho da transcrição
(3 min), e as duas rodam juntas. A medição de ponta a ponta, com o Whisper de verdade, está em
"Primeira reunião real", abaixo.

Outras conferências de igualdade, todas idênticas turno a turno: reunião pública de 14 min em 4 cortes
(228, 166, 166 e 166 turnos); trecho real de 10 min em 3 cortes (172, 101, 106); trecho de 1 min; e o
teste lento `tests/test_diar_nucleo.py`, que roda os dois motores de verdade nas vozes das fixtures.

Quantos processos: trecho de 10 min com 1 processo 79 s, com 4, 30 s, com 8, 24 s, com 16, 22 s. Satura
perto de 3,5x porque, com todos os núcleos ocupados, cada um fica mais lento (o tempo ocupado somado
foi de 78 s com 1 processo para 186 s com 8): é limite de potência e temperatura do notebook, não do
código. Padrão: 8. Os processos rodam com prioridade abaixo do normal para não travar a máquina
(medido: não muda o tempo).

O que isso exige e como desligar:
- **Dependência nova no venv `diar`: `onnxruntime==1.27.0`**, a mesma versão que o sherpa-onnx 1.13.4
  embute (`uv pip install --python C:\Users\olive\.venvs\diar\Scripts\python.exe "onnxruntime==1.27.0"`).
  Serve para rodar o modelo de segmentação, a única peça que a biblioteca não expõe.
- **Reserva automática**: se o miolo não puder rodar (dependência ausente, áudio de até 10 s ou fora de
  PCM mono 16 kHz, qualquer erro), a separação cai sozinha no caminho antigo, avisa no log e grava o
  motivo em `diarizacao.motor_erro`. `"diar_motor": "biblioteca"` no config força o caminho antigo.
- **Ao atualizar o sherpa-onnx**, rodar `python diarize.py conferir <audio>` no venv `diar`: roda os
  dois motores e diz se os turnos saem iguais. O miolo copia as contas da versão 1.13.4.

### Primeira reunião real, modo leve e previsão de tempo (07/12, 16:30 em diante) · ✅
**Medido de ponta a ponta** na reunião de 68 min das 16:30 (Parresia, não daily, 4 vozes, modo `teto`):

| Reunião de 07/12 | Duração | Transcrição + separação | Do Parar até a ata pronta |
|---|---|---|---|
| 09:00, daily, caminho antigo | 62 min | 23 min 44 s | 27 min 34 s |
| 10:07, daily, caminho antigo | 98 min | 65 min 56 s | 71 min 26 s |
| 16:30, reunião, **motor `nucleo`** | 68 min | **6 min 44 s** (separação 333 s) | **13 min 55 s** (com 2 min de avaliação interna) |

A comparação não é exata (as duas da manhã eram daily, com teto de 12 vozes; a da tarde, não), mas a
ordem de grandeza é essa. O log confirmou `motor nucleo`. Os 333 s da separação, contra 159 a 249 s
medidos com ela sozinha, são o preço de rodar junto com o Whisper.

Retorno do Pedro na hora: **"meu PC está falecendo"** (8 processos a 100%: processador em 92% por 5 min;
a prioridade abaixo do normal não bastou) e **"o contador de tempo sumiu"** (o aviso "leva uns N min" só
existia na daily, e a conta era metade da duração, já velha). Pedido: escolher conforme o momento.

- **Modo leve.** Na tela "Gerando a ata", o link "Vou usar o PC agora: modo leve" baixa a separação de
  8 para `diar_nucleos_leve` (3) processos **na hora, com ela já rodando**, e outro clique solta. Não é
  uma pergunta antes de começar: a ata parte no rápido e nada espera resposta. Por baixo: a janela
  grava o número em `.diar-processos`, na pasta da sessão; o `diar_nucleo.py` relê o arquivo a cada
  tarefa e só mantém no ar essa quantidade (os outros processos dormem). O link some quando a
  transcrição termina, e cada ata começa no rápido de novo.
  **Medido** (trecho real de 10 min, parâmetros da daily, máquina ociosa com 11% de uso de base):

  | | Tempo | Processador durante |
  |---|---|---|
  | Rápido (8 processos) | 20,7 s | 65 a 80% |
  | Leve (3) desde o começo | 33,4 e 38,7 s | 28 a 36% |
  | Liga o leve aos 8 s | 28,1 e 38,4 s | cai de ~65% para ~28% em 1 s |
  | Solta aos 8 s | 28,7 s | sobe de ~30% para ~75% em 1 s |

  Turnos **idênticos** em todas as rodadas (109), comparados com o rápido; o teste lento de
  `tests/test_modo_leve.py` repete a prova com 1 processo. Custo do leve: a separação leva de 1,6 a
  1,9 vez o tempo. **Não usado ainda numa reunião real, com o Whisper junto.** No motor `biblioteca`
  (a reserva) o modo leve não tem efeito.
- **Previsão em toda reunião.** A tela mostra "Deve levar uns N min · passaram M:SS" em qualquer tipo.
  A conta sai do tempo real: no fim de cada rodada completa o `sessao.json` ganha `processamento`
  (`segundos`, `audio_s`, `motor`, `leve`, `daily`) e `pipeline.estimar` usa a mediana das 5 últimas
  do mesmo jeito (daily ou não, rápido ou leve; fora as que caíram na reserva e as de menos de 5 min).
  Sem histórico vale o palpite de 0,2 vez a duração (os 13 min 55 s para 68 min acima); o do modo leve,
  0,25, é conta, não medição. A daily usa o mesmo palpite até a primeira daily no motor novo. A
  mensagem de alongar da daily ficou, sem o número. Em 08/12/2026, a pedido do Pedro ("achei
  positivo"), ela passou a aparecer em toda ata fechada, não só na daily.
- Achado da conferência por foto da tela: o primeiro texto do link ligado passava da largura da janela
  e saía cortado; encurtado. E o teste do intervencionista escrevia no `atas.log` de verdade a cada
  rodada da suíte (as linhas `alinhamento-valter` do log são de teste, não de reunião); corrigido.

### Os blocos da ata vão ao Claude ao mesmo tempo (07/12, noite) · ✅ medido com o Claude de verdade
Com a separação resolvida, a parte do Claude virou a maior fatia: na reunião de 68 min, 3 min 50 s de
estruturação e 2 min de avaliação interna, em 13 min 55 s. Reunião acima de 60 min é estruturada em
blocos de 40 min, e um bloco não depende do outro (só a consolidação, no fim, precisa de todos), mas
iam em fila. Agora vão juntos (`estruturar_em_paralelo`, padrão 3; `1` volta à fila). Vale para a ata
normal e para a daily em blocos.

**Medido** numa cópia da reunião de 68 min (2 blocos + consolidação, Claude de verdade, a reunião
real não foi tocada): **133,5 s contra 230,1 s** em fila. Ata equivalente: 12 decisões, 22
encaminhamentos, 9 perguntas, 17 riscos e 0 itens sem origem, contra 12, 20, 8, 17 e 0 (a diferença é
a variação normal entre duas rodadas do modelo). Custo igual (US$ 1,02 contra 0,98): são as mesmas
chamadas. Com 3 blocos (reunião de 80 a 120 min) o ganho é maior. `segundos` na ata passou a ser
tempo de relógio, não a soma das chamadas. Testes em `tests/test_v21.py`.

Não feito: rodar a avaliação interna junto com a compactação do áudio (1 min 19 s nessa reunião).
As duas etapas gravam no `sessao.json`, e duas threads gravando nele é risco que o ganho não paga.

### O que foi testado e descartado
- **Aproximar a segunda passada** (fundir os grupos mais parecidos, âncoras nos grupos relevantes, um
  vetor por turno). Na reunião de 62 min concordavam com o método atual em 81%, 57% e 46% do tempo de
  fala. Contra gabarito de verdade (duas reuniões do corpus público AMI, quem-falou-quando anotado por
  gente), tempo de fala no grupo errado, perfil da daily: reunião de 14 min, atual 43%, fusão 51%,
  âncoras 64%, por turno 58%; reunião de 17 min, atual 56%, fusão 49%, âncoras 60%, por turno 51%.
  Nenhuma ganha nas duas. Não entraram, e com a passada única exata ficaram sem motivo.
- **Separação na placa de vídeo.** Com a placa livre (Ágora fechado), 1 min de áudio levou 72 s na
  placa contra 8 s no processador, e deu grupos diferentes. Descartada; o venv de teste foi apagado.
- **Informar os participantes na partida** segue valendo (modo `informado`), mas já não economiza
  tempo: o segundo corte agora é de graça.

### Achado de qualidade (resolvido em parte no mesmo dia: ver §24)
Contra o gabarito do AMI a separação erra bastante mesmo com o número de pessoas informado: 41% e 51%
do tempo de fala no grupo errado nas duas reuniões de 4 pessoas (uma voz dominante engole as outras).
Ressalva: é inglês, com microfone de lapela, e não o áudio de chamada em português das reuniões do
Pedro; não vale como nota do Ágora. Mas combina com o que se vê nas dailies (24 dos 44 min de fala num
grupo só). O que mudou: o agrupamento agora custa décimos de segundo e existe um medidor com gabarito,
então testar outro agrupador ou outro modelo de voz ficou barato. É o próximo passo de QUALIDADE, e
precisa de uma reunião do Pedro com quem-falou-quando conferido por ele para valer.

Achado lateral que continua: cada janela do Ágora mantém o modelo de transcrição na placa de vídeo
depois de terminar; duas abertas enchem os 4 GB.

## 24. Quem falou o quê: o modelo de voz era o problema (07/12/2026, noite) · ✅ medido · ⏳ falta o Pedro conferir de ouvido
Depois da velocidade (§23), o maior defeito do Ágora: a separação punha quase toda a fala num
participante só. Suspeita inicial, o agrupamento. Estava errada, e a ordem das medições mostra por quê.

**1. O teto.** Três reuniões do corpus público AMI (4 pessoas cada, 14, 17 e 25 min, quem-falou-quando
anotado por gente). Se cada trecho fosse para a pessoa certa, o erro seria de **2,7%** do tempo de
fala; o Ágora dava **48%**. A segmentação (onde há fala, onde troca a voz) é boa.

**2. Trocar o agrupamento não resolve.** Com os mesmos vetores de voz: ligação média, Ward, centroide,
k-médias, espectral, refino, centralizar, reduzir dimensões, agrupar só trechos longos. Tudo entre
30% e 60%.

**3. O vetor de voz é que estava ruim.** Em trechos limpos de 3 a 6 s de uma pessoa só, a pergunta
"estes dois trechos são da mesma pessoa?":

| Modelo de voz | Erro no AMI (inglês) | Erro "é o Pedro?" (reuniões reais, português) |
|---|---|---|
| `embedding.onnx` (CAM++ da 3D-Speaker, em uso desde julho) | 26 a 30% | 35,2% |
| WeSpeaker ResNet34-LM | 0,1 a 3,2% | 2,7% |
| NeMo TitaNet-small | 0,6 a 4,3% | 1,1% |
| WeSpeaker CAM++ LM | 0,2 a 4,7% | 2,9% |
| 3D-Speaker ERes2NetV2 | 0,4 a 4,0% | 0,3% |

O teste em português usa 468 trechos das 6 reuniões mais recentes com áudio guardado: os do canal do microfone são sempre o
Pedro, os da chamada nunca são. Não é gabarito da chamada (microfone e chamada soam diferente, o que
ajuda), mas é português, é o áudio real, e a ordem dos modelos é a mesma do inglês.

**4. Só trocando o modelo, com o agrupamento de sempre**, erro da separação inteira no AMI:

| Modelo de voz | Nº de pessoas informado | Modo teto (não informado) | Custo dos vetores |
|---|---|---|---|
| `embedding.onnx` (antes) | 48,0% | 46,9 a 49,2% | 1x |
| **TitaNet-small (padrão agora)** | **8,0%** | 7,9 a 8,3% | 1,3 a 1,5x no AMI; igual nas reuniões reais |
| WeSpeaker ResNet34-LM | 6,4% | 6,4 a 6,5% | 2 a 3x |
| WeSpeaker CAM++ LM | 10,5% | 7,5 a 12,7% | 1 a 1,8x |
| ERes2NetV2 | 16,3% | 8,5 a 16,8% | 9 a 10x |

**5. Nas reuniões reais de 07/12** (sem gabarito; separação de produção, modo teto):

| | Modelo antigo | TitaNet-small | ResNet34-LM |
|---|---|---|---|
| Daily de 62 min, minutos por grupo | **25,0** · 6,0 · 4,1 · 1,9 · 1,5 · 1,5 · 1,3 · 1,1 · 1,1 … | 10,9 · 7,8 · 7,0 · 5,3 · 4,9 · 4,8 · 2,5 · 1,3 … | 10,9 · 7,7 · 6,9 · 5,8 · 4,1 · 3,2 · 3,0 · 2,7 … |
| Reunião de 68 min, minutos por grupo | **30,4** · 7,4 · 1,4 · 0,9 · 0,4 | 23,6 · 16,3 · 0,4 · 0,1 · 0,1 | 27,2 · 8,1 · 4,2 · 0,9 |
| Tempo da separação (68 min) | 127 s | 125 s | (vetores: 233 s contra 118 s) |

Na daily, dois modelos de famílias diferentes acham oito vozes com tempos quase iguais e concordam em
79% do tempo de fala; o antigo concorda com eles em 42 a 46%. Na reunião de 68 min concordam entre si
em 77% e divergem em como repartir as vozes menores. Mudar o limiar de 0,6 para 0,8 não muda o
resultado do TitaNet (100% e 99,7% de concordância consigo mesmo).

**Decisão:** o padrão passa a ser o **TitaNet-small** (`local/models/diar/nemo_en_titanet_small.onnx`,
40 MB). Mesmo tempo de processamento do antigo, erro seis vezes menor no gabarito, o melhor dos modelos
rápidos no teste em português. O ResNet34-LM é um pouco melhor no gabarito (6,4% contra 8,0%), mas os
vetores custam de 2 a 3 vezes mais, o que devolveria uns 2 a 3 minutos à separação de uma reunião de 1 hora.

Como ficou no código:
- `diar_nucleo.modelo_voz()` decide o arquivo: `diar_modelo_voz` no config (ou `ATAS_DIAR_MODELO_VOZ`)
  → o padrão → o antigo, se o novo não estiver na máquina. `"diar_modelo_voz": "embedding.onnx"` volta
  ao antigo. Vale para os dois motores e para a comparação com a voz de referência do áudio de celular.
- A saída do `diarize.py` e o `transcricao.json` (`diarizacao.modelo_voz`) dizem qual modelo rodou.
- Os dois motores continuam idênticos com o modelo novo (`conferir` no trecho real de 10 min: 109, 89 e
  92 turnos iguais nos três cortes).
- Baixar: `https://github.com/k2-fsa/sherpa-onnx/releases/download/speaker-recongition-models/nemo_en_titanet_small.onnx`
  (o nome da pasta tem esse erro de grafia mesmo). Origem: NVIDIA NeMo, `titanet_small`.

O que NÃO está provado, com todas as letras:
- **Não há gabarito de chamada em português.** A evidência é: gabarito em inglês, teste "é o Pedro?" em
  português, e a concordância entre modelos independentes nas reuniões reais. Falta o Pedro ouvir.
  Conferência de 10 segundos: na daily de 07/12 às 09:00 falaram umas oito pessoas ou uma falou mais
  da metade do tempo? Na reunião das 16:30, houve duas vozes principais do outro lado?
- **As atas antigas não mudam.** Continuam com a separação do modelo antigo. Refazer exige
  `processar --forcar transcricao` (só nas que ainda têm áudio, 30 dias) e muda a ata.
- **Os limiares do áudio de celular** (`SIM_MIN` 0,45 e margem 0,10 em `celular.py`) foram escolhidos
  com o modelo antigo. No modelo novo o Pedro contra o Pedro dá 0,65 em média e o Pedro contra outra
  pessoa 0,22 (trechos curtos), então os limiares seguem coerentes, mas não foram recalibrados.
- **Grupos-fantasma.** O corte final do modo teto ainda deixa grupos de segundos (0,1 a 0,4 min) que
  viram "Participante 4", "Participante 5". Com vetores bons, o caminho é mandar o resto ao grupo
  relevante mais parecido em vez de cortar em n; fica para quando houver gabarito do Pedro.

Lição: a suspeita era o agrupamento ("é o botão sensível", dizia a arquitetura), e o trabalho teria
ido em trocar agrupador. O que achou a causa foi medir o teto primeiro (2,7%: a segmentação presta) e
depois medir a peça seguinte sozinha, em trechos limpos (28% de erro: o vetor não presta).

## 25. Modo entrevista (09/12/2026) · ✅ usado na primeira entrevista real e calibrado com ela no mesmo dia

**Pedido.** Na manhã da entrevista da Phenosync: "o intervencionista deve estar impecável e super rápido",
"respostas mais rápidas para responder as perguntas da entrevista", num painel ao lado do Meet.

**O que a revisão achou antes de mexer** (lendo os `intervencoes.jsonl` de verdade, não a descrição):
- O intervencionista já tinha rodado em 10 reuniões, e a arquitetura dizia "não usado numa reunião real".
- Nas 3 últimas reuniões (04/12 e as duas de 08/12), **34 chamadas, 34 erros, nenhum cartão**: limite da
  conta e login vencido, com a segunda conta livre. A troca de conta só existia no `claude -p` da ata.
- O projeto "Ágora" disparava com a palavra "agora": mais de 30 chamadas gastas, o gatilho mais frequente.
- O desenho não serve para entrevista: até 30 s de janela do ao vivo, 4 a 13 s de um `claude -p` novo com
  leitura de arquivo, e a pergunta com "você" só dispara depois que ele começa a responder.

**O que foi feito** (detalhe em `ARQUITETURA.md` §23):
- `ao_vivo.py` ganhou o modo **pausa**: a fala vira texto ~1 s depois que a pessoa para.
- `entrevista.py`: turno do entrevistador fechado por silêncio, portão sem IA, **Claude em sessão viva**
  (haiku, esforço low, dossiê no prompt), painel escrito enquanto a resposta chega, Ctrl+Alt+R.
- Dossiê da Phenosync em `local/entrevista/dossie.md` (fora do git): currículo enviado, site e AWS ligada
  ao que ele já fez, com o que ele NÃO fez escrito com todas as letras.
- No intervencionista: troca de conta e "Ágora" fora do gatilho com "agora".

**Medido.** Do fim da pergunta ao primeiro texto no painel: **2,13 s de mediana, 2,26 s no pior** (7 falas de
voz sintética, Claude e painel de verdade). Antes: 40 a 60 s. Custo de 7 respostas: US$ 0,005.

**Como foi conferido.** Um fork escreveu 92 testes de unidade em paralelo, sem ver o ensaio, e achou 4
defeitos antes do uso: pergunta transcrita sem "?" não disparava; "—." ia para o painel como resposta;
falha na pergunta que cresceu não era refeita; "Tudo bem, qual banco você prefere?" caía como cumprimento.
Os quatro consertados no mesmo dia. Suíte: 352 rápidos + 8 lentos.

**Primeira entrevista real (09/12, 10:00, 33 min) e calibração.** Rodou sem erro: 55 chamadas, 40 respostas,
2,64 s de mediana do fim da pergunta ao texto, US$ 0,024. O que a leitura do registro mostrou e o que mudou:
- A apresentação da empresa disparou 14 chamadas em 6 minutos (pergunta retórica) → turno com mais de 20 s
  só passa pergunta feita a ele. As mesmas 55 chamadas repetidas contra o portão novo: 33 passam, 13 de 13
  perguntas de verdade mantidas, ruído de 27 para 6.
- 16 de 40 respostas com comentário, instrução ou terceira pessoa ("Pergunta aberta: …", "Diga: …", "Pedro
  tem 20 anos") → prompt `entrevista-2` e filtro de saída; na repetição com o Claude de verdade, nenhuma.
- O painel negou o que ele fez ("IoT em produção, ainda não") porque o dossiê veio do currículo →
  `base.md` com a vida profissional inteira, lido junto do dossiê da vaga, e a regra de só dizer "ainda não"
  para o que o dossiê nega.
- 13 linhas "e-mail." inventadas no canal da chamada → fala curta com confiança baixa é descartada (13 de
  13 no áudio da sessão, 6 de 6 falas curtas de verdade mantidas).
- Sessão gravada como "cliente" com projeto errado → corrigida para carreira.
Suíte: 412 rápidos + 8 lentos. Detalhe e limites em `ARQUITETURA.md` §23.

**Falta.** Uma segunda entrevista para conferir a calibração (o gabarito veio de uma só). Saber se ele lê o
painel: nas três perguntas em que a resposta do painel era melhor que a dele, não usou. Um comando que monte
o dossiê da vaga sozinho a partir de `hermes/curriculos/base/fatos.json` e da vaga.

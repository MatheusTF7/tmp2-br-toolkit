# Plano de implementação até a v1

Plano de 22/12/2026. Complementa a seção "Ordem de execução" do [README](../README.md).

## Definição de v1

Numa instalação nova do aplicativo, o jogador consegue:

1. apontar a pasta do jogo;
2. revisar e aprovar perguntas numa biblioteca persistente;
3. sortear um lote de N perguntas;
4. gerar os áudios em lote;
5. ver a prévia, aplicar, jogar e restaurar os originais.

Tudo isso com histórico, recuperação após falha e um executável distribuível. A geração de perguntas por LLM local é o item que pode ser cortado primeiro (ver v0.9).

## Ponto de partida

- A descoberta em `local_question_reader.py` encontra as posições, mas devolve só o conteúdo (texto, alternativas, áudio). Não guarda **onde** cada campo está: arquivo, linha do array, chave do campo, entrada de voz. Sem isso não dá para escrever no jogo.
- Existem dois caminhos de descoberta: o formato fictício `question-fixture.v1` em `question_preview.py` e o leitor real. Os testes exercitam principalmente o fictício.
- O catálogo fica só na memória da API desktop. Não há biblioteca persistente, revisões nem histórico.
- O áudio passa em base64 pela ponte JS, e `NarrationGenerator` carrega o modelo Piper a cada chamada. Tudo roda de forma síncrona dentro da chamada da API. Funciona para uma pergunta, mas não aguenta um lote.
- Biblioteca e Mix Shuffle dividem a mesma página e o mesmo `installation.js`, com alternância por flags.

## Princípio de ordem

**A prova controlada vem antes de tudo.** Biblioteca, sorteio e histórico só valem alguma coisa se uma troca real funcionar no anfitrião, nos celulares e na pontuação. Por isso a v0.2 faz apenas o mínimo necessário para escrever com segurança, e a v0.3 é a prova.

---

## v0.2: Base para escrita

**Mapa de escrita** (concluído)

- `discover_installation` devolve um `Discovery` com um `SlotMap` por posição:
  - o arquivo do catálogo, o caminho JSON até a linha e as chaves de enunciado, roteiro, introdução, texto e marcação das alternativas;
  - para cada faixa, o arquivo de índice, o caminho até a entrada, as chaves do nome e do roteiro e o formato do áudio;
  - o SHA-256 de cada arquivo envolvido (`SlotMap.files` lista cada um uma vez).
- O mapa fica só em memória. `discover_local_position` continua entregando à interface apenas `positions` e `blocked`.
- Cada posição bloqueada traz o motivo.
- A narração é identificada pela faixa presente em todas as posições. A âncora (roteiro igual ao enunciado) só desempata. Uma âncora bloqueada não derruba mais as demais posições.
- Se o roteiro nunca difere do enunciado, a descoberta bloqueia em vez de adivinhar qual campo é a fala.
- Conferido na instalação local: o mesmo número de posições do leitor anterior, todas com mapa. Os únicos bloqueios são alternativas visualmente repetidas.

**Um único caminho de descoberta** (concluído)

- Formato `question-fixture.v1` removido.
- `tmp2_br_toolkit/synthetic_installation.py` gera uma árvore com nomes inventados e a mesma forma genérica: catálogo PT-BR, pastas por id, JSON de voz e cabeçalho Ogg Vorbis falso. Fica no pacote porque o `preview_demo` também usa o gerador e substitui os cabeçalhos por tons reais.
- Os dois achados desta etapa (âncora única e bloqueios sem motivo) foram resolvidos no mapa de escrita.

**Escrita de JSON preservando o formato** (concluído)

- `json_patch.patch_json` substitui só os bytes de cada valor indicado por caminho. Indentação, ordem das chaves, quebras de linha, BOM e os demais valores ficam intactos.
- O valor novo segue o estilo detectado no arquivo: acentos crus ou `\uXXXX`, `\/` e hexadecimal maiúsculo. Arquivos sem nenhum acento não revelam o estilo. Neles vale `prefer_ascii`, que a troca deve preencher com o estilo do catálogo.
- Recusa chaves repetidas no caminho, caminhos ausentes, objetos e listas inteiras. Depois de aplicar, confere que o JSON mudou apenas nos valores pedidos.
- Conferido na instalação local, sem gravar: todos os valores do catálogo e dos índices são recodificados byte a byte. Uma troca completa de pergunta, roteiro, introdução e alternativas altera só o trecho da linha correspondente.

**Configuração do projeto**

- Criar `pyproject.toml` com a configuração do Ruff e do Pytest.
- Opcional: CI no `windows-latest` só com os testes sintéticos.

## v0.3: Prova controlada (Fase 1)

**`backup.py`** (concluído)

- Um repositório por instalação em `%LOCALAPPDATA%\TMP2 BR Toolkit\backups\<chave da pasta>`. Os originais ficam guardados pelo hash, em somente leitura, com um `manifest.json` que liga cada caminho ao hash e ao tamanho do original.
- `capture` funciona como tudo ou nada: só copia se cada arquivo ainda tiver o hash visto na descoberta. Confere o hash da cópia antes de registrar. Um arquivo já capturado nunca é substituído.
- `restore` recebe o estado aplicado esperado e verifica tudo antes de escrever. Pula arquivos já originais. Se algum arquivo estiver em estado inesperado (por exemplo, depois de uma atualização do jogo), interrompe, a menos que o usuário confirme `force`. Ao final, confere byte a byte.
- A identificação da versão do jogo é por arquivo: o original registrado no manifesto, o último estado aplicado ou "divergente". Guardar o estado aplicado é tarefa do `apply.py`.
- `safe_files.atomic_write` (arquivo temporário, `fsync` e `os.replace`) fica disponível para o `apply.py`.

**`changeset.py`** (concluído)

- `audio_targets(slot, pergunta)` diz qual roteiro sintetizar e em que formato exato. `NarrationGenerator.synthesize` devolve os bytes já codificados nesse formato.
- `build_changeset(raiz, slot, pergunta, áudios)` monta em memória a linha do catálogo, o índice de voz e os `.ogg` novos. Cada `FileChange` carrega `{arquivo, hash esperado, novos bytes}`.
- `ChangeSet.originals` alimenta `BackupStore.capture`. `ChangeSet.applied` é o estado que `restore` deve esperar.
- Recusa arquivos alterados desde a leitura, número de alternativas diferente, alternativas repetidas, gabarito inválido, áudio ausente ou em outro formato, e introdução numa posição que não tem introdução.
- Antes de devolver, relê os bytes planejados seguindo o `SlotMap` e confere que a pergunta foi aplicada como esperado.
- Ensaio em memória na instalação local, com a voz ativa: 4 arquivos numa posição com introdução e síntese em cerca de 3 s.

**`apply.py`** (concluído)

- `game_process.py` confirma que o jogo está fechado sem depender do nome do processo, com duas verificações:
  - processos cujo executável está dentro da pasta do jogo, ou que são um dos `.exe` da pasta mais próxima acima dela (o lançador do pacote);
  - arquivos da troca abertos por outro programa (abertura exclusiva).
- `Installer.apply` faz, nesta ordem:
  1. confere que não há journal pendente;
  2. confere que o jogo está fechado;
  3. confere os hashes do changeset;
  4. confere que os arquivos já capturados estão originais ou exatamente como a toolkit os deixou;
  5. captura e verifica os originais;
  6. guarda o estado anterior de cada arquivo;
  7. grava o journal;
  8. aplica os arquivos com gravação atômica e confere cada um;
  9. registra `applied.json` e apaga o journal.
- Se a gravação falhar, desfaz para o estado anterior, que pode ser uma troca já aplicada, e não necessariamente o original.
- Se o processo cair no meio, `recover()` na reabertura completa a aplicação (se todos os arquivos já estiverem gravados) ou desfaz, e remove os temporários que sobraram. Arquivos em estado inesperado exigem revisão (`force`).
- `restore()` volta tudo ao original esperando os hashes de `applied.json`, limpa as posições ocupadas e mantém o log.
- Pendente na interface: avisar se a pasta selecionada não parece ser a instalação usada pelo jogo (nenhum `.exe` dentro dela ou acima dela), porque nesse caso a verificação de processo não enxerga o jogo.

**Restaurar**

- Copia os originais de volta e confere byte a byte.

**Interface** (concluído)

- Na prévia do Mix Shuffle, **Aplicar troca de teste** aparece depois de gerar a narração e usa exatamente os áudios ouvidos. A confirmação explícita exige marcar "O jogo está fechado".
- Em Instalação, o cartão **Trocas na instalação** lista as posições alteradas e oferece **Restaurar originais** (com a mesma confirmação), **Recuperar** para uma troca interrompida e a revisão de arquivos divergentes com opção de forçar.
- Um indicador no menu lateral mostra "Jogo original", "N troca(s) aplicada(s)" ou "Recuperação pendente".
- Aviso quando a pasta não contém o executável do jogo: a troca numa cópia não aparece no jogo.
- Coberto por testes da API e por um teste de ponta a ponta numa janela oculta (prévia, aplicar, conferir e restaurar), com TTS falso e árvore sintética.

**Checklist manual em sala privada**

- Enunciado e alternativas no anfitrião e nos celulares.
- Pontuação correta.
- Narração e introdução.
- Restauração.
- Os resultados ficam nas notas privadas.

**Critério de saída:** a troca aparece certa e a restauração é idêntica. Se o jogo usar outro índice ou cache, corrigir a descoberta antes de seguir.

## v0.4: Infraestrutura de lote e biblioteca persistente (início da Fase 2)

**`store.py` com SQLite em `%LOCALAPPDATA%`** (concluído)

- Migrações via `user_version`. Uma biblioteca criada por uma versão mais nova da toolkit é recusada.
- Tabelas atuais: `questions` (UUID interno estável, `external_id` do catálogo JSON), `revisions` (uma por mudança de conteúdo, com origem e revisão factual) e `listenings` (escuta por hash do roteiro e voz).
- As tabelas de lotes, aplicações e correções entram como migrações na v0.6/v0.7, quando o formato delas estiver definido.
- `questions.py` concentra a validação do conteúdo e a busca de enunciados parecidos, usadas pela importação, pelo editor e pela troca.
- Importar e exportar usam o formato de catálogo `schemaVersion 1`. Os campos `difficulty` e `notes` são opcionais e ignorados por leitores antigos, então não foi preciso criar uma versão 2.

**Fluxo de status** (concluído no backend)

- `rascunho → aprovada → arquivada`, com reabertura.
- Aprovar exige a revisão factual marcada na revisão atual e a narração **ouvida**. Se a pergunta tiver uma `introductionScript` própria, a introdução também precisa ter sido ouvida.
- Editar uma pergunta aprovada a devolve a rascunho e zera a revisão factual. A escuta continua valendo enquanto a fala não mudar.
- Pendente: a interface registrar a escuta quando o player tocar até o fim.

**Jobs em segundo plano** (concluído na v0.6)

- A geração de áudios do lote roda numa thread, com progresso consultado pela interface e cancelamento.
- A voz é carregada uma vez e reutilizada.

**Cache de áudio em arquivo** (concluído no backend)

- `audio_cache.py`: a chave é `sha256(roteiro, identidade da voz, filtro, formato alvo)`. A identidade da voz é `chave:hash dos pesos`.
- Uma edição na fala gera uma chave nova, então o cache se invalida sozinho. Um arquivo danificado é descartado e sintetizado de novo. Limpar o cache só remove clipes.
- A API desktop carrega cada voz uma vez por sessão e consulta o cache antes de sintetizar. Na máquina local: cerca de 0,8 s para carregar a voz, 0,2 s por síntese e 6 ms quando o clipe vem do cache.
- A interface recebe a URL local do cache em vez de base64.

**Biblioteca na interface** (concluído)

- Tela própria, separada do Mix Shuffle. Tabela com filtros por status (com contagens), tema e busca.
- Editor com validação ao vivo (enunciado, alternativas, gabarito, repetições, roteiro) e aviso de enunciados parecidos na biblioteca e nas posições instaladas.
- Painel de revisão e aprovação com a lista do que falta. A escuta é registrada quando o player toca até o fim, e o áudio vem do cache por URL local (`file://`).
- Lista de revisões com "Restaurar esta versão". Importar catálogo JSON ou o inicial, e exportar as aprovadas.
- O Mix Shuffle passou a usar só as perguntas aprovadas, identificadas pelo UUID da biblioteca. O catálogo carregado na hora saiu da interface.
- A interface foi dividida em `installation.js`, `library.js` e `shuffle.js`. Os scripts novos ficam em escopo próprio para evitar colisões de nomes.
- Coberto por testes da API e por um teste de ponta a ponta numa janela real: criar, validar, aprovar, editar, importar e filtrar na Biblioteca, depois aplicar e restaurar pelo Mix Shuffle. A janela precisa estar visível, porque o WebView2 não carrega mídia numa janela oculta.

**Pendente na v0.4 (resolvido)**

- Resolvido: a troca de teste usa o formato de cada faixa registrado no `SlotMap` e recebe os áudios gerados e os originais por URL local, sem base64. Só a amostra curta da voz, em Modelos, continua em base64.

## v0.5: Fix Questions (Fase 2) (concluído)

**Analisador sobre as posições originais**

- A descoberta deixou de bloquear posições com alternativas repetidas (depois de normalizar maiúsculas, espaços e largura), alternativa vazia ou gabarito ausente ou duplicado. Elas entram na lista com os problemas anotados e com os índices das alternativas envolvidas. Na instalação de teste: 915 posições, nenhuma bloqueada, 2 com alternativas repetidas.
- Áudio em formato diferente da maioria das posições vira aviso. Roteiro diferente do enunciado vira só informação.
- A análise lê sempre o conteúdo original, a partir do backup quando o arquivo já foi alterado. Assim, uma posição mantém o diagnóstico enquanto outra pergunta a ocupa.

**Revisão e aplicação**

- Tela própria com o original e a correção lado a lado e os campos problemáticos destacados.
- A correção é uma pergunta da biblioteca ligada à posição e ao hash do conteúdo original (tabela `corrections`, migração 2). Reaproveita revisões, revisão factual e aprovação, mas não entra no sorteio. Se o jogo mudar o original, a correção aparece como desatualizada e não é aplicada.
- Roteiro igual ao original mantém o áudio gravado do jogo, tirado do backup quando preciso. Só um roteiro alterado exige gerar e ouvir a narração.
- **Aplicar correções aprovadas** usa `build_batch`: um changeset de várias posições que altera o catálogo compartilhado uma vez só. É o ensaio do lote da v0.6.
- **Desfazer** usa `build_revert`: devolve as linhas da posição no catálogo e os arquivos da pasta dela ao original, sem mexer nas outras posições. Desfazer todas resulta numa instalação idêntica byte a byte.
- O journal e o `applied.json` passaram a registrar várias posições por troca. Uma posição devolvida ao original sai da lista.
- Coberto por testes de unidade e da API e por um teste de ponta a ponta numa janela real: corrigir duas posições (uma mantendo o áudio, outra com roteiro novo), aplicar, desfazer uma, restaurar.

**Fica para depois**

- Sugestões automáticas de texto (por exemplo, uma alternativa nova para substituir a repetida) dependem do gerador local da v0.9. Por enquanto, a sugestão é o original com o gabarito mantido quando ele não é ambíguo.
- Ouvir o áudio original na tela do Fix Questions.

## v0.6: Mix Shuffle em lote (Fase 3) (concluído)

**`shuffle.py` como função pura**

- Entrada: candidatas (com aplicações, última saída e se estão no jogo), posições, filtros, tamanho, intervalo de repetição e semente. Saída: o lote, o déficit, quantas ficaram de fora pelo intervalo e os motivos de exclusão. As mesmas entradas com a mesma semente dão o mesmo lote.
- Prioridades: nunca aplicadas, as mais novas primeiro; menos aplicadas; há mais tempo fora do jogo. Empates pela semente.
- Sorteio sem reposição, uma pergunta por posição, só em posições com o mesmo número de alternativas. A introdução da posição é sempre gerada para a pergunta nova, na mesma troca.
- Se faltarem candidatas, o lote fica menor e a prévia explica o déficit. Um botão flexibiliza o intervalo e sorteia de novo com a mesma semente.

**Base e lote anterior** (`batch.py`)

- `plan_batch` calcula o estado que cada posição deve atingir e devolve só o que muda. Posições do lote anterior que o sorteio não reaproveita voltam à base: o original, ou a correção aprovada se a opção estiver marcada (ou se ela já estava instalada). As correções aprovadas podem entrar no mesmo lote.
- `build_batch` passou a aceitar, na mesma troca, perguntas novas e posições que voltam ao original.

**Fluxo**

1. Configurar.
2. Sortear: a prévia mostra o que entra, o que sai e o que fica preservado. Nada é gravado.
3. Gerar os áudios pendentes num job em segundo plano, com progresso (consulta a cada 250 ms) e cancelamento. Os clipes ficam no cache, e um job cancelado não perde os prontos.
4. Aplicar exatamente o lote da prévia. Se a instalação ou alguma pergunta mudou depois do sorteio, a aplicação é recusada.

**Histórico** (migração 3: `batches`, `batch_items`, `applications`)

- Gravado só depois da aplicação completa, para qualquer gravação: lote, troca de teste, correção, desfazer ou restaurar. Cada lote guarda a data, a semente, os filtros e a revisão de cada pergunta por posição. `applications` guarda a quantidade de aplicações, a última aplicação e a última saída do jogo.
- Prévia, cancelamento e falha não consomem perguntas. Restaurar os originais registra a saída das perguntas, mas não apaga o histórico.

**Medições e correções**

- Na instalação de teste, com as 5 perguntas do catálogo inicial aprovadas numa biblioteca temporária, sortear um lote de 5 leva 0,11 s.
- O teste de ponta a ponta revelou uma condição de corrida: as primeiras chamadas da interface chegam ao mesmo tempo, e duas podiam abrir e migrar a biblioteca em paralelo. A abertura da biblioteca e a descoberta agora ficam atrás de uma trava. Um teste com 8 chamadas simultâneas falha 10 de 10 vezes sem a trava e passa com ela.

## v0.7: Histórico e recuperação (concluído)

- **Tela Histórico:** lotes, trocas de teste e reproduções com data, semente, filtros e, por posição, a pergunta, a revisão gravada, se há revisão mais nova e quantas vezes foi aplicada. O lote instalado fica marcado.
- **Reproduzir um lote:** `history_reproduce` monta o plano com as mesmas posições, perguntas e **revisões gravadas** (`question_revision`) e o entrega à prévia do Mix Shuffle. Áudios e aplicação seguem o fluxo do lote. Reproduzir recusa perguntas arquivadas e posições que não existem mais ou mudaram de número de alternativas. A reprodução entra no histórico com `reproduces`.
- **Divergência e nova linha de base:** `Installer.diverged()` lista os arquivos capturados que não estão nem originais nem como a toolkit os deixou. Enquanto houver divergência, sortear e reproduzir são recusados e a Instalação mostra o aviso. `new_baseline()` faz três coisas:
  - devolve ao original os arquivos que a toolkit ainda tem como os deixou, para nenhuma posição misturar versões;
  - arquiva o manifesto anterior em `baselines/` e esquece os originais dos arquivos alterados, que serão capturados de novo na próxima troca;
  - limpa as posições da toolkit.

  O histórico registra a saída das perguntas.
- **Injeção de falhas nos testes:**
  - disco cheio antes do journal;
  - arquivo travado antes de gravar e no meio de uma troca com restauração;
  - falha no último arquivo;
  - restauração com arquivo em uso;
  - queda durante o desfazer, concluída na recuperação;
  - falha no meio da nova linha de base, que pode ser repetida.

  Em todos os casos, a instalação termina no último estado íntegro.
- **Papéis dos campos lembrados:** um teste intermitente mostrou que a descoberta dependia de posições com roteiro diferente do enunciado para saber qual campo é qual. Se a toolkit colocasse perguntas com roteiro igual ao enunciado em todas elas, **todas as posições sumiam**. Agora a descoberta devolve os papéis (`roles`), e a API os guarda em `roles.json`, junto do backup da instalação. Eles são usados só quando a dedução fica ambígua e só se ainda forem coerentes com os arquivos. O teste novo falha sem os papéis guardados.

## Trilha contínua: fluxo da interface

Montar o esqueleto já na v0.2–v0.4 e preencher a cada versão:

- **Painel inicial:** estado da instalação (original, lote N aplicado ou divergente), voz ativa e o próximo passo sugerido.
- **Assistente de primeira execução:** pasta, leitura, descoberta e snapshot pronto.
- **Navegação:** Painel · Biblioteca · Mix Shuffle · Fix Questions · Histórico · Configurações (Modelos e Aparência juntos).
- **Uma página e um módulo JS por tela:** módulos ES nativos, sem etapa de build. Dividir o `installation.js` atual.
- **Indicador fixo** no menu lateral: "Jogo original" ou "Lote aplicado".

## v0.9: Geração local de rascunhos (concluído)

- **`DraftProvider`** ([drafts.py](../tmp2_br_toolkit/drafts.py)): recebe mensagens e um JSON Schema e devolve JSON.
  - A primeira implementação (`LocalChatProvider`) usa a API compatível com OpenAI de um servidor local: o `llama-server` do llama.cpp com um modelo GGUF, o Ollama ou o LM Studio.
  - A resposta vem restrita ao esquema (`response_format: json_schema`), com o número de alternativas fixo.
  - Só aceita endereços desta máquina (loopback), então nenhum prompt sai do computador.
- **Configuração** em Modelos > Gerador de rascunhos: detecta os endereços usuais (Ollama 11434, llama-server 8080, LM Studio 1234), lista os modelos do servidor e salva em `drafts.json`. O app não baixa nem empacota modelos de linguagem.
- **Pedido** por tema ou conhecimentos gerais, com quantidade (1 a 10), dificuldade e 3 ou 4 alternativas. As perguntas que já existem no tema vão no prompt para não serem repetidas.
- **Validação:** cada pergunta passa por `validate_content`, pelos limites de tamanho e pela recusa de "todas/nenhuma das anteriores". A checagem de duplicatas compara com a biblioteca, com as posições instaladas e com o resto da geração. Descartadas aparecem com o motivo.
- **Até 3 rodadas** para completar a quantidade.
- **Alternativas embaralhadas:** os modelos tendem a pôr a resposta certa em primeiro.
- **Roteiro igual ao enunciado:** a paráfrase do modelo mudava o sentido nos testes.
- **Destino:** tudo entra como `rascunho`, com fonte `gerada` e uma nota com o nome do modelo. Nada é aprovado automaticamente: continuam valendo a revisão factual e a escuta.
- **Geração em segundo plano**, com progresso e cancelamento entre rodadas. Na Biblioteca, o cartão "Gerar rascunhos" lista os criados, com botão para abrir no editor, e os descartados.
- **Medido com Ollama e um modelo de 7B para programação (Q4):** 3 a 4 perguntas em 20 a 60 s, no formato certo, mas com erros factuais frequentes. Recomendação na interface: modelo de instrução multilíngue de 7B ou maior.

## v1.0.1: Melhorias de uso (concluído)

- **Temas da geração:** coleções Conhecimentos gerais, Todos os temas, Cultura pop e Cultura nerd/geek, os temas da biblioteca ou um tema livre. Para pop e geek, o prompt pede fatos que não mudam com o tempo.
- **Escala da geração:** até 500 perguntas por geração, com 5 por pedido e de 1 a 4 pedidos simultâneos. O orçamento de pedidos cresce com a quantidade. A checagem de parecidas usa os limites rápidos do `SequenceMatcher` antes da comparação completa.
- **Narração junto da geração:** cada rascunho salvo vai para uma fila de síntese (narração e introdução) que roda em paralelo com os próximos pedidos. A síntese do Piper passou a ter uma trava global, porque o eSpeak NG não é seguro entre threads.
- **Aprovação em massa:** seleção na lista e ações em lote (aprovar as prontas, aprovar sem revisão individual, arquivar, voltar para rascunho). A migração 4 grava `review_waived_at`, exibido como "Aprovada em lote", e qualquer mudança posterior apaga essa marca.
- **Aprovação automática ao gerar** (opcional, desmarcada por padrão): cada pergunta salva passa pela mesma aprovação sem revisão individual, com o mesmo selo. A API só a aceita com `approve: true` explícito.
- **Modo de teste:** uma pergunta em todas as posições compatíveis, numa única troca e sem histórico. A montagem da troca passou a ler cada JSON uma vez, o que leva 915 posições a 1,8 s na cópia lida.
- **Seletores:** `select.js` substitui a aparência dos `<select>` e do balão do `datalist` por uma lista com o estilo do tema, com teclado, busca em listas longas e grupos. O `<select>` nativo continua guardando o valor. Os campos numéricos e as caixas de seleção ganharam o estilo do tema.

## v1.0: Distribuição (concluído, falta a prova no jogo)

- **Build:** `packaging/build.ps1` gera `dist\TMP2 BR Toolkit` com o PyInstaller (`onedir`, spec em `packaging/tmp2-br-toolkit.spec`), com o ffmpeg do `imageio-ffmpeg`, o onnxruntime e o Piper com os dados do eSpeak NG. O zip tem cerca de 110 MB. Os modelos continuam sendo baixados pelo app.
- **Verificações na abertura:** sem WebView2, o app explica o que falta e fecha. `--self-test [arquivo] [--voice modelo]` confere a interface, o catálogo, o ffmpeg, o onnxruntime, o Piper e o WebView2 no executável e, com uma voz, sintetiza um Ogg 44,1 kHz mono. O build para se o autoteste falhar.
- **Robustez:** log em `%LOCALAPPDATA%\TMP2 BR Toolkit\logs` com rotação; exceções do Python e da interface vão para o log. Um erro na interface mostra um aviso com "Copiar diagnóstico". O relatório troca caminhos, nome de usuário e e-mails por rótulos. Aparência ganhou "Sobre e diagnóstico".
- **Licenças:** `tools/third_party.py` coleta as licenças de todas as dependências de execução no pacote e falha se faltar alguma. O levantamento está em [licencas.md](licencas.md). A toolkit é GPL-3.0-or-later (`LICENSE`). A voz Faber vem de uma base treinada no Hi-Fi TTS (CC BY 4.0): o crédito aparece na tela Modelos.
- **Release:** `tools/audit_repo.py` confere o índice do Git e os arquivos novos não ignorados (mídia e contêineres do jogo, bancos, modelos, builds, pastas de dados, arquivos grandes, caminhos pessoais, nome de usuário e e-mail do Git). O guia de uso está no README e no `LEIA-ME.txt` do pacote, e o passo a passo em [release-checklist.md](release-checklist.md).

---

## Riscos a acompanhar

| Risco | Mitigação |
|---|---|
| O jogo lê o conteúdo de outro lugar ou cacheia | A v0.3 vem cedo justamente para descobrir isso |
| A reserialização do JSON altera o arquivo inteiro | Teste de ida e volta byte a byte e substituição pontual |
| Atualização da Steam sobrescreve o lote | Hash do estado esperado, bloqueio e nova linha de base |
| Posições com número de alternativas diferente | Filtrar a compatibilidade no sorteio |
| GPL do Piper na distribuição | Decidir o modelo de licença antes da v1.0 |
| Síntese lenta em lote | Voz carregada uma vez, cache por chave, job com progresso |

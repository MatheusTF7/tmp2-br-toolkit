# TMP2 BR Toolkit

![Emblema do TMP2 BR Toolkit](assets/brand/logo.svg)

Plano de retomada de 21/12/2026 · Nome do repositório `tmp2-br-toolkit`

Criar uma ferramenta local para revisar e renovar as perguntas de Trivia Murder Party 2 em português brasileiro. O jogador escolhe uma lista e o tamanho do lote. O programa sorteia perguntas aprovadas, mostra o que vai mudar e, mediante confirmação, substitui apenas posições compatíveis. O catálogo do programa pode crescer sem aumentar o número de posições do jogo.

**Estado atual** — Fase 1, prova controlada. A janela desktop lê e salva o inventário local e mostra as posições do TMP2 em PT-BR com vínculos reconhecidos entre catálogo, pergunta, gabarito e áudio. A prévia gera a narração e a introdução localmente e, com confirmação explícita, aplica a troca de uma pergunta e restaura os originais. O Fix Questions encontra problemas nas perguntas originais e aplica correções aprovadas em várias posições de uma vez. O Mix Shuffle sorteia lotes de perguntas aprovadas, gera os áudios em segundo plano e registra o histórico de cada lote aplicado. O Histórico reproduz lotes anteriores, e a Instalação oferece uma nova linha de base quando o jogo é atualizado. A Biblioteca pode pedir rascunhos a um modelo de linguagem local. O app tem logs locais, um aviso de erro com diagnóstico sem caminhos e um pacote Windows gerado por script. O plano até a v1 está em [docs/plano-v1.md](docs/plano-v1.md). Falta a prova no jogo de verdade antes do primeiro release.

## Usar a versão empacotada

Extraia o zip `TMP2-BR-Toolkit-<versão>-win64.zip` e abra `TMP2 BR Toolkit.exe`. Não é preciso instalar Python. O Windows 11 já traz o WebView2; se ele faltar, o app avisa e indica onde baixar. O `LEIA-ME.txt` da pasta resume o uso, e a pasta `licencas` traz a licença de cada componente incluído.

Os dados ficam em `%LOCALAPPDATA%\TMP2 BR Toolkit`: biblioteca, cópias dos originais, cache de áudio, vozes e logs (`logs\toolkit.log`, com rotação a cada 1 MB e três arquivos antigos). Em **Aparência > Sobre e diagnóstico**, **Copiar diagnóstico** gera um relatório sem caminhos, nomes de usuário nem e-mails. Um erro na interface aparece num aviso no topo da janela, com o mesmo botão.

## Executar no Windows a partir do código

Instale o Python 3 e o runtime Microsoft Edge WebView2. Abra o PowerShell na pasta que contém este README.

### Preparar o ambiente na primeira execução

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-desktop.txt
```

### Abrir o aplicativo

```powershell
.\.venv\Scripts\python.exe -m tmp2_br_toolkit
```

Use o mesmo comando nas próximas execuções. Ele abre a janela desktop **TMP2 BR Toolkit**.

### Baixar a voz de narração

Na barra lateral, abra **Modelos**, escolha **Faber** ou **Cadu** e clique em **Baixar modelo**. As duas vozes são em português do Brasil e ocupam cerca de 63 MB cada. O aplicativo verifica os arquivos e guarda cada voz em `%LOCALAPPDATA%\TMP2 BR Toolkit\models`.

Para comparar, selecione uma voz instalada e clique em **Ouvir prévia**. As amostras usam a mesma frase e são sintetizadas localmente sem efeitos. Clique em **Usar esta voz** para definir qual modelo gera a narração e a introdução. A escolha é recuperada ao reabrir o aplicativo. Use **Remover modelo** para liberar espaço.

O download inclui os pesos ONNX, a configuração e a ficha do modelo. [Ficha da voz Faber](https://huggingface.co/rhasspy/piper-voices/blob/0ca208afc2a2ee102b1e961e72e0a7e4907be3d0/pt/pt_BR/faber/medium/MODEL_CARD) · [Ficha da voz Cadu](https://huggingface.co/rhasspy/piper-voices/blob/main/pt/pt_BR/cadu/medium/MODEL_CARD) · [Documentação de vozes do Piper](https://github.com/OHF-Voice/piper1-gpl/blob/main/docs/VOICES.md)

### Gerar e ouvir a narração

Se você já usava o aplicativo, execute novamente o comando de instalação de `requirements-desktop.txt` para instalar o Piper e o codificador de áudio. Com a voz instalada, abra uma pergunta do catálogo ou monte a prévia e clique em **Gerar narração** ou **Gerar narração e introdução**, conforme a posição. A síntese roda localmente e aplica a mesma ambiência à pergunta e à introdução. Na comparação, cada áudio é codificado com o formato, a taxa de amostragem e a quantidade de canais do respectivo original.

Se a posição tiver introdução, a prévia gera e oferece os dois áudios separadamente. Use `introductionScript` no catálogo para escrever a introdução sob medida. Se o campo estiver ausente, a aplicação prepara uma frase usando o tema da pergunta ou uma abertura neutra. A geração é em modo de prévia. Uma troca futura precisa aplicar a nova introdução junto com o enunciado narrado quando a posição exigir os dois.

### Aplicar uma troca de teste e restaurar

1. Em **Mix Shuffle**, monte a prévia de uma posição e clique em **Gerar narração**. Ouça os áudios gerados.
2. Clique em **Aplicar troca de teste**, feche o jogo, marque **O jogo está fechado** e clique em **Confirmar e aplicar**. A troca usa exatamente os áudios ouvidos na prévia.
3. Antes de gravar, o aplicativo confere se o jogo está aberto e se os arquivos mudaram desde a leitura. Os originais ficam guardados em `%LOCALAPPDATA%\TMP2 BR Toolkit\backups`. Se a gravação falhar, os arquivos voltam ao estado anterior.
4. Em **Instalação**, o cartão **Trocas na instalação** lista as posições alteradas. **Restaurar originais** devolve os arquivos e confere cada um byte a byte. O menu lateral indica se o jogo está original ou com trocas aplicadas.

### Sortear e aplicar um lote (Mix Shuffle)

1. Em **Mix Shuffle**, escolha o tamanho do lote e, se quiser, tema, dificuldade, intervalo de repetição e semente. Deixe a semente vazia para um sorteio novo, ou repita uma semente para reproduzir o mesmo lote com as mesmas entradas.
2. Clique em **Sortear**. A prévia mostra, por posição, o que sai e o que entra, as posições do lote anterior que voltam à base (o original ou a correção aprovada) e quantas ficam preservadas. Nada é gravado nem entra no histórico nesta etapa.
3. Se faltarem perguntas, a prévia explica o motivo: filtros, perguntas já no jogo ou que saíram há pouco. O lote fica menor, ou você pode **flexibilizar o intervalo e sortear de novo**.
4. **Gerar áudios** sintetiza em segundo plano as narrações e introduções que ainda não estão no cache, com progresso e **Cancelar geração**. Os áudios prontos ficam no cache.
5. **Aplicar lote** grava tudo de uma vez, com a mesma confirmação e recuperação da troca de teste. O lote novo substitui o anterior. Só depois da gravação completa a toolkit registra o lote (data, semente, filtros, perguntas e revisões) e atualiza a quantidade de aplicações e a última saída de cada pergunta. **Restaurar originais** não apaga o histórico.

A prioridade do sorteio é: perguntas nunca aplicadas (as mais novas primeiro), depois as aplicadas menos vezes e, por fim, as que estão há mais tempo fora do jogo. Empates são decididos pela semente. A troca de teste de uma posição continua disponível no mesmo cartão de antes.

### Histórico e reprodução de lotes

Em **Histórico**, cada lote, troca de teste e reprodução aplicada aparece com a data, a semente, os filtros e, por posição, a pergunta e a revisão gravadas. O lote que está no jogo fica marcado. **Reproduzir este lote** abre no Mix Shuffle a prévia com as mesmas posições, perguntas e revisões, mesmo que a pergunta tenha sido editada depois. Gere os áudios e aplique como num lote novo.

### Atualização do jogo e nova linha de base

Se arquivos que a toolkit alterou mudarem por fora, por exemplo numa atualização da Steam ou em "verificar integridade", o menu lateral mostra **Jogo mudou: revisar**. Novas trocas ficam bloqueadas, e **Instalação** lista os arquivos. **Adotar a versão atual como nova linha de base** transforma os arquivos alterados nos novos originais. Os outros arquivos alterados pela toolkit voltam ao original, para nenhuma posição misturar versões, e as perguntas da toolkit saem do jogo. O histórico e a cópia anterior dos originais são mantidos. Depois, sorteie ou reproduza um lote de novo.

### Corrigir perguntas do jogo (Fix Questions)

1. Com a instalação lida, abra **Fix Questions**. A lista mostra as posições com alternativas repetidas ou vazias, gabarito ausente ou duplicado e áudio em formato diferente da maioria. **Só informação** mostra as posições cujo roteiro falado difere do enunciado, o que pode ser intencional.
2. Abra uma posição. O original fica ao lado da correção, com os campos problemáticos destacados. Corrija e clique em **Salvar correção**. A correção fica na biblioteca, com revisões, mas não entra no Mix Shuffle.
3. Marque a revisão factual e clique em **Aprovar correção**. Se o roteiro continuar igual ao original, a correção mantém a narração gravada do jogo e não precisa de escuta. Se o roteiro mudar, gere a narração e ouça até o fim antes de aprovar.
4. **Aplicar correções aprovadas** grava todas de uma vez, com a mesma confirmação e o mesmo registro de recuperação da troca de teste.
5. **Desfazer correção no jogo** devolve só aquela posição ao original e mantém as outras alterações. A correção continua salva e pode ser aplicada de novo. Se outra pergunta ocupar a posição, a correção continua disponível para quando a pergunta original voltar.

Se o aplicativo fechar no meio de uma troca, ele oferece **Recuperar** na próxima abertura. Se algum arquivo mudou fora do aplicativo, por exemplo numa atualização do jogo, a operação para e lista os arquivos para revisão. Para a prova, selecione a pasta usada pela Steam: numa cópia sem o executável, a troca não aparece no jogo, e o aplicativo avisa disso.

### Selecionar a instalação

- Se você já tem a pasta do TMP2, clique em **Selecionar pasta do jogo**, escolha a pasta e clique em **Ler instalação**. A pasta pode conter apenas os arquivos do jogo.
- Se você tem o executável do Jackbox Starter Pack, clique em **Selecionar executável**. Em seguida, use **Selecionar pasta do jogo** para abrir o seletor na raiz do pacote e escolher a subpasta do TMP2. Confira o caminho exibido antes de ler a instalação.

O aplicativo salva a última seleção assim que você escolhe a origem. Depois da primeira leitura, o inventário também fica salvo em `%LOCALAPPDATA%\TMP2 BR Toolkit\installation.json`. Ao reabrir a janela, o resultado é carregado do cache. Use **Atualizar inventário** quando a estrutura ou os arquivos da instalação tiverem mudado.

### Testar com um arquivo fictício

Com a janela aberta, use outro PowerShell para criar um `Exemplo.exe` fictício em uma pasta temporária exclusiva para o teste.

```powershell
$pastaTeste = Join-Path $env:TEMP "tmp2-br-teste-$([guid]::NewGuid())"
New-Item -ItemType Directory -Path $pastaTeste | Out-Null
$executavelTeste = Join-Path $pastaTeste 'Exemplo.exe'
Set-Content -LiteralPath $executavelTeste -Value 'Arquivo fictício'
$executavelTeste
```

1. Na janela do aplicativo, clique em **Selecionar executável** e escolha o `Exemplo.exe` do caminho exibido no PowerShell.
2. Confira a pasta exibida e clique em **Ler instalação**.
3. O inventário deve mostrar **1 arquivo**. Expanda **Pastas e arquivos** para conferir `Exemplo.exe`.

O aplicativo usa o caminho selecionado para localizar a pasta e ler o inventário. O arquivo fictício serve apenas como referência de localização.

### Revisar e aprovar perguntas na Biblioteca

A biblioteca fica salva em `%LOCALAPPDATA%\TMP2 BR Toolkit\library.sqlite` e funciona mesmo sem uma instalação selecionada.

1. Em **Biblioteca**, clique em **Nova pergunta** ou importe perguntas com **Importar catálogo inicial** ou **Importar catálogo JSON**. As perguntas novas entram como rascunho. Reimportar um arquivo transforma as perguntas alteradas em novas revisões.
2. Abra uma pergunta na tabela para editar. O editor valida o enunciado, as alternativas, o gabarito e o roteiro enquanto você digita, e avisa sobre enunciados parecidos na biblioteca e no jogo. Cada gravação cria uma revisão, que pode ser restaurada depois.
3. Em **Revisão e aprovação**, marque a revisão factual, clique em **Gerar narração para ouvir** e ouça até o fim. A escuta é registrada sozinha. Uma introdução própria também precisa ser ouvida.
4. Clique em **Aprovar**. Editar uma pergunta aprovada a devolve a rascunho e zera a revisão factual. A escuta continua valendo enquanto a fala não mudar.

Os áudios gerados ficam em cache por roteiro, voz e formato, e são reaproveitados na troca. **Exportar aprovadas** salva as perguntas aprovadas no mesmo formato JSON da importação.

### Gerar rascunhos com um modelo local

Opcional. Abra um servidor de modelo de linguagem nesta máquina com a API compatível com OpenAI:
- o `llama-server` do llama.cpp: `llama-server -m modelo.gguf --port 8080`;
- o Ollama, com um modelo baixado;
- ou o LM Studio.

Em **Modelos > Gerador de rascunhos**, o app procura os endereços usuais. Escolha o modelo e clique em **Salvar**. Endereços fora desta máquina não são aceitos.

Na **Biblioteca**, **Gerar rascunhos** pede de 1 a 500 perguntas. O tema pode ser:
- uma das coleções: **Conhecimentos gerais**, **Todos os temas**, **Cultura pop** ou **Cultura nerd/geek**;
- um tema que já existe na biblioteca;
- um tema escrito na hora.

Escolha também a dificuldade, o número de alternativas e quantos pedidos vão ao servidor ao mesmo tempo. Cada pedido traz até 5 perguntas.

Com **Gerar a narração e a introdução** marcado, cada pergunta que chega já vai para a síntese de voz, em paralelo com os próximos pedidos. Os áudios ficam no cache.

As perguntas válidas e sem parecidas na biblioteca ou na instalação entram como **rascunho**. As descartadas aparecem com o motivo. O roteiro da narração começa igual ao enunciado. Com **Aprovar automaticamente, sem revisão individual**, que vem desmarcada, cada pergunta já entra aprovada, com o selo **Aprovada em lote**, e vai direto para o Mix Shuffle.

### Aprovar várias perguntas de uma vez

Marque as perguntas na lista da Biblioteca, ou todas as listadas pela caixa do cabeçalho. A barra que aparece oferece:
- **Aprovar as prontas:** só as que já têm a revisão factual e a escuta;
- **Aprovar sem revisão individual…:** aprova todos os rascunhos selecionados, depois de uma confirmação. Elas ganham o selo **Aprovada em lote**, e qualquer edição posterior as devolve a rascunho;
- **Arquivar** e **Voltar para rascunho**.

A seleção vale só para as perguntas listadas com os filtros atuais.

### Modo de teste: uma pergunta em todas as posições

No **Mix Shuffle**, o modo de teste coloca uma única pergunta da biblioteca, mesmo um rascunho, em **todas** as posições compatíveis de uma vez, com a narração e a introdução geradas. Qualquer pergunta que o jogo sortear será ela, então a prova não depende de sorte. Não entra no histórico. A Instalação mostra **Modo de teste ativo** até você usar **Restaurar originais**. Na cópia lida, isso significa 915 posições e cerca de 1.950 arquivos alterados, montados em 2 segundos; os originais (83 MB) são guardados uma vez.

### Comparar com a instalação

Selecione a pasta do jogo e leia o inventário. Em **Mix Shuffle**, escolha uma posição em PT-BR e uma pergunta aprovada e clique em **Montar prévia**. A lista indica as posições com roteiro diferente do texto exibido e as que têm introdução. A prévia mostra os roteiros e reproduz os dois áudios quando disponíveis. Use **Atualizar inventário** após alterações na instalação para redescobrir os vínculos.

Na raiz do repositório, crie um exemplo com uma instalação fictícia e um catálogo próprio. A instalação tem quatro posições em PT-BR com nomes inventados. Duas delas têm roteiro diferente do texto exibido e duas têm introdução. Os áudios são tons de teste em Ogg Vorbis.

```powershell
$exemplo = Join-Path $env:TEMP "tmp2-br-previa-$([guid]::NewGuid())"
.\.venv\Scripts\python.exe -m tmp2_br_toolkit.preview_demo $exemplo
```

1. Na janela, selecione a subpasta `instalacao` do exemplo e clique em **Ler instalação**.
2. Em **Biblioteca**, clique em **Importar catálogo JSON** e escolha `catalogo.json` na raiz do exemplo, ou use **Importar catálogo inicial**. A opção **Ver exemplo de JSON** mostra a estrutura aceita. Revise e aprove ao menos uma pergunta.
3. Em **Mix Shuffle**, selecione a posição e a pergunta aprovada e clique em **Montar prévia**. Confira o enunciado, as alternativas e o gabarito lado a lado. A narração e a introdução da posição são tons de teste. A nova pergunta aparece com o roteiro que será enviado ao TTS.

Os testes automatizados usam a mesma árvore, gerada por [synthetic_installation.py](tmp2_br_toolkit/synthetic_installation.py). Eles também a recriam com outros nomes de arquivos e campos para confirmar que o leitor não depende de nomes.

## O que sabemos

A cópia analisada já tem localização brasileira, enunciados, alternativas, marcações de acerto e recursos de voz. Há casos em que a fala difere do texto exibido. Também encontramos alternativas idênticas com marcações de acerto diferentes. Isso justifica começar pela revisão do conteúdo em português e manter roteiros de voz independentes.

Ainda precisamos demonstrar que uma substituição local aparece corretamente no anfitrião e nos celulares, que o jogo pontua a resposta esperada e que a narração acompanha a questão. Não há necessidade de testar a criação de novos índices para cumprir o objetivo.

Os detalhes da análise anterior ficam nas notas privadas fora do Git. A ferramenta produzirá seu próprio mapeamento a partir da instalação escolhida pelo usuário. O repositório e a distribuição conterão apenas código, documentação genérica e exemplos inventados. Inventários, caminhos, chaves, estruturas de registros, arquivos do jogo e backups ficam no armazenamento privado local.

## Recorte inicial de implementação

O primeiro incremento começa com a seleção da pasta do jogo ou do `.exe` do pacote e termina com a prévia de uma pergunta pronta para ocupar uma posição compatível em PT-BR. A prévia é montada em área temporária. A escrita na instalação fica para a prova controlada, depois de verificar a descoberta e a conversão.

1. **Selecionar a instalação.** A interface deriva a raiz a partir do executável ou usa a pasta selecionada diretamente. A seleção de pasta pode restringir a leitura à subpasta do jogo dentro do pacote. A interface mostra o diretório que o usuário está autorizando a ler. O script de diagnóstico percorre os arquivos acessíveis dentro dele com as permissões da conta atual.
2. **Descobrir posições compatíveis.** O leitor usa a estrutura e as referências entre os arquivos locais para localizar o catálogo em PT-BR, reconhecer perguntas comuns de múltipla escolha e vincular cada posição ao registro e ao áudio correspondentes. Para cada posição reconhecida, identifica os campos e tipos relevantes, a quantidade e a ordem das alternativas, a representação do gabarito, os áudios vinculados e o formato observado nesses arquivos. O diagnóstico distingue posições reconhecidas de vínculos ambíguos ou incompatíveis. Só uma posição com todos os vínculos exigidos pode entrar na prévia.
3. **Importar uma pergunta de um JSON próprio.** O catálogo começa com perguntas autorais pré-geradas. A importação valida alternativas não vazias e distintas, gabarito único e roteiro de narração. A pergunta entra como rascunho e recebe aprovação depois da revisão factual e da escuta do áudio. O mesmo contrato receberá rascunhos de um modelo local, com conhecimentos gerais ou um tema selecionado.
4. **Adaptar a pergunta e a narração.** O conversor monta em área temporária o registro e o áudio para uma posição reconhecida. Preserva o identificador, os campos alheios à troca e o vínculo esperado pelo leitor do jogo. A síntese local narra o roteiro em português brasileiro com uma voz própria e um efeito de áudio ajustável, com ambiência adequada ao clima do jogo. O roteiro pode divergir do texto exibido. A prévia valida acentos, alternativas, gabarito e áudio no formato descoberto, incluindo uma introdução nova quando a posição a exigir.
5. **Provar uma troca real.** Com autorização explícita e o jogo fechado, guardar os originais dos arquivos afetados e aplicar uma única troca. Em sala privada, conferir o enunciado e as alternativas no anfitrião e nos celulares, confirmar a pontuação da resposta correta e ouvir a narração. Restaurar os originais e confirmar a igualdade byte a byte.

### Contrato do catálogo próprio

[Catálogo inicial com cinco perguntas](tmp2_br_toolkit/catalogo-inicial.json). A interface pode carregá-lo diretamente, e o arquivo também pode ser importado ou usado como modelo para um catálogo próprio.

Este exemplo é um formato inicial para a biblioteca. A ordem das alternativas segue o array e `correctOptionId` aponta para uma única alternativa. A versão descreve o formato do catálogo. Os vínculos com a instalação são resolvidos na prévia.

```json
{
  "schemaVersion": 1,
  "locale": "pt-BR",
  "questions": [
    {
      "id": "geografia-001",
      "topic": "Geografia",
      "prompt": "Qual é a capital do estado do Ceará?",
      "options": [
        { "id": "a", "text": "Sobral" },
        { "id": "b", "text": "Fortaleza" },
        { "id": "c", "text": "Juazeiro do Norte" },
        { "id": "d", "text": "Crato" }
      ],
      "correctOptionId": "b",
      "narrationScript": "Você sabe dizer qual é a capital do Ceará?",
      "introductionScript": "Vamos viajar pelo Nordeste brasileiro."
    }
  ]
}
```

O primeiro teste automatizado deve descobrir uma posição em uma árvore sintética, importar esse catálogo e validar a prévia com texto, gabarito e áudio sintético. A árvore sintética deve usar nomes e formatos inventados. Outros casos de teste devem rejeitar um vínculo ambíguo, um áudio obrigatório ausente e duas alternativas visualmente iguais, mesmo quando só uma estiver marcada como correta. O roteiro diferente do enunciado deve ser aceito. O teste também deve conferir que a prévia mantém a árvore de entrada intacta.

## Decisões de produto

### Substituição e restauração

- Cada pergunta da biblioteca recebe uma identidade interna estável, independente da posição usada no jogo. Uma revisão mantém essa identidade. Registrar a versão, a origem, o tema, a dificuldade, o texto, as alternativas, o gabarito, o roteiro e os áudios associados.
- Começar pelas perguntas comuns de múltipla escolha. Manter posições, identificadores e quantidade do catálogo externo. Preservar conteúdo especial e demais idiomas. Não assumir que identificadores sejam numéricos, sequenciais ou iguais entre idiomas.
- Antes da primeira escrita, guardar uma cópia imutável dos originais por versão do jogo, com inventário e hashes. Validar a cópia antes de aplicar. Nunca substituir o original por uma versão já modificada. Se a versão mudar ou algum arquivo divergir do estado esperado, interromper e pedir revisão.
- **Restaurar originais** recupera os arquivos da versão correspondente e confere os hashes. Preservar a biblioteca e o histórico. Limpar o cache jamais pode apagar originais, perguntas salvas ou histórico.

### Fix Questions

Detectar alternativas duplicadas após normalização, opções vazias, gabarito ausente ou múltiplo em questão comum e inconsistências de áudio. Mostrar o original e a sugestão lado a lado. Conferir fatos e exigir aprovação antes de aplicar. Diferença entre roteiro e enunciado pode ser intencional.

Guardar correções como revisões reversíveis. Permitir aplicar apenas correções ou combiná-las com um sorteio. Se uma pergunta corrigida ceder lugar a outra, a correção continua disponível para quando a pergunta voltar. Restaurar originais remove também as correções aplicadas ao jogo.

### Biblioteca e geração

Salvar perguntas criadas ou geradas localmente como rascunhos persistentes. Revisar clareza, fatos, gabarito, duplicatas e adequação cultural. Somente questões aprovadas e com recursos exigidos validados entram no sorteio. Reutilizar áudio em cache por roteiro, voz, parâmetros e formato. Invalidar o áudio se uma edição alterar a fala. Evitar associar introduções antigas a perguntas novas.

### Mix Shuffle

1. Escolher lista, tamanho do lote e filtros opcionais. Limitar o lote às posições compatíveis. Excluir duplicatas, itens incompletos e, por padrão, os já ativos.
2. Priorizar perguntas nunca aplicadas. Entre elas, favorecer as recém-adicionadas. Depois priorizar as menos aplicadas e, em empate, as que estão há mais tempo fora do jogo. Sortear empates com uma semente registrada. Evitar repetições recentes enquanto houver alternativas.
3. Sortear sem reposição. Se faltarem candidatas, mostrar o déficit e oferecer um lote menor ou flexibilização explícita do intervalo de repetição. Nunca duplicar uma questão no mesmo lote.
4. Montar uma prévia a partir da base original e das correções escolhidas. Mostrar entradas, saídas e posições preservadas. Por padrão, substituir o lote anterior e devolver as posições liberadas à base escolhida. Salvar a seleção exata e suas revisões para reproduzir o lote.
5. Com o jogo fechado, validar o conjunto em área temporária e aplicar com registro de recuperação. Em falha, voltar ao último estado íntegro. Só atualizar o histórico após confirmar a aplicação completa. Prévia, cancelamento e falha não consomem perguntas.

O histórico acompanha a pergunta interna mesmo se ela mudar de posição. Registrar por lote a data, a lista, os filtros, a semente, as revisões e o vínculo entre perguntas e posições. Guardar separadamente quantidade de aplicações e última aplicação. Uma pergunta instalada pode nunca ter sido exibida. Só registrar exibição com evidência confiável ou confirmação do jogador. Restaurar não zera o histórico.

## Ordem de execução

0. **Diagnóstico.** Entregar o seletor do executável, o inventário local, a importação e a prévia de uma pergunta. Validar os vínculos, o gabarito e o áudio com dados sintéticos. Confirmar que a prévia preserva os arquivos de entrada.
1. **Prova controlada.** Gerar a narração local, aplicar uma troca autorizada e restaurar. Validar acentos, alternativas, pontuação e voz em sala privada com celulares. Conferir a restauração byte a byte.
2. **Revisão.** Entregar a biblioteca, as versões e o Fix Questions. Aprovar e desfazer uma correção sem perder o original.
3. **Sorteio.** Entregar o Mix Shuffle, o histórico persistente e a recuperação. Confirmar que novas perguntas têm prioridade após reiniciar. Simular falta de candidatas, falha e restauração.
4. **Produção.** Entregar a geração de questões por tema, a configuração de voz local e a interface completa. Revisar, ouvir, aprovar e aplicar uma coleção sem retrabalho de áudio.

**Inventário local** — passe o caminho da pasta do jogo com `--folder` ou o caminho do executável como argumento posicional. O JSON sai no terminal e contém caminhos da instalação. Use a saída apenas localmente.

```powershell
python -m tmp2_br_toolkit.inventory --folder 'C:\instalacao-ficticia\Jogo-exemplo'
python -m tmp2_br_toolkit.inventory 'C:\instalacao-ficticia\Exemplo.exe'
```

**Próximo passo** — fazer a prova controlada na instalação usada pela Steam antes do primeiro release ([docs/release-checklist.md](docs/release-checklist.md)).

## Interface desktop no Windows

A janela usa pywebview com WebView2. HTML, CSS e JavaScript locais seguem a direção visual do mockup. A interface chama uma pequena API Python para abrir o seletor nativo e ler a instalação. Os serviços de catálogo, inferência e áudio ficam no Python e podem evoluir sem depender da janela.

### Gerar o pacote de distribuição

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-build.txt
powershell -ExecutionPolicy Bypass -File packaging\build.ps1 -Voice "<modelo .onnx baixado>"
```

O script roda a auditoria do repositório, o Ruff e o Pytest, gera a pasta `dist\TMP2 BR Toolkit` com o PyInstaller (`onedir`, com o Python, o onnxruntime, o Piper e o ffmpeg), coleta as licenças, executa o autoteste do executável e cria o zip. O autoteste também pode ser rodado à mão: `"TMP2 BR Toolkit.exe" --self-test resultado.json [--voice modelo.onnx]`. Com `--voice`, ele sintetiza uma frase curta e confere o formato do Ogg. As vozes não entram no pacote. O passo a passo do release está em [docs/release-checklist.md](docs/release-checklist.md), e as licenças em [docs/licencas.md](docs/licencas.md).

## Referência visual da interface · V4.1

Os arquivos vetoriais da identidade visual estão em [assets/brand](assets/brand/). Use o [emblema original](assets/brand/logo.svg) no menu lateral e a [mascote simplificada](assets/brand/favicon.svg) como favicon.

Usar o [mockup interativo V4.1](docs/mockups/tmp2-br-v4.1.html) desde a primeira janela como referência para o layout, a identidade visual e a navegação. Para explorá-lo, abra o arquivo HTML localmente no navegador. Ele funciona offline, sem servidor ou instalação.

- O menu lateral fica fixo durante a rolagem e se compacta em janelas estreitas. **Biblioteca** reúne a revisão e a aprovação das perguntas. **Mix Shuffle** disponibiliza a prévia e a troca de teste. **Fix Questions** corrige as perguntas originais. **Histórico** lista os lotes aplicados e os reproduz.
- A aparência inicial usa **Pergaminho clássico** e **Listras planas**. Em **Aparência**, combine os três temas dos cartões com os dois fundos. As escolhas são aplicadas na hora e recuperadas ao reabrir a janela.

O mockup é documentação de design. Os dados e modelos são fictícios, as ações são simuladas e recarregar a página reinicia a demonstração. As regras de validação, aplicação e restauração descritas neste README continuam valendo para a implementação.

## Licença

Copyright (C) 2026 colaboradores do TMP2 BR Toolkit.

Este programa é software livre: você pode redistribuí-lo e modificá-lo sob os termos da GNU General Public License publicada pela Free Software Foundation, versão 3 ou (a seu critério) qualquer versão posterior. Ele é distribuído na esperança de ser útil, mas SEM NENHUMA GARANTIA. Veja o texto completo em [LICENSE](LICENSE). O projeto não tem fins comerciais. A GPL permite que outros redistribuam e até vendam cópias, desde que mantenham os créditos e entreguem o código-fonte sob a mesma licença. As licenças dos componentes incluídos estão em [docs/licencas.md](docs/licencas.md).

O TMP2 BR Toolkit não é um produto oficial e não inclui nenhum conteúdo do jogo. Trivia Murder Party e Jackbox são marcas dos seus titulares.

## Regras de trabalho

Na Fase 0, a instalação escolhida pelo usuário é consultada em modo somente leitura. Usar o seletor como entrada da interface e dados sintéticos no desenvolvimento automatizado. Instalar ou selecionar um modelo de voz local para a prova controlada. A confirmação de aplicação autoriza a primeira escrita no jogo.

Manter código de leitura, serviços e interface separados. Usar testes sintéticos independentes de Steam, rede e arquivos reais. Ao haver código Python, executar Pytest e Ruff a cada incremento. Registrar decisões genéricas neste documento e detalhes reais apenas em notas privadas. Manter fora do Git referências, material proprietário, caminhos pessoais, mapeamentos, backups, bancos locais, caches e modelos. Auditar o índice antes de publicar com `python tools/audit_repo.py`.

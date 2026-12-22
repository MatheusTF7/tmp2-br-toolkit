const chooseFolder = document.querySelector('#choose-folder');
const chooseExecutable = document.querySelector('#choose-executable');
const scan = document.querySelector('#scan');
const root = document.querySelector('#root');
const selectionLabel = document.querySelector('#selection');
const status = document.querySelector('#status');
const results = document.querySelector('#results');
const counts = document.querySelector('#counts');
const entries = document.querySelector('#entries');
const chooseCatalog = document.querySelector('#choose-catalog');
const useBundled = document.querySelector('#use-bundled');
const catalogFormat = document.querySelector('#catalog-format');
const catalogExample = document.querySelector('#catalog-example');
const build = document.querySelector('#build-preview');
const compareQuestion = document.querySelector('#compare-question');
const previewStatus = document.querySelector('#preview-status');
const previewChoices = document.querySelector('#preview-choices');
const positionField = document.querySelector('#position-field');
const positions = document.querySelector('#preview-position');
const questions = document.querySelector('#preview-question');
const blockedPositions = document.querySelector('#blocked-positions');
const blockedList = document.querySelector('#blocked-list');
const comparison = document.querySelector('#comparison');
const currentQuestion = document.querySelector('#current-question');
const originalAudio = document.querySelector('#original-audio');
const currentScriptPanel = document.querySelector('#current-script-panel');
const currentScript = document.querySelector('#current-script');
const introduction = document.querySelector('#introduction');
const introductionScript = document.querySelector('#introduction-script');
const introductionAudio = document.querySelector('#introduction-audio');
const replacementAudio = document.querySelector('#replacement-audio');
const replacementIntro = document.querySelector('#replacement-introduction');
const replacementIntroScript = document.querySelector('#replacement-introduction-script');
const replacementIntroAudio = document.querySelector('#replacement-introduction-audio');
const generateNarration = document.querySelector('#generate-narration');
const narrationStatus = document.querySelector('#narration-status');

let hasSelection = false;
let exampleLoaded = false;
let comparisonMode = false;
let previewRevision = 0;
let installationBusy = true;

function setBusy(busy) {
  installationBusy = busy;
  chooseFolder.disabled = busy;
  chooseExecutable.disabled = busy;
  scan.disabled = busy || !hasSelection;
  chooseCatalog.disabled = busy;
  useBundled.disabled = busy;
  build.disabled = busy || previewChoices.hidden || (comparisonMode && !positions.options.length);
  generateNarration.disabled = busy || comparison.hidden;
  positions.disabled = busy;
  questions.disabled = busy;
}

function renderInventory(inventory) {
  const { directories, files, skipped } = inventory;
  const paths = directories.map(directory => `${directory}/`).concat(files);
  const limited = paths.length > 100 ? ' · Primeiros 100 caminhos exibidos' : '';
  counts.textContent = `${directories.length} pasta(s) · ${files.length} arquivo(s) · ${skipped.length} item(ns) ignorado(s)${limited}`;
  entries.replaceChildren(...paths.slice(0, 100).map(path => {
    const item = document.createElement('li');
    item.textContent = path;
    return item;
  }));
  results.hidden = false;
  scan.textContent = 'Atualizar inventário';
}

function showSelection(selection) {
  if (!selection.root) return;

  hasSelection = true;
  selectionLabel.textContent = selection.executable || 'Pasta do jogo selecionada';
  root.textContent = selection.root;
  root.hidden = false;
  results.hidden = true;
  scan.textContent = 'Ler instalação';

  if (selection.inventory) {
    renderInventory(selection.inventory);
    status.textContent = 'Inventário em cache. Atualize se os arquivos tiverem mudado.';
  } else if (selection.executable) {
    status.textContent = 'Para ler só o TMP2, abra Selecionar pasta do jogo e escolha a subpasta do jogo.';
  } else {
    status.textContent = 'Confira a pasta e selecione Ler instalação. A leitura é local.';
  }
  if (selection.warning) status.textContent = selection.warning;
}

window.addEventListener('pywebviewready', async () => {
  try {
    showSelection(await window.pywebview.api.load_installation());
    window.dispatchEvent(new CustomEvent('toolkit-source-changed'));
  } catch (error) {
    status.textContent = `Falha ao recuperar a instalação salva. ${error.message}`;
  } finally {
    setBusy(false);
  }
});

async function chooseSource(method) {
  setBusy(true);
  try {
    const selection = await window.pywebview.api[method]();
    if (selection.cancelled) return;
    if (selection.error) throw new Error(selection.error);

    showSelection(selection);
    window.dispatchEvent(new CustomEvent('toolkit-source-changed'));
    await refreshPositions();
  } catch (error) {
    status.textContent = `Falha ao selecionar a origem. ${error.message}`;
  } finally {
    setBusy(false);
  }
}

chooseFolder.addEventListener('click', () => chooseSource('choose_folder'));
chooseExecutable.addEventListener('click', () => chooseSource('choose_executable'));

scan.addEventListener('click', async () => {
  setBusy(true);
  status.textContent = 'Lendo a instalação…';
  try {
    const inventory = await window.pywebview.api.scan_installation();
    if (inventory.error) throw new Error(inventory.error);

    renderInventory(inventory);
    status.textContent = inventory.warning || 'Leitura concluída.';
    window.dispatchEvent(new CustomEvent('toolkit-source-changed'));
    await refreshPositions();
  } catch (error) {
    const cached = results.hidden ? '' : ' O inventário anterior continua exibido.';
    status.textContent = `Falha ao ler a instalação. ${error.message}${cached}`;
  } finally {
    setBusy(false);
  }
});

function clearComparison() {
  previewRevision += 1;
  comparison.hidden = true;
  generateNarration.disabled = true;
  narrationStatus.textContent = '';
  window.dispatchEvent(new CustomEvent('toolkit-preview-cleared'));
  for (const audio of [originalAudio, introductionAudio]) {
    audio.removeAttribute('src');
    audio.load();
  }
  for (const audio of [replacementAudio, replacementIntroAudio]) {
    audio.removeAttribute('src');
    audio.load();
    audio.hidden = true;
  }
}

function populate(select, items, label = item => item.prompt) {
  select.replaceChildren(...items.map(item => new Option(label(item), item.id)));
}

function showPositions(result) {
  clearComparison();
  const available = result.positions.length > 0;
  populate(positions, result.positions, item => {
    const labels = [item.prompt];
    if (item.narrationScript && item.narrationScript !== item.prompt) labels.push('Roteiro distinto');
    if (item.introduction) labels.push('Introdução');
    return labels.join(' · ');
  });
  blockedPositions.open = !available;
  blockedList.replaceChildren(...result.blocked.map(item => {
    const entry = document.createElement('li');
    entry.textContent = `${item.position}: ${item.reason}`;
    return entry;
  }));
  renderPreviewMode();
}

function renderPreviewMode() {
  const available = positions.options.length > 0;
  positionField.hidden = !comparisonMode || !available;
  compareQuestion.hidden = comparisonMode || !available;
  blockedPositions.hidden = !comparisonMode || blockedList.children.length === 0;
  build.textContent = comparisonMode ? 'Montar prévia' : 'Ver pergunta';
  if (!previewChoices.hidden) {
    previewStatus.textContent = comparisonMode && !available
      ? 'Leia uma instalação com posições compatíveis para comparar as perguntas.'
      : '';
  }
  setBusy(installationBusy);
}

window.addEventListener('toolkit-pagechange', event => {
  if (event.detail !== 'library' && event.detail !== 'shuffle') return;
  const nextMode = event.detail === 'shuffle';
  if (comparisonMode === nextMode) return;
  comparisonMode = nextMode;
  clearComparison();
  renderPreviewMode();
});

async function refreshPositions() {
  if (!previewChoices.hidden) {
    const selected = positions.value;
    showPositions(await window.pywebview.api.get_preview_positions());
    if ([...positions.options].some(option => option.value === selected)) positions.value = selected;
  }
}

window.addEventListener('toolkit-installation-changed', async () => {
  try {
    await refreshPositions();
  } catch (error) {
    previewStatus.textContent = `Falha ao reler as posições. ${error.message}`;
  }
});

catalogFormat.addEventListener('toggle', async () => {
  if (!catalogFormat.open || exampleLoaded) return;
  try {
    const result = await window.pywebview.api.get_catalog_example();
    if (result.error) throw new Error(result.error);
    catalogExample.textContent = JSON.stringify(result.example, null, 2);
    exampleLoaded = true;
  } catch (error) {
    catalogExample.textContent = `Falha ao carregar o exemplo. ${error.message}`;
  }
});

async function selectCatalog(method) {
  setBusy(true);
  const previousStatus = previewStatus.textContent;
  previewStatus.textContent = 'Carregando catálogo…';
  try {
    const result = await window.pywebview.api[method]();
    if (result.cancelled) {
      previewStatus.textContent = previousStatus;
      return;
    }
    if (result.error) throw new Error(result.error);

    populate(questions, result.questions);
    previewChoices.hidden = false;
    showPositions(result);
  } catch (error) {
    previewStatus.textContent = error.message;
  } finally {
    setBusy(false);
  }
}

chooseCatalog.addEventListener('click', () => selectCatalog('choose_preview_catalog'));
useBundled.addEventListener('click', () => selectCatalog('use_bundled_catalog'));

for (const select of [positions, questions]) {
  select.addEventListener('change', clearComparison);
}

function renderQuestion(prefix, question) {
  document.querySelector(`#${prefix}-prompt`).textContent = question.prompt;
  const options = document.querySelector(`#${prefix}-options`);
  options.replaceChildren(...question.options.map((option, index) => {
    const item = document.createElement('li');
    item.textContent = option;
    if (index === question.correctIndex) {
      const answer = document.createElement('strong');
      answer.textContent = ' · Correta';
      item.append(answer);
    }
    return item;
  }));
}

build.addEventListener('click', async () => {
  setBusy(true);
  clearComparison();
  const revision = previewRevision;
  try {
    const result = await window.pywebview.api.preview_question(comparisonMode ? positions.value : '', questions.value);
    if (revision !== previewRevision) return;
    if (result.error) throw new Error(result.error);

    currentQuestion.hidden = !result.current;
    comparison.classList.toggle('catalog-only', currentQuestion.hidden);
    if (result.current) {
      renderQuestion('current', result.current);
      const audioType = result.current.audioType || 'audio/wav';
      currentScriptPanel.hidden = !result.current.narrationScript;
      currentScript.textContent = result.current.narrationScript || '';
      originalAudio.src = `data:${audioType};base64,${result.originalAudio}`;
      introduction.hidden = !result.current.introduction;
      if (result.current.introduction) {
        introductionScript.textContent = result.current.introduction.script;
        introductionAudio.src = `data:${audioType};base64,${result.introductionAudio}`;
      }
    }
    renderQuestion('replacement', result.replacement);
    document.querySelector('#replacement-script').textContent = result.replacement.narrationScript;
    replacementIntro.hidden = !result.replacementIntroductionScript;
    replacementIntroScript.textContent = result.replacementIntroductionScript || '';
    generateNarration.textContent = replacementIntro.hidden ? 'Gerar narração' : 'Gerar narração e introdução';
    comparison.hidden = false;
    if (result.current) previewStatus.textContent = 'Prévia em modo somente leitura.';
  } catch (error) {
    if (revision === previewRevision) previewStatus.textContent = error.message;
  } finally {
    setBusy(false);
  }
});

function showGeneratedClip(player, clip) {
  player.src = `data:${clip.mediaType};base64,${clip.audio}`;
  player.hidden = false;
}

generateNarration.addEventListener('click', async () => {
  setBusy(true);
  const revision = previewRevision;
  const hasIntro = !replacementIntro.hidden;
  narrationStatus.textContent = hasIntro ? 'Gerando narração e introdução…' : 'Gerando narração…';
  try {
    const result = await window.pywebview.api.generate_preview_narration(comparisonMode ? positions.value : '', questions.value);
    if (revision !== previewRevision) return;
    if (result.error) throw new Error(result.error);

    showGeneratedClip(replacementAudio, result.narration);
    if (result.introduction) showGeneratedClip(replacementIntroAudio, result.introduction);
    const clips = hasIntro ? 'Narração e introdução' : 'Narração';
    narrationStatus.textContent = `${clips} · ${result.voice}`;
    if (comparisonMode && positions.value) {
      window.dispatchEvent(new CustomEvent('toolkit-narration-ready', {
        detail: { position: positions.value, question: questions.value },
      }));
    }
  } catch (error) {
    if (revision === previewRevision) narrationStatus.textContent = error.message;
  } finally {
    setBusy(false);
  }
});

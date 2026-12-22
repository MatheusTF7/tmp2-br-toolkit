const installChip = document.querySelector('#install-chip');
const changesCard = document.querySelector('#changes-card');
const changesSummary = document.querySelector('#changes-summary');
const copyWarning = document.querySelector('#copy-warning');
const recovery = document.querySelector('#recovery');
const recoveryText = document.querySelector('#recovery-text');
const recoverButton = document.querySelector('#recover');
const appliedList = document.querySelector('#applied-list');
const restoreStart = document.querySelector('#restore-start');
const restoreConfirm = document.querySelector('#restore-confirm');
const restoreClosed = document.querySelector('#restore-closed');
const restoreConfirmButton = document.querySelector('#restore-confirm-button');
const restoreCancel = document.querySelector('#restore-cancel');
const diverged = document.querySelector('#diverged');
const divergedText = document.querySelector('#diverged-text');
const divergedList = document.querySelector('#diverged-list');
const forceAction = document.querySelector('#force-action');
const changesStatus = document.querySelector('#changes-status');
const baseline = document.querySelector('#baseline');
const baselineText = document.querySelector('#baseline-text');
const baselineList = document.querySelector('#baseline-list');
const baselineStart = document.querySelector('#baseline-start');
const baselineConfirm = document.querySelector('#baseline-confirm');
const baselineClosed = document.querySelector('#baseline-closed');
const baselineConfirmButton = document.querySelector('#baseline-confirm-button');
const baselineCancel = document.querySelector('#baseline-cancel');

const applyPanel = document.querySelector('#apply-panel');
const applyStart = document.querySelector('#apply-start');
const applyConfirm = document.querySelector('#apply-confirm');
const applyCopyWarning = document.querySelector('#apply-copy-warning');
const applyClosed = document.querySelector('#apply-closed');
const applyConfirmButton = document.querySelector('#apply-confirm-button');
const applyCancel = document.querySelector('#apply-cancel');
const applyStatus = document.querySelector('#apply-status');

let applyState = { available: false };
let ready = null;
let writing = false;
let pendingForce = null;

function formatDate(value) {
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString('pt-BR');
}

function closeConfirmation(panel, checkbox) {
  panel.hidden = true;
  checkbox.checked = false;
}

function renderButtons() {
  const blocked = writing || Boolean(applyState.pending);
  applyStart.disabled = blocked || !ready;
  applyConfirmButton.disabled = blocked || !applyClosed.checked;
  applyCancel.disabled = writing;
  restoreStart.disabled = blocked || !applyState.changedFiles;
  restoreConfirmButton.disabled = blocked || !restoreClosed.checked;
  restoreCancel.disabled = writing;
  recoverButton.disabled = writing;
  forceAction.disabled = writing;
  baselineStart.disabled = writing;
  baselineConfirmButton.disabled = writing || !baselineClosed.checked;
  baselineCancel.disabled = writing;
}

function renderStatus(next) {
  applyState = next || { available: false };
  changesCard.hidden = !applyState.available;
  installChip.hidden = !applyState.available;
  if (!applyState.available) {
    renderButtons();
    return;
  }

  const count = applyState.slots.length;
  const changedOutside = applyState.diverged || [];
  if (applyState.pending) {
    installChip.dataset.state = 'pending';
    installChip.textContent = 'Recuperação pendente';
  } else if (changedOutside.length) {
    installChip.dataset.state = 'pending';
    installChip.textContent = 'Jogo mudou: revisar';
  } else if (applyState.testMode) {
    installChip.dataset.state = 'pending';
    installChip.textContent = 'Modo de teste ativo';
  } else if (count) {
    installChip.dataset.state = 'applied';
    installChip.textContent = `${count} troca(s) aplicada(s)`;
  } else {
    installChip.dataset.state = 'original';
    installChip.textContent = 'Jogo original';
  }

  const test = applyState.testMode;
  changesSummary.textContent = test
    ? `Modo de teste: a pergunta "${test.prompt || test.question}" está em ${test.positions} posições. Restaure os originais quando terminar o teste.`
    : count
      ? `${count} posição(ões) com perguntas da toolkit. Os originais guardados podem ser restaurados a qualquer momento.`
      : 'Nenhuma troca aplicada. A instalação está com os arquivos originais.';
  const shown = test ? [] : applyState.slots.slice(0, 20);
  appliedList.replaceChildren(...shown.map(slot => {
    const item = document.createElement('li');
    item.textContent = `Posição ${slot.position} · pergunta ${slot.question} · ${formatDate(slot.appliedAt)}`;
    return item;
  }));
  if (!test && count > shown.length) {
    const more = document.createElement('li');
    more.textContent = `… e mais ${count - shown.length} posição(ões).`;
    appliedList.append(more);
  }
  copyWarning.hidden = !applyState.copyWarning;
  applyCopyWarning.hidden = !applyState.copyWarning;
  baseline.hidden = changedOutside.length === 0;
  if (baseline.hidden) closeConfirmation(baselineConfirm, baselineClosed);
  baselineText.textContent = `${changedOutside.length} arquivo(s) mudaram fora da toolkit, provavelmente numa atualização do jogo `
    + 'ou em "verificar integridade". Novas trocas ficam bloqueadas até você adotar a versão atual como nova linha de base:';
  baselineList.replaceChildren(...changedOutside.map(path => {
    const item = document.createElement('li');
    item.textContent = path;
    return item;
  }));
  recovery.hidden = !applyState.pending;
  if (applyState.pending) {
    recoveryText.textContent = `Uma troca (${applyState.pending.positions.join(", ")}) foi interrompida antes de terminar. `
      + 'Recupere para completar ou desfazer a gravação antes de qualquer outra troca.';
  }
  renderButtons();
}

async function loadStatus() {
  try {
    const result = await window.pywebview.api.get_apply_status();
    renderStatus(result);
    if (result.error) changesStatus.textContent = result.error;
  } catch (error) {
    changesStatus.textContent = `Falha ao consultar as trocas. ${error.message}`;
  }
}

function showDiverged(result, action) {
  pendingForce = action;
  divergedText.textContent = action === 'restore'
    ? 'Estes arquivos não estão como a toolkit os deixou, talvez por uma atualização do jogo. Confira antes de restaurar: a restauração devolve a versão guardada antes da primeira troca.'
    : 'Estes arquivos não estão no estado esperado pela recuperação. Confira antes de continuar.';
  forceAction.textContent = action === 'restore' ? 'Restaurar mesmo assim' : 'Recuperar mesmo assim';
  divergedList.replaceChildren(...result.paths.map(path => {
    const item = document.createElement('li');
    item.textContent = path;
    return item;
  }));
  diverged.hidden = false;
}

async function write(method, args, statusLine, describe) {
  writing = true;
  renderButtons();
  statusLine.textContent = 'Gravando na pasta do jogo…';
  diverged.hidden = true;
  try {
    const result = await window.pywebview.api[method](...args);
    if (result.error) {
      statusLine.textContent = result.kind === 'stale'
        ? `${result.error} As posições foram relidas: monte a prévia e gere a narração de novo.`
        : result.error;
      if (result.kind === 'diverged' && method !== 'apply_preview') {
        showDiverged(result, method === 'restore_originals' ? 'restore' : 'recover');
      }
      if (result.kind === 'stale') window.dispatchEvent(new CustomEvent('toolkit-installation-changed'));
      return null;
    }
    statusLine.textContent = describe(result.result);
    renderStatus(result.status);
    window.dispatchEvent(new CustomEvent('toolkit-installation-changed'));
    return result;
  } catch (error) {
    statusLine.textContent = `Falha inesperada. ${error.message}`;
    return null;
  } finally {
    writing = false;
    renderButtons();
  }
}

window.addEventListener('pywebviewready', loadStatus);
window.addEventListener('toolkit-source-changed', loadStatus);
window.addEventListener('toolkit-installation-changed', loadStatus);

window.addEventListener('toolkit-narration-ready', event => {
  ready = event.detail;
  applyStatus.textContent = '';
  applyPanel.hidden = false;
  closeConfirmation(applyConfirm, applyClosed);
  renderButtons();
});

window.addEventListener('toolkit-preview-cleared', () => {
  if (writing) return;
  ready = null;
  applyPanel.hidden = true;
  closeConfirmation(applyConfirm, applyClosed);
  renderButtons();
});

applyStart.addEventListener('click', () => {
  applyConfirm.hidden = false;
  applyStatus.textContent = '';
  applyClosed.focus();
  renderButtons();
});

applyCancel.addEventListener('click', () => {
  closeConfirmation(applyConfirm, applyClosed);
  renderButtons();
  applyStart.focus();
});

applyClosed.addEventListener('change', renderButtons);

applyConfirmButton.addEventListener('click', async () => {
  const target = ready;
  if (!target) return;
  closeConfirmation(applyConfirm, applyClosed);
  // The outcome stays outside the comparison, which is cleared when the positions are reread.
  await write('apply_preview', [target.position, target.question], applyStatus, applied =>
    `Troca aplicada na posição ${Object.keys(applied.slots).join(", ")} (${applied.files.length} arquivo(s)). `
    + 'Abra o jogo para conferir e restaure os originais em Instalação quando terminar.');
});

restoreStart.addEventListener('click', () => {
  restoreConfirm.hidden = false;
  changesStatus.textContent = '';
  restoreClosed.focus();
  renderButtons();
});

restoreCancel.addEventListener('click', () => {
  closeConfirmation(restoreConfirm, restoreClosed);
  renderButtons();
  restoreStart.focus();
});

restoreClosed.addEventListener('change', renderButtons);

restoreConfirmButton.addEventListener('click', async () => {
  closeConfirmation(restoreConfirm, restoreClosed);
  await write('restore_originals', [false], changesStatus, restored =>
    `Originais restaurados e conferidos byte a byte (${restored.files.length} arquivo(s)).`);
});

recoverButton.addEventListener('click', async () => {
  await write('recover_installation', [false], changesStatus, recovered => recovered.result === 'completed'
    ? 'A troca interrompida foi concluída.'
    : 'A troca interrompida foi desfeita. Os arquivos voltaram ao estado anterior.');
});

forceAction.addEventListener('click', async () => {
  const method = pendingForce === 'restore' ? 'restore_originals' : 'recover_installation';
  await write(method, [true], changesStatus, () => 'Operação concluída após revisão.');
});

baselineStart.addEventListener('click', () => {
  baselineConfirm.hidden = false;
  changesStatus.textContent = '';
  baselineClosed.focus();
  renderButtons();
});

baselineCancel.addEventListener('click', () => {
  closeConfirmation(baselineConfirm, baselineClosed);
  renderButtons();
});

baselineClosed.addEventListener('change', renderButtons);

baselineConfirmButton.addEventListener('click', async () => {
  closeConfirmation(baselineConfirm, baselineClosed);
  await write('new_baseline', [], changesStatus, result =>
    `Nova linha de base criada: ${result.rebased.length} arquivo(s) adotado(s) como originais, `
    + `${result.restored.length} devolvido(s) ao original.`);
});

window.addEventListener('toolkit-pagechange', () => {
  if (!writing) applyStatus.textContent = '';
});

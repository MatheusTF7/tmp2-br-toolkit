const chooseFolder = document.querySelector('#choose-folder');
const chooseExecutable = document.querySelector('#choose-executable');
const scan = document.querySelector('#scan');
const root = document.querySelector('#root');
const selectionLabel = document.querySelector('#selection');
const status = document.querySelector('#status');
const results = document.querySelector('#results');
const counts = document.querySelector('#counts');
const entries = document.querySelector('#entries');

let hasSelection = false;

function setBusy(busy) {
  chooseFolder.disabled = busy;
  chooseExecutable.disabled = busy;
  scan.disabled = busy || !hasSelection;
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

function sourceChanged() {
  window.dispatchEvent(new CustomEvent('toolkit-source-changed'));
}

window.addEventListener('pywebviewready', async () => {
  try {
    showSelection(await window.pywebview.api.load_installation());
    sourceChanged();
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
    sourceChanged();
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
    sourceChanged();
  } catch (error) {
    const cached = results.hidden ? '' : ' O inventário anterior continua exibido.';
    status.textContent = `Falha ao ler a instalação. ${error.message}${cached}`;
  } finally {
    setBusy(false);
  }
});

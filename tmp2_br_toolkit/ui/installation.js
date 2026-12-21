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

window.addEventListener('pywebviewready', () => setBusy(false));

async function chooseSource(method) {
  setBusy(true);
  try {
    const selection = await window.pywebview.api[method]();
    if (selection.cancelled) return;
    if (selection.error) throw new Error(selection.error);

    hasSelection = true;
    selectionLabel.textContent = selection.executable || 'Pasta do jogo selecionada';
    root.textContent = selection.root;
    root.hidden = false;
    results.hidden = true;
    status.textContent = selection.executable
      ? 'Para ler só o TMP2, abra Selecionar pasta do jogo e escolha a subpasta do jogo.'
      : 'Confira a pasta e selecione Ler instalação. A leitura é local.';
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
  results.hidden = true;
  status.textContent = 'Lendo a instalação…';
  try {
    const inventory = await window.pywebview.api.scan_installation();
    if (inventory.error) throw new Error(inventory.error);

    const { directories, files, skipped } = inventory;
    const paths = directories.map(directory => `${directory}/`).concat(files);
    const limited = paths.length > 100 ? ' · Primeiros 100 caminhos exibidos' : '';
    counts.textContent = `${directories.length} pasta(s) · ${files.length} arquivo(s) · ${skipped.length} item(ns) ignorado(s)${limited}`;
    entries.replaceChildren(...paths.slice(0, 100).map(path => {
      const item = document.createElement('li');
      item.textContent = path;
      return item;
    }));
    status.textContent = 'Leitura concluída.';
    results.hidden = false;
  } catch (error) {
    status.textContent = `Falha ao ler a instalação. ${error.message}`;
  } finally {
    setBusy(false);
  }
});

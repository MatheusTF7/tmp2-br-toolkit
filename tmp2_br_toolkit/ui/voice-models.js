const installationTab = document.querySelector('#installation-tab');
const modelsTab = document.querySelector('#models-tab');
const installationPage = document.querySelector('#installation-page');
const modelsPage = document.querySelector('#models-page');
const voiceName = document.querySelector('#voice-name');
const voiceSize = document.querySelector('#voice-size');
const voiceDescription = document.querySelector('#voice-description');
const voiceStatus = document.querySelector('#voice-status');
const voiceError = document.querySelector('#voice-error');
const voiceProgress = document.querySelector('#voice-progress');
const voiceAction = document.querySelector('#voice-action');

let modelState = 'available';
let nextPoll;

function showPage(showModels) {
  installationPage.hidden = showModels;
  modelsPage.hidden = !showModels;
  (showModels ? installationTab : modelsTab).removeAttribute('aria-current');
  (showModels ? modelsTab : installationTab).setAttribute('aria-current', 'page');
}

function showError(message) {
  voiceError.textContent = message;
  voiceError.hidden = !message;
}

function renderModel(model) {
  modelState = model.state;
  const downloading = modelState === 'downloading';
  const installed = modelState === 'installed';
  voiceName.textContent = model.label;
  voiceSize.textContent = `${(model.total / 1e6).toLocaleString('pt-BR', { maximumFractionDigits: 1 })} MB`;
  voiceDescription.hidden = false;
  voiceStatus.textContent = downloading ? 'Baixando e verificando os arquivos…' : installed ? 'Instalado' : 'Disponível para download';
  voiceProgress.hidden = !downloading;
  voiceProgress.max = model.total;
  voiceProgress.value = model.received;
  voiceAction.hidden = downloading;
  voiceAction.disabled = false;
  voiceAction.textContent = installed ? 'Remover modelo' : 'Baixar modelo';
  showError(model.error);
  if (downloading) nextPoll = window.setTimeout(refreshModel, 500);
}

async function refreshModel(method = 'get_voice_model') {
  window.clearTimeout(nextPoll);
  voiceAction.disabled = true;
  try {
    renderModel(await window.pywebview.api[method]());
  } catch (error) {
    voiceAction.disabled = false;
    showError(error.message);
  }
}

window.addEventListener('pywebviewready', () => { modelsTab.disabled = false; });
installationTab.addEventListener('click', () => showPage(false));
modelsTab.addEventListener('click', () => {
  showPage(true);
  refreshModel();
});

voiceAction.addEventListener('click', () => {
  if (modelState === 'installed') {
    if (window.confirm('Remover a voz instalada deste computador?')) refreshModel('remove_voice_model');
  } else {
    refreshModel('download_voice_model');
  }
});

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
const voicePicker = document.querySelector('#voice-picker');
const voiceSelect = document.querySelector('#voice-select');
const activeVoice = document.querySelector('#active-voice');
const voiceActivate = document.querySelector('#voice-activate');
const voicePreview = document.querySelector('#voice-preview');
const voicePreviewAudio = document.querySelector('#voice-preview-audio');
const voicePreviewStatus = document.querySelector('#voice-preview-status');

let catalogue = {models: [], active: null};
let nextPoll;

function showPage(showModels) {
  installationPage.hidden = showModels;
  modelsPage.hidden = !showModels;
  (showModels ? installationTab : modelsTab).removeAttribute('aria-current');
  (showModels ? modelsTab : installationTab).setAttribute('aria-current', 'page');
  if (!showModels) voicePreviewAudio.pause();
}

function showError(message) {
  voiceError.textContent = message;
  voiceError.hidden = !message;
}

function currentModel() {
  return catalogue.models.find(model => model.key === voiceSelect.value);
}

function schedulePoll() {
  window.clearTimeout(nextPoll);
  if (catalogue.models.some(model => model.state === 'downloading')) {
    nextPoll = window.setTimeout(refreshModels, 500);
  }
}

function clearSample() {
  voicePreviewAudio.removeAttribute('src');
  voicePreviewAudio.load();
  voicePreviewAudio.hidden = true;
  voicePreviewStatus.hidden = true;
}

function setModelBusy(busy) {
  for (const control of [voiceSelect, voiceAction, voiceActivate, voicePreview]) control.disabled = busy;
}

function renderModel() {
  const model = currentModel();
  if (!model) return;
  const active = catalogue.models.find(item => item.key === catalogue.active);
  activeVoice.hidden = !active;
  activeVoice.textContent = active ? `Voz em uso: ${active.label}` : '';
  const downloading = model.state === 'downloading';
  const installed = model.state === 'installed';
  const inUse = model.key === catalogue.active;
  voiceName.textContent = model.label;
  voiceSize.textContent = `${(model.total / 1e6).toLocaleString('pt-BR', { maximumFractionDigits: 1 })} MB`;
  voiceDescription.hidden = false;
  voiceStatus.textContent = downloading ? 'Baixando e verificando os arquivos…' : installed ? 'Instalado' : 'Disponível para download';
  voiceProgress.hidden = !downloading;
  voiceProgress.max = model.total;
  voiceProgress.value = model.received;
  voiceAction.hidden = downloading;
  voiceAction.textContent = installed ? 'Remover modelo' : 'Baixar modelo';
  voiceAction.classList.toggle('primary', !installed);
  voiceActivate.hidden = !installed || inUse;
  voicePreview.hidden = !installed;
  showError(model.error);
}

async function refreshModels(method = 'get_voice_models', key) {
  window.clearTimeout(nextPoll);
  setModelBusy(true);
  try {
    const result = await window.pywebview.api[method](...(key ? [key] : []));
    if (result.error) throw new Error(result.error);
    const selected = voiceSelect.value;
    catalogue = result;
    if (!voiceSelect.options.length) {
      voiceSelect.replaceChildren(...catalogue.models.map(model => new Option(model.label, model.key)));
      voicePicker.hidden = false;
    }
    voiceSelect.value = selected || catalogue.active || catalogue.models[0].key;
    renderModel();
  } catch (error) {
    showError(error.message);
  } finally {
    setModelBusy(false);
    schedulePoll();
  }
}

window.addEventListener('pywebviewready', () => { modelsTab.disabled = false; });
installationTab.addEventListener('click', () => showPage(false));
modelsTab.addEventListener('click', () => {
  showPage(true);
  if (!voiceSelect.disabled) refreshModels();
});

voiceSelect.addEventListener('change', () => {
  clearSample();
  renderModel();
});

voiceAction.addEventListener('click', () => {
  const model = currentModel();
  if (model.state === 'installed') {
    if (window.confirm('Remover a voz instalada deste computador?')) {
      clearSample();
      refreshModels('remove_voice_model', model.key);
    }
  } else {
    refreshModels('download_voice_model', model.key);
  }
});

voiceActivate.addEventListener('click', () => refreshModels('select_voice_model', voiceSelect.value));

voicePreview.addEventListener('click', async () => {
  window.clearTimeout(nextPoll);
  clearSample();
  setModelBusy(true);
  showError('');
  voicePreviewStatus.hidden = false;
  voicePreviewStatus.textContent = 'Gerando a amostra da voz…';
  try {
    const result = await window.pywebview.api.preview_voice_model(voiceSelect.value);
    if (result.error) throw new Error(result.error);
    voicePreviewAudio.src = `data:${result.mediaType};base64,${result.audio}`;
    voicePreviewAudio.hidden = false;
    voicePreviewStatus.textContent = 'Amostra da voz sem efeitos.';
    if (!modelsPage.hidden) await voicePreviewAudio.play().catch(() => {});
  } catch (error) {
    voicePreviewStatus.hidden = true;
    showError(error.message);
  } finally {
    setModelBusy(false);
    schedulePoll();
  }
});

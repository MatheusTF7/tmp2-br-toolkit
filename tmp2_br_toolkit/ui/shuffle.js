(() => {
  const previewStatus = document.querySelector('#preview-status');
  const previewChoices = document.querySelector('#preview-choices');
  const positions = document.querySelector('#preview-position');
  const questions = document.querySelector('#preview-question');
  const build = document.querySelector('#build-preview');
  const blockedPositions = document.querySelector('#blocked-positions');
  const blockedList = document.querySelector('#blocked-list');
  const comparison = document.querySelector('#comparison');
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

  let busy = false;
  let previewRevision = 0;
  let onPage = false;
  let stale = true;

  function render() {
    build.disabled = busy || previewChoices.hidden;
    generateNarration.disabled = busy || comparison.hidden;
    positions.disabled = busy;
    questions.disabled = busy;
  }

  function clearComparison() {
    previewRevision += 1;
    comparison.hidden = true;
    narrationStatus.textContent = '';
    for (const audio of [originalAudio, introductionAudio]) {
      audio.removeAttribute('src');
      audio.load();
    }
    for (const audio of [replacementAudio, replacementIntroAudio]) {
      audio.removeAttribute('src');
      audio.load();
      audio.hidden = true;
    }
    render();
    window.dispatchEvent(new CustomEvent('toolkit-preview-cleared'));
  }

  function fill(select, items, label) {
    const selected = select.value;
    select.replaceChildren(...items.map(item => new Option(label(item), item.id)));
    if (items.some(item => item.id === selected)) select.value = selected;
  }

  function positionLabel(item) {
    const labels = [item.prompt];
    if (item.narrationScript && item.narrationScript !== item.prompt) labels.push('Roteiro distinto');
    if (item.introduction) labels.push('Introdução');
    return labels.join(' · ');
  }

  async function loadChoices() {
    stale = false;
    try {
      const result = await window.pywebview.api.get_shuffle_choices();
      if (result.error) throw new Error(result.error);
      clearComparison();
      fill(positions, result.positions, positionLabel);
      fill(questions, result.questions, item => item.topic ? `${item.prompt} · ${item.topic}` : item.prompt);
      blockedList.replaceChildren(...result.blocked.map(item => {
        const entry = document.createElement('li');
        entry.textContent = `${item.position}: ${item.reason}`;
        return entry;
      }));
      blockedPositions.hidden = result.blocked.length === 0;
      blockedPositions.open = result.positions.length === 0;
      const ready = result.positions.length > 0 && result.questions.length > 0;
      previewChoices.hidden = !ready;
      if (!result.positions.length) {
        previewStatus.textContent = 'Leia uma instalação com posições compatíveis em Instalação.';
      } else if (!result.questions.length) {
        previewStatus.textContent = 'Nenhuma pergunta aprovada. Revise e aprove perguntas na Biblioteca para usá-las aqui.';
      } else {
        previewStatus.textContent = `${result.positions.length} posição(ões) compatível(is) · ${result.questions.length} pergunta(s) aprovada(s).`;
      }
    } catch (error) {
      previewStatus.textContent = `Falha ao carregar a prévia. ${error.message}`;
    } finally {
      render();
    }
  }

  function refresh() {
    if (onPage) loadChoices();
    else stale = true;
  }

  window.addEventListener('toolkit-pagechange', event => {
    onPage = event.detail === 'shuffle';
    if (onPage && stale) loadChoices();
  });
  for (const name of ['toolkit-source-changed', 'toolkit-library-changed', 'toolkit-installation-changed']) {
    window.addEventListener(name, refresh);
  }

  for (const select of [positions, questions]) select.addEventListener('change', clearComparison);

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
    busy = true;
    clearComparison();
    const revision = previewRevision;
    try {
      const result = await window.pywebview.api.preview_question(positions.value, questions.value);
      if (revision !== previewRevision) return;
      if (result.error) throw new Error(result.error);

      const current = result.current;
      renderQuestion('current', current);
      const audioType = current.audioType || 'audio/wav';
      currentScriptPanel.hidden = !current.narrationScript;
      currentScript.textContent = current.narrationScript || '';
      originalAudio.src = `data:${audioType};base64,${result.originalAudio}`;
      introduction.hidden = !current.introduction;
      if (current.introduction) {
        introductionScript.textContent = current.introduction.script;
        introductionAudio.src = `data:${audioType};base64,${result.introductionAudio}`;
      }
      renderQuestion('replacement', result.replacement);
      document.querySelector('#replacement-script').textContent = result.replacement.narrationScript;
      replacementIntro.hidden = !result.replacementIntroductionScript;
      replacementIntroScript.textContent = result.replacementIntroductionScript || '';
      generateNarration.textContent = replacementIntro.hidden ? 'Gerar narração' : 'Gerar narração e introdução';
      comparison.hidden = false;
      previewStatus.textContent = 'Prévia em modo somente leitura.';
    } catch (error) {
      if (revision === previewRevision) previewStatus.textContent = error.message;
    } finally {
      busy = false;
      render();
    }
  });

  function showGeneratedClip(player, clip) {
    player.src = `data:${clip.mediaType};base64,${clip.audio}`;
    player.hidden = false;
  }

  generateNarration.addEventListener('click', async () => {
    busy = true;
    render();
    const revision = previewRevision;
    const hasIntro = !replacementIntro.hidden;
    narrationStatus.textContent = hasIntro ? 'Gerando narração e introdução…' : 'Gerando narração…';
    try {
      const result = await window.pywebview.api.generate_preview_narration(positions.value, questions.value);
      if (revision !== previewRevision) return;
      if (result.error) throw new Error(result.error);

      showGeneratedClip(replacementAudio, result.narration);
      if (result.introduction) showGeneratedClip(replacementIntroAudio, result.introduction);
      narrationStatus.textContent = `${hasIntro ? 'Narração e introdução' : 'Narração'} · ${result.voice}`;
      window.dispatchEvent(new CustomEvent('toolkit-narration-ready', {
        detail: { position: positions.value, question: questions.value },
      }));
    } catch (error) {
      if (revision === previewRevision) narrationStatus.textContent = error.message;
    } finally {
      busy = false;
      render();
    }
  });
})();

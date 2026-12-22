(() => {
  const $ = selector => document.querySelector(selector);
  const api = () => window.pywebview.api;

  const intro = $('#test-mode-intro');
  const question = $('#test-mode-question');
  const fit = $('#test-mode-fit');
  const closed = $('#test-mode-closed');
  const apply = $('#test-mode-apply');
  const status = $('#test-mode-status');
  const STATUS = { draft: 'rascunho', approved: 'aprovada' };

  let options = null;
  let busy = false;

  function chosen() {
    return options?.questions.find(item => item.id === question.value) || null;
  }

  function render() {
    const item = chosen();
    if (!options?.available) {
      fit.textContent = '';
    } else if (item) {
      fit.textContent = item.positions
        ? `Vai para ${item.positions} de ${options.positions} posições (${options.introductions} com introdução). A narração é gerada com a voz ativa.`
        : 'Nenhuma posição tem o mesmo número de alternativas desta pergunta.';
    }
    apply.disabled = busy || !item || !item.positions || !closed.checked;
  }

  async function load() {
    try {
      const result = await api().test_mode_options();
      if (result.error) throw new Error(result.error);
      options = result;
      const previous = question.value;
      question.replaceChildren(...result.questions.map(item => {
        const label = `${item.prompt} (${STATUS[item.status] || item.status}${item.topic ? `, ${item.topic}` : ''})`;
        return new Option(label, item.id);
      }));
      if (result.questions.some(item => item.id === previous)) question.value = previous;
      question.disabled = result.questions.length === 0;
      if (!result.available) intro.textContent = 'Leia a instalação para usar o modo de teste.';
      else if (!result.questions.length) intro.textContent = 'Crie, importe ou gere pelo menos uma pergunta na Biblioteca.';
      else intro.textContent = `${result.positions} posição(ões) reconhecidas na instalação.`;
    } catch (error) {
      intro.textContent = error.message;
    }
    render();
  }

  apply.addEventListener('click', async () => {
    const item = chosen();
    if (!item) return;
    busy = true;
    render();
    status.textContent = `Gerando a narração e gravando ${item.positions} posições… Pode levar até um minuto.`;
    try {
      const result = await api().test_mode_apply(item.id);
      if (result.error) throw new Error(result.error);
      const files = result.result.files.length;
      status.textContent = `Modo de teste aplicado: ${Object.keys(result.result.slots).length} posições, ${files} arquivo(s). Abra o jogo e comece uma partida. Depois, restaure os originais em Instalação.`;
      closed.checked = false;
      window.dispatchEvent(new CustomEvent('toolkit-installation-changed'));
    } catch (error) {
      status.textContent = error.message;
    } finally {
      busy = false;
      render();
    }
  });

  question.addEventListener('change', render);
  closed.addEventListener('change', render);
  window.addEventListener('pywebviewready', load);
  window.addEventListener('toolkit-source-changed', load);
  window.addEventListener('toolkit-installation-changed', load);
  window.addEventListener('toolkit-library-refresh', load);
  window.addEventListener('toolkit-library-changed', load);
  window.addEventListener('toolkit-pagechange', event => {
    if (event.detail === 'shuffle') load();
  });
})();

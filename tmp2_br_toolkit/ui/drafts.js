(() => {
  const $ = selector => document.querySelector(selector);
  const api = () => window.pywebview.api;

  // Library: generate drafts ------------------------------------------------------------------
  const topic = $('#drafts-topic');
  const count = $('#drafts-count');
  const difficulty = $('#drafts-difficulty');
  const options = $('#drafts-options');
  const generate = $('#drafts-generate');
  const cancel = $('#drafts-cancel');
  const progress = $('#drafts-progress');
  const status = $('#drafts-status');
  const created = $('#drafts-created');
  const rejected = $('#drafts-rejected');
  const rejectedSummary = $('#drafts-rejected-summary');
  const rejectedList = $('#drafts-rejected-list');

  // Models: generator settings -----------------------------------------------------------------
  const generatorStatus = $('#generator-status');
  const url = $('#generator-url');
  const model = $('#generator-model');
  const probe = $('#generator-probe');
  const save = $('#generator-save');

  let configured = false;
  let running = false;
  let pollTimer;
  let shownCreated = 0;

  function renderButtons() {
    const valid = Number(count.value) >= 1 && Number(count.value) <= 10;
    generate.disabled = !configured || running || !valid;
    cancel.hidden = !running;
    progress.hidden = !running;
    save.disabled = !url.value.trim() || !model.value;
  }

  function item(text, action) {
    const entry = document.createElement('li');
    entry.textContent = text;
    if (action) entry.append(action);
    return entry;
  }

  function renderRun(run) {
    running = run.state === 'running';
    if (run.state === 'idle') {
      renderButtons();
      return;
    }
    progress.max = run.requested;
    progress.value = run.created.length;
    created.hidden = run.created.length === 0;
    created.replaceChildren(...run.created.map(question => {
      const open = document.createElement('button');
      open.type = 'button';
      open.textContent = 'Abrir';
      open.addEventListener('click', () => {
        window.dispatchEvent(new CustomEvent('toolkit-open-question', { detail: { id: question.id } }));
      });
      return item(question.topic ? `${question.prompt} (${question.topic})` : question.prompt, open);
    }));
    rejected.hidden = run.rejected.length === 0;
    rejectedSummary.textContent = `Descartadas (${run.rejected.length})`;
    rejectedList.replaceChildren(...run.rejected.map(entry => item(entry.prompt ? `${entry.prompt} — ${entry.reason}` : entry.reason)));
    if (run.created.length !== shownCreated) {
      shownCreated = run.created.length;
      window.dispatchEvent(new CustomEvent('toolkit-library-refresh'));
    }
    const made = `${run.created.length} de ${run.requested} rascunho(s)`;
    if (running) status.textContent = `Gerando… rodada ${run.round} de ${run.rounds}. ${made} até agora. O modelo pode levar alguns minutos.`;
    else if (run.state === 'done') status.textContent = run.created.length ? `${made} criados. Revise os fatos de cada um antes de aprovar.` : 'Nenhum rascunho aproveitável. Veja os descartados e tente outro tema ou modelo.';
    else if (run.state === 'cancelled') status.textContent = `Geração cancelada. ${made} criados.`;
    else if (run.state === 'error') status.textContent = run.error;
    renderButtons();
  }

  async function poll() {
    clearTimeout(pollTimer);
    try {
      const run = await api().drafts_job();
      renderRun(run);
      if (run.state === 'running') pollTimer = setTimeout(poll, 1000);
    } catch (error) {
      status.textContent = error.message;
    }
  }

  generate.addEventListener('click', async () => {
    running = true;
    shownCreated = 0;
    renderButtons();
    status.textContent = 'Pedindo ao modelo…';
    try {
      const run = await api().drafts_generate({
        topic: topic.value.trim(),
        count: Number(count.value),
        difficulty: difficulty.value,
        options: Number(options.value),
      });
      if (run.error) throw new Error(run.error);
      renderRun(run);
      pollTimer = setTimeout(poll, 1000);
    } catch (error) {
      running = false;
      status.textContent = error.message;
      renderButtons();
    }
  });

  cancel.addEventListener('click', async () => {
    cancel.disabled = true;
    status.textContent = 'Cancelando depois da resposta atual do modelo…';
    try {
      await api().drafts_cancel();
    } finally {
      cancel.disabled = false;
    }
  });

  count.addEventListener('input', renderButtons);

  function showModels(names, selected) {
    model.replaceChildren(...names.map(name => new Option(name, name)));
    if (selected && !names.includes(selected)) model.prepend(new Option(`${selected} (não encontrado)`, selected));
    if (selected) model.value = selected;
    renderButtons();
  }

  probe.addEventListener('click', async () => {
    probe.disabled = true;
    generatorStatus.textContent = 'Procurando…';
    try {
      const result = await api().drafts_probe(url.value.trim());
      if (result.error) throw new Error(result.error);
      showModels(result.models, model.value);
      generatorStatus.textContent = result.models.length ? `${result.models.length} modelo(s) encontrado(s). Escolha um e salve.` : 'O servidor respondeu, mas não oferece nenhum modelo.';
    } catch (error) {
      generatorStatus.textContent = error.message;
    } finally {
      probe.disabled = false;
    }
  });

  save.addEventListener('click', async () => {
    save.disabled = true;
    try {
      const result = await api().save_draft_settings(url.value.trim(), model.value);
      if (result.error) throw new Error(result.error);
      configured = true;
      if (!running) status.textContent = '';
      generatorStatus.textContent = `Gerador configurado: ${result.settings.model}.`;
    } catch (error) {
      generatorStatus.textContent = error.message;
    } finally {
      renderButtons();
    }
  });

  url.addEventListener('input', renderButtons);
  model.addEventListener('change', renderButtons);

  async function loadSettings() {
    try {
      const result = await api().get_draft_settings();
      const settings = result.settings;
      configured = Boolean(settings);
      if (settings) {
        url.value = settings.url;
        showModels(result.models, settings.model);
        generatorStatus.textContent = result.reachable ? `Gerador configurado: ${settings.model}.` : `Gerador configurado, mas o servidor não respondeu agora. ${result.warning || ''}`.trim();
      } else if (result.detected) {
        url.value = result.detected.url;
        showModels(result.models);
        generatorStatus.textContent = `${result.detected.name} encontrado nesta máquina. Escolha o modelo e salve.`;
      } else {
        generatorStatus.textContent = 'Nenhum servidor de modelo encontrado. Abra um e informe o endereço.';
      }
      if (!configured) status.textContent = 'Configure o gerador em Modelos para gerar rascunhos.';
      renderRun(await api().drafts_job());
      if (running) pollTimer = setTimeout(poll, 1000);
    } catch (error) {
      generatorStatus.textContent = error.message;
    }
    renderButtons();
  }

  window.addEventListener('pywebviewready', loadSettings);
})();

(() => {
  const $ = selector => document.querySelector(selector);
  const api = () => window.pywebview.api;

  const intro = $('#batch-intro');
  const form = $('#batch-form');
  const size = $('#batch-size');
  const topic = $('#batch-topic');
  const difficulty = $('#batch-difficulty');
  const repeat = $('#batch-repeat');
  const seed = $('#batch-seed');
  const corrections = $('#batch-corrections');
  const active = $('#batch-active');
  const relax = $('#batch-relax');
  const drawButton = $('#batch-draw');
  const status = $('#batch-status');
  const result = $('#batch-result');
  const summary = $('#batch-summary');
  const deficit = $('#batch-deficit');
  const deficitText = $('#batch-deficit-text');
  const relaxAgain = $('#batch-relax-again');
  const rows = $('#batch-rows');
  const audioButton = $('#batch-audio');
  const audioCancel = $('#batch-audio-cancel');
  const applyStart = $('#batch-apply-start');
  const progress = $('#batch-progress');
  const audioStatus = $('#batch-audio-status');
  const confirmBox = $('#batch-confirm');
  const confirmText = $('#batch-confirm-text');
  const copyWarning = $('#batch-copy-warning');
  const closed = $('#batch-closed');
  const confirmButton = $('#batch-confirm-button');
  const cancel = $('#batch-cancel');
  const applyStatus = $('#batch-apply-status');

  const KIND_LABELS = { question: 'Pergunta do lote', correction: 'Correção aprovada', original: 'Volta ao original' };

  let preview = null;
  let job = null;
  let busy = false;
  let ready = false;
  let pollTimer;

  function settings() {
    return {
      size: Number(size.value),
      topic: topic.value,
      difficulty: difficulty.value,
      repeatDays: Number(repeat.value),
      seed: seed.value.trim(),
      withCorrections: corrections.checked,
      includeActive: active.checked,
      relaxRepeat: relax.checked,
    };
  }

  function renderButtons() {
    const running = job?.state === 'running';
    drawButton.disabled = !ready || busy || running || !(Number(size.value) >= 1);
    audioButton.disabled = busy || running || !preview || preview.audio.pending === 0;
    audioButton.hidden = !preview || preview.audio.total === 0;
    audioCancel.hidden = !running;
    applyStart.disabled = busy || running || !preview || preview.changes.length === 0 || preview.audio.pending > 0;
    confirmButton.disabled = busy || !closed.checked;
    cancel.disabled = busy;
  }

  function clearPreview(message = '') {
    preview = null;
    result.hidden = true;
    confirmBox.hidden = true;
    status.textContent = message;
    renderButtons();
  }

  async function loadOptions() {
    try {
      const options = await api().shuffle_options();
      if (options.error) throw new Error(options.error);
      const selected = topic.value;
      topic.replaceChildren(new Option('Todos', ''), ...options.topics.map(name => new Option(name, name)));
      topic.value = options.topics.includes(selected) ? selected : '';
      ready = options.approved > 0 && options.positions > 0;
      if (!size.dataset.touched) size.value = options.defaults.size;
      intro.textContent = !options.positions
        ? 'Leia a instalação para sortear um lote.'
        : options.approved
          ? `${options.approved} pergunta(s) aprovada(s) · ${options.positions} posições na instalação.`
          : 'Aprove perguntas na Biblioteca para sortear um lote.';
    } catch (error) {
      ready = false;
      intro.textContent = error.message;
    }
    renderButtons();
  }

  function describeAudio() {
    if (!preview) return;
    const { total, pending } = preview.audio;
    audioButton.textContent = pending ? `Gerar áudios (${pending} pendente(s))` : 'Áudios prontos';
    if (!total) audioStatus.textContent = 'O lote não precisa de áudios novos.';
    else if (!pending) audioStatus.textContent = `Todos os ${total} áudio(s) do lote estão prontos.`;
    else if (job?.state !== 'running') audioStatus.textContent = `${pending} de ${total} áudio(s) ainda precisam ser gerados com a voz ativa.`;
  }

  function cell(text, note) {
    const element = document.createElement('td');
    element.textContent = text || '—';
    if (note) {
      const small = document.createElement('span');
      small.className = 'kind';
      small.textContent = note;
      element.append(small);
    }
    return element;
  }

  function renderPreview() {
    const entering = preview.changes.filter(change => change.kind === 'question').length;
    const back = preview.changes.length - entering;
    summary.textContent = `${entering} pergunta(s) entram · ${back} posição(ões) voltam à base · `
      + `${preview.preserved} preservada(s) · semente ${preview.seed}`;
    const notes = [];
    if (preview.missing > 0) {
      notes.push(`Faltaram ${preview.missing} pergunta(s) para o lote de ${preview.requested}: o lote ficou com ${preview.drawn}.`);
      if (preview.heldBack) notes.push(`${preview.heldBack} pergunta(s) saíram do jogo há pouco e ficaram de fora pelo intervalo de repetição.`);
      if (preview.excluded.active) notes.push(`${preview.excluded.active} já está(ão) no jogo.`);
      if (preview.excluded.filters) notes.push(`${preview.excluded.filters} não passam nos filtros.`);
      if (preview.excluded.incompatible) notes.push(`${preview.excluded.incompatible} têm um número de alternativas que nenhuma posição usa.`);
    }
    deficit.hidden = notes.length === 0;
    deficitText.textContent = notes.join(' ');
    relaxAgain.hidden = !(preview.missing > 0 && preview.heldBack > 0);

    rows.replaceChildren(...preview.changes.map(change => {
      const row = document.createElement('tr');
      const leaving = change.leaving || change.current;
      row.append(
        cell(change.position),
        cell(leaving, change.leaving ? 'Pergunta da toolkit' : 'Original do jogo'),
        change.kind === 'original'
          ? cell(KIND_LABELS.original)
          : cell(change.question.prompt, [
            KIND_LABELS[change.kind], change.question.topic,
            change.question.outdated ? `revisão ${change.question.revision}, há uma mais nova` : null,
          ].filter(Boolean).join(' · ')),
      );
      return row;
    }));
    result.hidden = false;
    describeAudio();
    renderButtons();
  }

  async function runDraw(overrides = {}) {
    busy = true;
    renderButtons();
    status.textContent = 'Sorteando…';
    confirmBox.hidden = true;
    applyStatus.textContent = '';
    try {
      const response = await api().shuffle_draw({ ...settings(), ...overrides });
      if (response.error) throw new Error(response.error);
      preview = response;
      status.textContent = preview.changes.length
        ? 'Prévia pronta. Nada foi gravado: confira, gere os áudios e aplique.'
        : 'O sorteio não muda nenhuma posição.';
      renderPreview();
    } catch (error) {
      clearPreview(error.message);
    } finally {
      busy = false;
      renderButtons();
    }
  }

  form.addEventListener('submit', event => {
    event.preventDefault();
    if (!drawButton.disabled) runDraw();
  });
  form.addEventListener('input', event => {
    if (event.target === size) size.dataset.touched = 'true';
    renderButtons();
  });
  relaxAgain.addEventListener('click', () => {
    relax.checked = true;
    runDraw({ seed: preview.seed });
  });

  // Audio job ------------------------------------------------------------------------------

  function renderJob() {
    const running = job?.state === 'running';
    progress.hidden = !running;
    if (running) {
      progress.max = Math.max(job.total, 1);
      progress.value = job.done;
      audioStatus.textContent = `Gerando áudios: ${job.done} de ${job.total}…`;
    }
    renderButtons();
  }

  async function poll() {
    try {
      job = await api().shuffle_job();
    } catch {
      job = null;
    }
    renderJob();
    if (job?.state === 'running') {
      pollTimer = window.setTimeout(poll, 250);
      return;
    }
    if (!preview || job?.token !== preview.token) return;
    if (job.state === 'done') {
      preview.audio.pending = 0;
      describeAudio();
    } else if (job.state === 'cancelled') {
      audioStatus.textContent = `Geração cancelada depois de ${job.done} de ${job.total} áudio(s). Os prontos ficam no cache.`;
      preview.audio.pending = Math.max(preview.audio.pending - job.done, 0);
      audioButton.textContent = `Gerar áudios (${preview.audio.pending} pendente(s))`;
    } else if (job.state === 'error') {
      audioStatus.textContent = `A geração falhou. ${job.error}`;
    }
    renderButtons();
  }

  audioButton.addEventListener('click', async () => {
    busy = true;
    renderButtons();
    try {
      const response = await api().shuffle_prepare_audio(preview.token);
      if (response.error) throw new Error(response.error);
      job = response;
    } catch (error) {
      audioStatus.textContent = error.message;
    } finally {
      busy = false;
      renderJob();
    }
    window.clearTimeout(pollTimer);
    poll();
  });

  audioCancel.addEventListener('click', async () => {
    audioCancel.disabled = true;
    job = await api().shuffle_cancel();
    audioStatus.textContent = 'Cancelando…';
  });

  // Apply ----------------------------------------------------------------------------------

  applyStart.addEventListener('click', async () => {
    const entering = preview.changes.filter(change => change.kind === 'question').length;
    confirmText.textContent = `${preview.changes.length} posição(ões) serão gravadas de uma vez na pasta do jogo: `
      + `${entering} com perguntas do lote e ${preview.changes.length - entering} voltando à base. `
      + 'Os originais são guardados antes e podem ser restaurados em Instalação. O histórico só é gravado se tudo der certo.';
    closed.checked = false;
    confirmBox.hidden = false;
    copyWarning.hidden = true;
    renderButtons();
    closed.focus();
    try {
      copyWarning.hidden = !(await api().get_apply_status()).copyWarning;
    } catch {
      copyWarning.hidden = true;
    }
  });
  closed.addEventListener('change', renderButtons);
  cancel.addEventListener('click', () => {
    confirmBox.hidden = true;
    renderButtons();
  });

  confirmButton.addEventListener('click', async () => {
    busy = true;
    renderButtons();
    applyStatus.textContent = 'Gravando o lote na pasta do jogo…';
    try {
      const response = await api().shuffle_apply(preview.token);
      if (response.error) throw new Error(response.error);
      const files = response.result.files.length;
      const applied = `Lote aplicado: ${Object.keys(response.result.slots).length} posição(ões), ${files} arquivo(s). Semente ${preview.seed}.`;
      clearPreview();
      applyStatus.textContent = response.warning ? `${applied} ${response.warning}` : applied;
      window.dispatchEvent(new CustomEvent('toolkit-installation-changed'));
    } catch (error) {
      applyStatus.textContent = error.message;
      confirmBox.hidden = true;
    } finally {
      busy = false;
      renderButtons();
    }
  });

  // Lifecycle ------------------------------------------------------------------------------

  window.addEventListener('toolkit-batch-preview', event => {
    preview = event.detail;
    seed.value = preview.seed || '';
    confirmBox.hidden = true;
    applyStatus.textContent = '';
    const when = new Date(preview.reproduces.appliedAt).toLocaleString('pt-BR');
    status.textContent = preview.changes.length
      ? `Reprodução do lote de ${when}, com as mesmas perguntas e revisões. Nada foi gravado: gere os áudios e aplique.`
      : `O lote de ${when} já está no jogo.`;
    renderPreview();
  });
  window.addEventListener('pywebviewready', loadOptions);
  window.addEventListener('toolkit-pagechange', event => {
    if (event.detail === 'shuffle') loadOptions();
  });
  for (const name of ['toolkit-source-changed', 'toolkit-library-changed', 'toolkit-installation-changed']) {
    window.addEventListener(name, () => {
      if (preview) clearPreview('A instalação ou a biblioteca mudou. Sorteie de novo.');
      loadOptions();
    });
  }
})();

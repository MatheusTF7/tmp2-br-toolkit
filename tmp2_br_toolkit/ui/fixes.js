(() => {
  const $ = selector => document.querySelector(selector);
  const api = () => window.pywebview.api;

  const summary = $('#fix-summary');
  const filter = $('#fix-filter');
  const applyStart = $('#fix-apply-start');
  const refresh = $('#fix-refresh');
  const confirmBox = $('#fix-confirm');
  const confirmText = $('#fix-confirm-text');
  const copyWarning = $('#fix-copy-warning');
  const closed = $('#fix-closed');
  const confirmButton = $('#fix-confirm-button');
  const cancel = $('#fix-cancel');
  const listStatus = $('#fix-status');
  const empty = $('#fix-empty');
  const table = $('#fix-table');
  const rows = $('#fix-rows');
  const stale = $('#fix-stale');
  const staleList = $('#fix-stale-list');

  const editor = $('#fix-editor');
  const title = $('#fix-title');
  const badge = $('#fix-badge');
  const installedBadge = $('#fix-installed');
  const issues = $('#fix-issues');
  const originalPrompt = $('#fix-original-prompt');
  const originalOptions = $('#fix-original-options');
  const originalScript = $('#fix-original-script');
  const originalIntroBlock = $('#fix-original-intro-block');
  const originalIntro = $('#fix-original-intro');
  const form = $('#fix-form');
  const prompt = $('#fix-prompt');
  const optionList = $('#fix-options');
  const script = $('#fix-script');
  const copyPrompt = $('#fix-copy-prompt');
  const keepScript = $('#fix-keep-script');
  const audioNote = $('#fix-audio-note');
  const notes = $('#fix-notes');
  const problems = $('#fix-problems');
  const save = $('#fix-save');
  const discard = $('#fix-discard');
  const formStatus = $('#fix-form-status');

  const approval = $('#fix-approval');
  const approvalDirty = $('#fix-approval-dirty');
  const factCheck = $('#fix-fact-check');
  const generateAudio = $('#fix-generate-audio');
  const audioStatus = $('#fix-audio-status');
  const listen = $('#fix-listen');
  const listened = $('#fix-listened');
  const listenScript = $('#fix-listen-script');
  const listenAudio = $('#fix-listen-audio');
  const blockers = $('#fix-blockers');
  const approve = $('#fix-approve');
  const reopen = $('#fix-reopen');
  const undo = $('#fix-undo');
  const approvalStatus = $('#fix-approval-status');
  const revisions = $('#fix-revisions');
  const revisionsSummary = $('#fix-revisions-summary');
  const revisionList = $('#fix-revision-list');

  const STATUS_LABELS = { draft: 'Rascunho', approved: 'Aprovada', archived: 'Arquivada' };
  const INSTALLED_LABELS = { original: 'Original', correction: 'Corrigida', question: 'Outra pergunta' };

  let listing = null;
  let entry = null;
  let dirty = false;
  let busy = false;
  let clip = null;
  let pendingAction = null;

  function correction() {
    return entry && entry.correction;
  }

  function normalized(text) {
    return text.normalize('NFKC').toLocaleLowerCase('pt-BR').split(/\s+/).filter(Boolean).join(' ');
  }

  function listItems(element, texts) {
    element.replaceChildren(...texts.map(text => {
      const item = document.createElement('li');
      item.textContent = text;
      return item;
    }));
  }

  function changed() {
    window.dispatchEvent(new CustomEvent('toolkit-installation-changed'));
  }

  // List -----------------------------------------------------------------------------------

  function visible(item) {
    const value = filter.value;
    if (value === 'problems') return item.severity === 'error' || item.severity === 'warning';
    if (value === 'corrections') return Boolean(item.correction);
    if (value === 'info') return item.severity === 'info';
    return true;
  }

  function renderList() {
    if (!listing) return;
    const problemsCount = listing.items.filter(item => item.severity === 'error' || item.severity === 'warning').length;
    const corrected = listing.items.filter(item => item.correction).length;
    summary.textContent = `${listing.total} posições analisadas · ${problemsCount} com erro ou aviso · ${corrected} com correção · `
      + `${listing.ready.length} correção(ões) aprovada(s) aguardando aplicação.`;
    applyStart.textContent = listing.ready.length
      ? `Aplicar correções aprovadas (${listing.ready.length})`
      : 'Aplicar correções aprovadas';
    renderButtons();

    const items = listing.items.filter(visible);
    rows.replaceChildren(...items.map(item => {
      const row = document.createElement('tr');
      if (entry && entry.position === item.position) row.setAttribute('aria-selected', 'true');
      const position = document.createElement('td');
      const open = document.createElement('button');
      open.type = 'button';
      open.className = 'link';
      open.textContent = item.position;
      open.addEventListener('click', () => openPosition(item.position));
      position.append(open);
      const promptCell = document.createElement('td');
      promptCell.textContent = item.prompt;
      const issueCell = document.createElement('td');
      for (const found of item.issues) {
        const line = document.createElement('div');
        line.className = `severity-${found.severity}`;
        line.textContent = found.message;
        issueCell.append(line);
      }
      const correctionCell = document.createElement('td');
      if (item.correction) {
        const tag = document.createElement('span');
        tag.className = `badge badge-${item.correction.status}`;
        tag.textContent = STATUS_LABELS[item.correction.status];
        correctionCell.append(tag);
      } else {
        correctionCell.textContent = '—';
      }
      const installedCell = document.createElement('td');
      installedCell.textContent = INSTALLED_LABELS[item.installed];
      row.append(position, promptCell, issueCell, correctionCell, installedCell);
      return row;
    }));
    table.hidden = items.length === 0;
    empty.hidden = items.length > 0;
    empty.textContent = listing.items.length === 0
      ? 'Nenhum problema encontrado nas perguntas originais.'
      : 'Nenhuma posição com este filtro.';

    stale.hidden = listing.stale.length === 0;
    listItems(staleList, listing.stale.map(item => `Posição ${item.position}: ${item.prompt}`));
  }

  async function loadList() {
    refresh.disabled = true;
    try {
      const result = await api().fix_list();
      if (result.error) throw new Error(result.error);
      listing = result;
      renderList();
    } catch (error) {
      listing = null;
      rows.replaceChildren();
      table.hidden = true;
      empty.hidden = true;
      stale.hidden = true;
      summary.textContent = error.message;
      renderButtons();
    } finally {
      refresh.disabled = false;
    }
  }

  filter.addEventListener('change', renderList);
  refresh.addEventListener('click', () => {
    listStatus.textContent = '';
    loadList();
  });

  // Writing to the game ------------------------------------------------------------------------

  function renderButtons() {
    const writing = pendingAction !== null;
    applyStart.disabled = busy || writing || !listing || listing.ready.length === 0;
    confirmButton.disabled = busy || !closed.checked;
    cancel.disabled = busy;
    undo.disabled = busy || dirty || writing;
  }

  async function askConfirmation(action, text) {
    pendingAction = action;
    confirmText.textContent = text;
    closed.checked = false;
    confirmBox.hidden = false;
    copyWarning.hidden = true;
    renderButtons();
    confirmBox.scrollIntoView({ block: 'nearest' });
    closed.focus();
    try {
      const status = await api().get_apply_status();
      copyWarning.hidden = !status.copyWarning;
    } catch {
      copyWarning.hidden = true;
    }
  }

  function closeConfirmation() {
    pendingAction = null;
    confirmBox.hidden = true;
    renderButtons();
  }

  applyStart.addEventListener('click', () => askConfirmation(
    { method: 'fix_apply', args: [null], done: 'Correções aplicadas' },
    `${listing.ready.length} correção(ões) aprovada(s) serão gravadas de uma vez na pasta do jogo: `
      + `${listing.ready.join(', ')}. Roteiros mantidos usam o áudio original do jogo. `
      + 'Os originais são guardados antes, e cada posição pode voltar ao original depois.',
  ));

  undo.addEventListener('click', () => askConfirmation(
    { method: 'fix_undo', args: [[entry.position]], done: `Posição ${entry.position} devolvida ao original` },
    `A posição ${entry.position} volta ao conteúdo e aos áudios originais do jogo. As outras posições alteradas continuam como estão. `
      + 'A correção continua salva na biblioteca.',
  ));

  closed.addEventListener('change', renderButtons);
  cancel.addEventListener('click', closeConfirmation);

  confirmButton.addEventListener('click', async () => {
    const action = pendingAction;
    busy = true;
    renderButtons();
    listStatus.textContent = 'Gravando…';
    try {
      const result = await api()[action.method](...action.args);
      if (result.error) {
        if (result.kind === 'stale') changed();
        throw new Error(result.error);
      }
      const files = result.result.files.length;
      listStatus.textContent = `${action.done}. ${files} arquivo(s) alterado(s).`;
      closeConfirmation();
      changed();
      await loadList();
      if (entry) await openPosition(entry.position, { focus: false });
    } catch (error) {
      listStatus.textContent = error.message;
    } finally {
      busy = false;
      renderButtons();
    }
  });

  // Editor ---------------------------------------------------------------------------------

  function flaggedOptions() {
    const flagged = new Set();
    for (const found of entry.issues) for (const index of found.options || []) flagged.add(index);
    return flagged;
  }

  function renderOriginal() {
    const original = entry.original;
    listItems(issues, entry.issues.map(found => found.message));
    originalPrompt.textContent = original.prompt;
    const flagged = flaggedOptions();
    originalOptions.replaceChildren(...original.options.map((text, index) => {
      const item = document.createElement('li');
      item.textContent = text || '(vazia)';
      item.classList.toggle('correct', original.correctFlags[index]);
      item.classList.toggle('flagged', flagged.has(index));
      return item;
    }));
    originalScript.textContent = original.narrationScript;
    originalIntroBlock.hidden = !original.introductionScript;
    originalIntro.textContent = original.introductionScript || '';
  }

  function optionRow(text, checked, flagged) {
    const item = document.createElement('li');
    item.classList.toggle('flagged', flagged);
    const radio = document.createElement('input');
    radio.type = 'radio';
    radio.name = 'fix-correct-option';
    radio.checked = checked;
    const input = document.createElement('input');
    input.type = 'text';
    input.value = text;
    item.append(radio, input);
    return item;
  }

  function fillForm(content) {
    prompt.value = content.prompt;
    const flagged = correction() ? new Set() : flaggedOptions();
    optionList.replaceChildren(...content.options.map((text, index) => optionRow(text, index === content.correctIndex, flagged.has(index))));
    [...optionList.children].forEach((item, index) => {
      item.querySelector('input[type="radio"]').setAttribute('aria-label', `Alternativa ${index + 1} é a correta`);
      item.querySelector('input[type="text"]').setAttribute('aria-label', `Texto da alternativa ${index + 1}`);
    });
    script.value = content.narrationScript;
    notes.value = content.notes || '';
  }

  function collect() {
    const items = [...optionList.children];
    const checked = items.findIndex(item => item.querySelector('input[type="radio"]').checked);
    return {
      prompt: prompt.value,
      options: items.map(item => item.querySelector('input[type="text"]').value),
      correctIndex: checked < 0 ? null : checked,
      narrationScript: script.value,
      notes: notes.value.trim() || null,
    };
  }

  function validate(content) {
    const found = [];
    if (!content.prompt.trim()) found.push('Escreva o enunciado.');
    const options = content.options.map(text => text.trim());
    if (options.some(text => !text)) found.push('Preencha todas as alternativas.');
    const filled = options.filter(Boolean).map(normalized);
    if (new Set(filled).size !== filled.length) found.push('Ainda há alternativas visualmente repetidas.');
    if (content.correctIndex === null) found.push('Marque a alternativa correta.');
    if (!content.narrationScript.trim()) found.push('Escreva o roteiro da narração.');
    const original = entry.original;
    const same = content.prompt.trim() === original.prompt.trim()
      && options.every((text, index) => text === original.options[index].trim())
      && original.correctFlags[content.correctIndex] && original.correctFlags.filter(Boolean).length === 1
      && content.narrationScript.trim() === original.narrationScript.trim();
    if (same && !correction()) found.push('A correção ainda é igual ao original.');
    return found;
  }

  function renderForm() {
    const content = collect();
    const found = validate(content);
    listItems(problems, found);
    problems.hidden = !dirty || found.length === 0;
    save.disabled = busy || !dirty || found.length > 0;
    discard.disabled = busy || !dirty;
    const keeps = content.narrationScript.trim() === entry.original.narrationScript.trim();
    keepScript.disabled = keeps;
    audioNote.textContent = keeps
      ? 'O roteiro é o original: a narração gravada do jogo será mantida.'
      : 'O roteiro mudou: a narração será gerada com a voz ativa e precisa ser ouvida antes de aprovar.';
  }

  function resetClip() {
    clip = null;
    listenAudio.pause();
    listenAudio.removeAttribute('src');
    listenAudio.load();
    listen.hidden = true;
    audioStatus.textContent = '';
  }

  function renderApproval() {
    const item = correction();
    approval.hidden = !item && entry?.installed === 'original';
    if (approval.hidden) return;
    approvalDirty.hidden = !dirty;
    for (const element of [factCheck.closest('label'), approve, reopen, blockers]) element.hidden = !item;
    undo.hidden = entry.installed === 'original';
    undo.textContent = entry.installed === 'correction' ? 'Desfazer correção no jogo' : 'Devolver o original ao jogo';
    renderButtons();
    generateAudio.hidden = !item || item.keepsNarration;
    if (!item) return;
    factCheck.checked = item.factChecked;
    factCheck.disabled = busy || dirty || item.status === 'archived';
    generateAudio.disabled = busy || dirty;
    listened.textContent = item.narrationListened ? '· ouvida' : '· ainda não ouvida';
    listened.classList.toggle('done', item.narrationListened);
    listItems(blockers, item.status === 'draft' ? item.blockers : []);
    approve.hidden = item.status !== 'draft';
    approve.disabled = busy || dirty || item.blockers.length > 0;
    reopen.hidden = item.status === 'draft';
    reopen.disabled = busy || dirty;
    reopen.textContent = item.status === 'approved' ? 'Retirar aprovação' : 'Voltar para rascunho';
  }

  function renderRevisions(items) {
    revisions.hidden = !correction();
    if (revisions.hidden) return;
    revisionsSummary.textContent = `Revisões (${items.length})`;
    revisionList.replaceChildren(...items.map(revision => {
      const item = document.createElement('li');
      const text = document.createElement('span');
      text.textContent = `Revisão ${revision.number} · ${new Date(revision.createdAt).toLocaleString('pt-BR')} — ${revision.prompt}`;
      item.append(text);
      if (revision.number !== correction().revision) {
        const restore = document.createElement('button');
        restore.type = 'button';
        restore.textContent = 'Restaurar esta versão';
        restore.disabled = busy || dirty;
        restore.addEventListener('click', () => change('library_revert', [revision.number], `Revisão ${revision.number} restaurada como nova revisão.`));
        item.append(restore);
      }
      return item;
    }));
  }

  function showEntry(result, { keepClip = false } = {}) {
    entry = result;
    dirty = false;
    editor.hidden = false;
    title.textContent = `Posição ${entry.position}`;
    const item = correction();
    badge.hidden = !item;
    if (item) {
      badge.className = `badge badge-${item.status}`;
      badge.textContent = `Correção · ${STATUS_LABELS[item.status]} · revisão ${item.revision}`;
    }
    installedBadge.hidden = false;
    installedBadge.textContent = `No jogo: ${INSTALLED_LABELS[entry.installed]}`;
    renderOriginal();
    fillForm(item || entry.suggestion);
    if (!keepClip) resetClip();
    formStatus.textContent = item ? '' : 'A sugestão parte do original. Corrija os campos marcados e salve.';
    renderForm();
    renderApproval();
    renderRevisions(entry.revisions);
  }

  async function openPosition(position, { focus = true } = {}) {
    if (dirty && entry && entry.position !== position) {
      formStatus.textContent = 'Salve ou descarte as alterações antes de abrir outra posição.';
      save.focus();
      return;
    }
    approvalStatus.textContent = '';
    try {
      const result = await api().fix_get(position);
      if (result.error) throw new Error(result.error);
      showEntry(result);
      renderList();
      if (focus) title.focus();
    } catch (error) {
      listStatus.textContent = error.message;
    }
  }

  function edited() {
    dirty = true;
    formStatus.textContent = '';
    renderForm();
    renderApproval();
    renderRevisions(entry.revisions);
  }

  form.addEventListener('input', edited);
  form.addEventListener('change', edited);
  copyPrompt.addEventListener('click', () => {
    script.value = prompt.value;
    edited();
  });
  keepScript.addEventListener('click', () => {
    script.value = entry.original.narrationScript;
    edited();
  });

  form.addEventListener('submit', async event => {
    event.preventDefault();
    if (save.disabled) return;
    busy = true;
    renderForm();
    formStatus.textContent = 'Salvando…';
    try {
      const created = !correction();
      const result = await api().fix_save(entry.position, collect());
      if (result.error) throw new Error(result.error);
      busy = false;
      showEntry(result);
      formStatus.textContent = created ? 'Correção salva como rascunho.' : `Revisão ${correction().revision} salva.`;
      loadList();
    } catch (error) {
      formStatus.textContent = error.message;
    } finally {
      busy = false;
      renderForm();
      renderApproval();
    }
  });

  discard.addEventListener('click', async () => {
    dirty = false;
    await openPosition(entry.position);
    formStatus.textContent = 'Alterações descartadas.';
  });

  // Review and approval -----------------------------------------------------------------------

  async function change(method, args, message) {
    busy = true;
    renderApproval();
    approvalStatus.textContent = '';
    try {
      const result = await api()[method](correction().id, ...args);
      if (result.error) throw new Error(result.error);
      const fresh = await api().fix_get(entry.position);
      if (fresh.error) throw new Error(fresh.error);
      busy = false;
      showEntry(fresh, { keepClip: true });
      approvalStatus.textContent = message;
      loadList();
    } catch (error) {
      approvalStatus.textContent = error.message;
    } finally {
      busy = false;
      renderApproval();
    }
  }

  factCheck.addEventListener('change', () => change(
    'library_fact_check', [factCheck.checked],
    factCheck.checked ? 'Revisão factual registrada nesta versão.' : 'Revisão factual desmarcada.',
  ));
  approve.addEventListener('click', () => change('library_approve', [], 'Correção aprovada. Aplique-a pela lista acima.'));
  reopen.addEventListener('click', () => change('library_reopen', [], 'A correção voltou para rascunho.'));

  generateAudio.addEventListener('click', async () => {
    busy = true;
    renderApproval();
    resetClip();
    audioStatus.textContent = 'Gerando a narração com a voz ativa…';
    const position = entry.position;
    try {
      const result = await api().library_generate_audio(correction().id);
      if (result.error) throw new Error(result.error);
      if (!entry || entry.position !== position) return;
      clip = result.clips.narration;
      listenScript.textContent = clip.script;
      listenAudio.src = clip.url;
      listen.hidden = false;
      audioStatus.textContent = `Voz: ${result.voice}. Ouça até o fim para registrar a escuta.`;
    } catch (error) {
      audioStatus.textContent = error.message;
    } finally {
      busy = false;
      renderApproval();
    }
  });

  listenAudio.addEventListener('ended', async () => {
    if (!correction() || !clip) return;
    try {
      const result = await api().library_record_listening(correction().id, 'narration', clip.script);
      if (result.error) throw new Error(result.error);
      const fresh = await api().fix_get(entry.position);
      if (fresh.error) throw new Error(fresh.error);
      showEntry(fresh, { keepClip: true });
      approvalStatus.textContent = 'Escuta da narração registrada.';
      loadList();
    } catch (error) {
      approvalStatus.textContent = error.message;
    }
  });

  // Lifecycle ----------------------------------------------------------------------------------

  function forget() {
    if (dirty) return;
    entry = null;
    editor.hidden = true;
    resetClip();
  }

  window.addEventListener('toolkit-pagechange', event => {
    if (event.detail === 'fixes' && !busy) loadList();
  });
  window.addEventListener('toolkit-source-changed', () => {
    closeConfirmation();
    forget();
    listing = null;
    if (!$('#fixes-page').hidden) loadList();
  });
  window.addEventListener('toolkit-installation-changed', () => {
    if (!$('#fixes-page').hidden && !busy) loadList();
  });
})();

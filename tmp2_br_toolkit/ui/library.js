(() => {
  const $ = selector => document.querySelector(selector);
  const api = () => window.pywebview.api;

  const newButton = $('#library-new');
  const importButton = $('#library-import');
  const importBundledButton = $('#library-import-bundled');
  const exportButton = $('#library-export');
  const catalogFormat = $('#catalog-format');
  const catalogExample = $('#catalog-example');
  const libraryStatus = $('#library-status');
  const filterStatus = $('#library-filter-status');
  const filterTopic = $('#library-filter-topic');
  const filterSearch = $('#library-filter-search');
  const empty = $('#library-empty');
  const table = $('#library-table');
  const rows = $('#library-rows');

  const editor = $('#editor');
  const editorTitle = $('#editor-title');
  const badge = $('#editor-badge');
  const form = $('#editor-form');
  const prompt = $('#edit-prompt');
  const optionList = $('#edit-options');
  const addOption = $('#add-option');
  const narration = $('#edit-narration');
  const copyPrompt = $('#copy-prompt');
  const intro = $('#edit-introduction');
  const topic = $('#edit-topic');
  const topicList = $('#topic-list');
  const difficulty = $('#edit-difficulty');
  const notes = $('#edit-notes');
  const problems = $('#editor-problems');
  const duplicates = $('#duplicates');
  const duplicateList = $('#duplicate-list');
  const save = $('#editor-save');
  const discard = $('#editor-discard');
  const editorStatus = $('#editor-status');

  const approval = $('#approval');
  const approvalDirty = $('#approval-dirty');
  const factCheck = $('#fact-check');
  const generateAudio = $('#generate-audio');
  const audioStatus = $('#audio-status');
  const blockers = $('#blockers');
  const approve = $('#approve');
  const archive = $('#archive');
  const reopen = $('#reopen');
  const approvalStatus = $('#approval-status');
  const revisions = $('#revisions');
  const revisionsSummary = $('#revisions-summary');
  const revisionList = $('#revision-list');

  const listeners = {
    narration: { panel: $('#listen-narration'), script: $('#listen-narration-script'), audio: $('#listen-narration-audio'), mark: $('#narration-listened') },
    introduction: { panel: $('#listen-introduction'), script: $('#listen-introduction-script'), audio: $('#listen-introduction-audio'), mark: $('#introduction-listened') },
  };

  const STATUS_LABELS = { draft: 'Rascunho', approved: 'Aprovada', archived: 'Arquivada' };
  const FILTER_LABELS = { '': 'Todas', draft: 'Rascunhos', approved: 'Aprovadas', archived: 'Arquivadas' };

  let current = null;
  let dirty = false;
  let busy = false;
  let exampleLoaded = false;
  let duplicateTimer;
  let searchTimer;
  let clips = {};
  let revisionItems = [];

  function formatDate(value) {
    const date = new Date(value);
    return Number.isNaN(date.getTime()) ? value : date.toLocaleString('pt-BR');
  }

  function normalized(text) {
    return text.normalize('NFKC').toLocaleLowerCase('pt-BR').split(/\s+/).filter(Boolean).join(' ');
  }

  function libraryChanged() {
    window.dispatchEvent(new CustomEvent('toolkit-library-changed'));
  }

  // List -----------------------------------------------------------------------------------

  function renderList(result) {
    const counts = result.counts;
    const total = Object.values(counts).reduce((sum, value) => sum + value, 0);
    for (const option of filterStatus.options) {
      const count = option.value ? counts[option.value] : total;
      option.textContent = `${FILTER_LABELS[option.value]} (${count})`;
    }
    const selectedTopic = filterTopic.value;
    filterTopic.replaceChildren(new Option('Todos', ''), ...result.topics.map(name => new Option(name, name)));
    filterTopic.value = result.topics.includes(selectedTopic) ? selectedTopic : '';
    topicList.replaceChildren(...result.topics.map(name => new Option(name)));

    rows.replaceChildren(...result.questions.map(item => {
      const row = document.createElement('tr');
      if (current && current.id === item.id) row.setAttribute('aria-selected', 'true');
      const promptCell = document.createElement('td');
      const open = document.createElement('button');
      open.type = 'button';
      open.className = 'link';
      open.textContent = item.prompt;
      open.addEventListener('click', () => openQuestion(item.id));
      promptCell.append(open);
      const topicCell = document.createElement('td');
      topicCell.textContent = item.topic || '—';
      const statusCell = document.createElement('td');
      const tag = document.createElement('span');
      tag.className = `badge badge-${item.status}`;
      tag.textContent = STATUS_LABELS[item.status];
      statusCell.append(tag);
      const pending = document.createElement('td');
      pending.textContent = item.status === 'draft' ? (item.blockers.length ? `${item.blockers.length} pendência(s)` : 'Pronta para aprovar') : '—';
      row.append(promptCell, topicCell, statusCell, pending);
      return row;
    }));
    table.hidden = result.questions.length === 0;
    empty.hidden = result.questions.length > 0;
    empty.textContent = total === 0
      ? 'A biblioteca está vazia. Crie uma pergunta ou importe um catálogo JSON.'
      : 'Nenhuma pergunta com estes filtros.';
  }

  async function refreshList() {
    try {
      const result = await api().library_list(filterStatus.value, filterTopic.value, filterSearch.value.trim());
      if (result.error) throw new Error(result.error);
      renderList(result);
    } catch (error) {
      libraryStatus.textContent = `Falha ao carregar a biblioteca. ${error.message}`;
    }
  }

  filterStatus.addEventListener('change', refreshList);
  filterTopic.addEventListener('change', refreshList);
  filterSearch.addEventListener('input', () => {
    window.clearTimeout(searchTimer);
    searchTimer = window.setTimeout(refreshList, 250);
  });

  // Editor ---------------------------------------------------------------------------------

  function optionRow(text = '', checked = false) {
    const item = document.createElement('li');
    const radio = document.createElement('input');
    radio.type = 'radio';
    radio.name = 'correct-option';
    radio.checked = checked;
    radio.setAttribute('aria-label', 'Alternativa correta');
    const input = document.createElement('input');
    input.type = 'text';
    input.value = text;
    input.setAttribute('aria-label', 'Texto da alternativa');
    const remove = document.createElement('button');
    remove.type = 'button';
    remove.textContent = 'Remover';
    remove.addEventListener('click', () => {
      item.remove();
      renumberOptions();
      edited();
    });
    item.append(radio, input, remove);
    return item;
  }

  function renumberOptions() {
    const items = [...optionList.children];
    items.forEach((item, index) => {
      item.querySelector('input[type="text"]').setAttribute('aria-label', `Texto da alternativa ${index + 1}`);
      item.querySelector('button').disabled = items.length <= 2;
    });
  }

  function collect() {
    const items = [...optionList.children];
    const checked = items.findIndex(item => item.querySelector('input[type="radio"]').checked);
    return {
      prompt: prompt.value,
      options: items.map(item => item.querySelector('input[type="text"]').value),
      correctIndex: checked < 0 ? null : checked,
      narrationScript: narration.value,
      introductionScript: intro.value.trim() || null,
      topic: topic.value.trim() || null,
      difficulty: difficulty.value || null,
      notes: notes.value.trim() || null,
    };
  }

  function validate(content) {
    const found = [];
    if (!content.prompt.trim()) found.push('Escreva o enunciado.');
    const options = content.options.map(text => text.trim());
    if (options.length < 2) found.push('Use pelo menos duas alternativas.');
    if (options.some(text => !text)) found.push('Preencha todas as alternativas.');
    const filled = options.filter(Boolean).map(normalized);
    if (new Set(filled).size !== filled.length) found.push('Há alternativas visualmente repetidas.');
    if (content.correctIndex === null) found.push('Marque a alternativa correta.');
    if (!content.narrationScript.trim()) found.push('Escreva o roteiro da narração.');
    return found;
  }

  function renderProblems() {
    const found = validate(collect());
    problems.replaceChildren(...found.map(text => {
      const item = document.createElement('li');
      item.textContent = text;
      return item;
    }));
    problems.hidden = !dirty || found.length === 0;
    save.disabled = busy || !dirty || found.length > 0;
    discard.disabled = busy || !dirty;
  }

  function fillForm(question) {
    prompt.value = question ? question.prompt : '';
    const options = question ? question.options : ['', '', '', ''];
    optionList.replaceChildren(...options.map((text, index) => optionRow(text, question && index === question.correctIndex)));
    renumberOptions();
    narration.value = question ? question.narrationScript : '';
    intro.value = question?.introductionScript || '';
    topic.value = question?.topic || '';
    difficulty.value = question?.difficulty || '';
    notes.value = question?.notes || '';
  }

  function resetClips() {
    clips = {};
    for (const listener of Object.values(listeners)) {
      listener.audio.pause();
      listener.audio.removeAttribute('src');
      listener.audio.load();
      listener.panel.hidden = true;
    }
    audioStatus.textContent = '';
  }

  function renderApproval() {
    approval.hidden = !current;
    if (!current) return;
    approvalDirty.hidden = !dirty;
    factCheck.checked = current.factChecked;
    factCheck.disabled = busy || dirty || current.status === 'archived';
    generateAudio.disabled = busy || dirty;
    generateAudio.textContent = current.introductionScript ? 'Gerar narração e introdução para ouvir' : 'Gerar narração para ouvir';
    listeners.narration.mark.textContent = current.narrationListened ? '· ouvida' : '· ainda não ouvida';
    listeners.introduction.mark.textContent = current.introductionListened ? '· ouvida' : '· ainda não ouvida';
    for (const element of Object.values(listeners).map(listener => listener.mark)) {
      element.classList.toggle('done', element.textContent === '· ouvida');
    }
    const pending = current.status === 'draft' ? current.blockers : [];
    blockers.replaceChildren(...pending.map(text => {
      const item = document.createElement('li');
      item.textContent = text;
      return item;
    }));
    approve.hidden = current.status !== 'draft';
    approve.disabled = busy || dirty || current.blockers.length > 0;
    archive.hidden = current.status === 'archived';
    archive.disabled = busy || dirty;
    reopen.hidden = current.status === 'draft';
    reopen.disabled = busy || dirty;
    reopen.textContent = current.status === 'approved' ? 'Retirar aprovação' : 'Voltar para rascunho';
  }

  function renderRevisions(items = revisionItems) {
    revisionItems = items;
    revisions.hidden = !current;
    if (!current) return;
    revisionsSummary.textContent = `Revisões (${items.length})`;
    revisionList.replaceChildren(...items.map(revision => {
      const item = document.createElement('li');
      const text = document.createElement('span');
      const checked = revision.factChecked ? ' · fatos conferidos' : '';
      text.textContent = `Revisão ${revision.number} · ${revision.source} · ${formatDate(revision.createdAt)}${checked} — ${revision.prompt}`;
      item.append(text);
      if (revision.number !== current.revision) {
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

  function showItem(result, { keepClips = false } = {}) {
    current = result.question;
    dirty = false;
    editor.hidden = false;
    editorTitle.textContent = 'Editar pergunta';
    badge.hidden = false;
    badge.className = `badge badge-${current.status}`;
    badge.textContent = `${STATUS_LABELS[current.status]} · revisão ${current.revision}`;
    fillForm(current);
    if (!keepClips) resetClips();
    duplicates.hidden = true;
    renderProblems();
    renderApproval();
    renderRevisions(result.revisions);
    checkDuplicates();
  }

  function canLeave() {
    if (!dirty) return true;
    editorStatus.textContent = 'Salve ou descarte as alterações antes de abrir outra pergunta.';
    save.focus();
    return false;
  }

  async function openQuestion(id) {
    if (!canLeave()) return;
    editorStatus.textContent = '';
    approvalStatus.textContent = '';
    try {
      const result = await api().library_get(id);
      if (result.error) throw new Error(result.error);
      showItem(result);
      editorTitle.focus();
      refreshList();
    } catch (error) {
      libraryStatus.textContent = error.message;
    }
  }

  function newQuestion() {
    if (!canLeave()) return;
    current = null;
    dirty = false;
    editor.hidden = false;
    editorTitle.textContent = 'Nova pergunta';
    badge.hidden = true;
    fillForm(null);
    resetClips();
    duplicates.hidden = true;
    editorStatus.textContent = 'A pergunta é salva como rascunho.';
    renderProblems();
    renderApproval();
    renderRevisions([]);
    editorTitle.focus();
    prompt.focus();
  }

  function edited() {
    dirty = true;
    editorStatus.textContent = '';
    renderProblems();
    renderApproval();
    renderRevisions();
  }

  async function checkDuplicates() {
    const text = prompt.value.trim();
    if (!text) {
      duplicates.hidden = true;
      return;
    }
    try {
      const result = await api().library_duplicates(text, current ? current.id : null);
      if (result.error) throw new Error(result.error);
      duplicateList.replaceChildren(...result.matches.slice(0, 5).map(match => {
        const item = document.createElement('li');
        const origin = match.origin === 'installation' ? 'no jogo' : 'na biblioteca';
        item.textContent = `${match.prompt} (${origin}, ${Math.round(match.score * 100)}% parecido)`;
        return item;
      }));
      duplicates.hidden = result.matches.length === 0;
    } catch {
      duplicates.hidden = true;
    }
  }

  form.addEventListener('input', event => {
    edited();
    if (event.target === prompt) {
      window.clearTimeout(duplicateTimer);
      duplicateTimer = window.setTimeout(checkDuplicates, 400);
    }
  });
  form.addEventListener('change', edited);

  addOption.addEventListener('click', () => {
    optionList.append(optionRow());
    renumberOptions();
    optionList.lastElementChild.querySelector('input[type="text"]').focus();
    edited();
  });

  copyPrompt.addEventListener('click', () => {
    narration.value = prompt.value;
    edited();
  });

  form.addEventListener('submit', async event => {
    event.preventDefault();
    if (save.disabled) return;
    busy = true;
    renderProblems();
    editorStatus.textContent = 'Salvando…';
    try {
      const result = await api().library_save(current ? current.id : null, collect());
      if (result.error) throw new Error(result.error);
      const created = !current;
      const revised = current && result.question.revision !== current.revision;
      busy = false;
      showItem(result);
      editorStatus.textContent = created
        ? 'Rascunho criado.'
        : revised ? `Revisão ${result.question.revision} salva.` : 'Nada mudou.';
      refreshList();
      libraryChanged();
    } catch (error) {
      editorStatus.textContent = error.message;
    } finally {
      busy = false;
      renderProblems();
      renderApproval();
    }
  });

  discard.addEventListener('click', () => {
    if (current) {
      openQuestionFresh(current.id);
    } else {
      dirty = false;
      editor.hidden = true;
    }
  });

  async function openQuestionFresh(id) {
    dirty = false;
    await openQuestion(id);
    editorStatus.textContent = 'Alterações descartadas.';
  }

  // Review and approval -----------------------------------------------------------------------

  async function change(method, args, message) {
    busy = true;
    renderApproval();
    approvalStatus.textContent = '';
    try {
      const result = await api()[method](current.id, ...args);
      if (result.error) throw new Error(result.error);
      busy = false;
      showItem(result, { keepClips: true });
      approvalStatus.textContent = message;
      refreshList();
      libraryChanged();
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
  approve.addEventListener('click', () => change('library_approve', [], 'Pergunta aprovada. Ela já aparece no Mix Shuffle.'));
  archive.addEventListener('click', () => change('library_archive', [], 'Pergunta arquivada.'));
  reopen.addEventListener('click', () => change('library_reopen', [], 'A pergunta voltou para rascunho.'));

  generateAudio.addEventListener('click', async () => {
    busy = true;
    renderApproval();
    resetClips();
    audioStatus.textContent = 'Gerando áudio com a voz ativa…';
    const question = current;
    try {
      const result = await api().library_generate_audio(question.id);
      if (result.error) throw new Error(result.error);
      if (current !== question) return;
      clips = result.clips;
      for (const [role, clip] of Object.entries(clips)) {
        const listener = listeners[role];
        listener.script.textContent = clip.script;
        listener.audio.src = clip.url;
        listener.panel.hidden = false;
      }
      audioStatus.textContent = `Voz: ${result.voice}. Ouça até o fim para registrar a escuta.`;
    } catch (error) {
      audioStatus.textContent = error.message;
    } finally {
      busy = false;
      renderApproval();
    }
  });

  for (const [role, listener] of Object.entries(listeners)) {
    listener.audio.addEventListener('ended', async () => {
      const clip = clips[role];
      if (!current || !clip) return;
      try {
        const result = await api().library_record_listening(current.id, role, clip.script);
        if (result.error) throw new Error(result.error);
        showItem(result, { keepClips: true });
        approvalStatus.textContent = role === 'narration' ? 'Escuta da narração registrada.' : 'Escuta da introdução registrada.';
        refreshList();
      } catch (error) {
        approvalStatus.textContent = error.message;
      }
    });
  }

  // Catalog files ----------------------------------------------------------------------------

  function setBusyButtons(value) {
    for (const button of [newButton, importButton, importBundledButton, exportButton]) button.disabled = value;
  }

  async function importCatalog(method) {
    setBusyButtons(true);
    libraryStatus.textContent = 'Importando…';
    try {
      const result = await api()[method]();
      if (result.cancelled) {
        libraryStatus.textContent = '';
        return;
      }
      if (result.error) throw new Error(result.error);
      const { added, updated, unchanged } = result.report;
      libraryStatus.textContent = `${added.length} nova(s) como rascunho · ${updated.length} atualizada(s) como nova revisão · ${unchanged.length} sem mudança.`;
      await refreshList();
      if (current) openQuestion(current.id);
      libraryChanged();
    } catch (error) {
      libraryStatus.textContent = `Falha ao importar. ${error.message}`;
    } finally {
      setBusyButtons(false);
    }
  }

  importButton.addEventListener('click', () => importCatalog('library_import'));
  importBundledButton.addEventListener('click', () => importCatalog('library_import_bundled'));
  newButton.addEventListener('click', newQuestion);

  exportButton.addEventListener('click', async () => {
    setBusyButtons(true);
    try {
      const result = await api().library_export();
      if (result.cancelled) return;
      if (result.error) throw new Error(result.error);
      libraryStatus.textContent = `${result.exported} pergunta(s) aprovada(s) exportada(s) para ${result.file}.`;
    } catch (error) {
      libraryStatus.textContent = error.message;
    } finally {
      setBusyButtons(false);
    }
  });

  catalogFormat.addEventListener('toggle', async () => {
    if (!catalogFormat.open || exampleLoaded) return;
    try {
      const result = await api().get_catalog_example();
      if (result.error) throw new Error(result.error);
      catalogExample.textContent = JSON.stringify(result.example, null, 2);
      exampleLoaded = true;
    } catch (error) {
      catalogExample.textContent = `Falha ao carregar o exemplo. ${error.message}`;
    }
  });

  window.addEventListener('pywebviewready', async () => {
    setBusyButtons(false);
    await refreshList();
  });
  window.addEventListener('toolkit-library-refresh', refreshList);
  window.addEventListener('toolkit-open-question', event => openQuestion(event.detail.id));
  window.addEventListener('toolkit-source-changed', () => {
    if (current && !dirty) checkDuplicates();
  });
})();

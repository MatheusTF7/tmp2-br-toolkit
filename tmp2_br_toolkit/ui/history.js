(() => {
  const $ = selector => document.querySelector(selector);
  const api = () => window.pywebview.api;

  const status = $('#history-status');
  const empty = $('#history-empty');
  const list = $('#history-list');

  const KIND_LABELS = { batch: 'Lote', test: 'Troca de teste' };
  const DIFFICULTY_LABELS = { facil: 'fácil', media: 'média', dificil: 'difícil' };

  function formatDate(value) {
    const date = new Date(value);
    return Number.isNaN(date.getTime()) ? value : date.toLocaleString('pt-BR');
  }

  function describeSettings(batch) {
    const settings = batch.settings || {};
    const parts = [];
    if (batch.seed) parts.push(`semente ${batch.seed}`);
    if (settings.size) parts.push(`tamanho pedido ${settings.size}`);
    if (settings.topic) parts.push(`tema ${settings.topic}`);
    if (settings.difficulty) parts.push(`dificuldade ${DIFFICULTY_LABELS[settings.difficulty] || settings.difficulty}`);
    if (settings.repeat_days !== undefined) parts.push(`intervalo de ${settings.repeat_days} dia(s)${settings.relax_repeat ? ', flexibilizado' : ''}`);
    if (settings.include_active) parts.push('permitiu perguntas já no jogo');
    if (settings.withCorrections === false) parts.push('sem correções');
    if (settings.reproduces) parts.push('reprodução de um lote anterior');
    return parts.join(' · ');
  }

  function cell(text, note) {
    const element = document.createElement('td');
    element.textContent = text;
    if (note) {
      const small = document.createElement('span');
      small.className = 'kind';
      small.textContent = note;
      element.append(small);
    }
    return element;
  }

  function batchItem(batch) {
    const item = document.createElement('li');
    const head = document.createElement('div');
    head.className = 'history-head';
    const title = document.createElement('h3');
    title.textContent = `${KIND_LABELS[batch.kind] || batch.kind} · ${formatDate(batch.appliedAt)}`;
    head.append(title);
    if (batch.installed) {
      const badge = document.createElement('span');
      badge.className = 'badge badge-approved';
      badge.textContent = 'No jogo agora';
      head.append(badge);
    }
    const meta = document.createElement('p');
    meta.className = 'history-meta';
    meta.textContent = `${batch.items.length} pergunta(s)${describeSettings(batch) ? ' · ' + describeSettings(batch) : ''}`;

    const wrap = document.createElement('div');
    wrap.className = 'table-wrap';
    const table = document.createElement('table');
    table.className = 'data-table';
    table.innerHTML = '<thead><tr><th scope="col">Posição</th><th scope="col">Pergunta</th><th scope="col">Revisão</th><th scope="col">Aplicações</th></tr></thead>';
    const body = document.createElement('tbody');
    for (const entry of batch.items) {
      const row = document.createElement('tr');
      const notes = [entry.topic, entry.status === 'archived' ? 'arquivada' : null, entry.installed ? 'no jogo' : null].filter(Boolean);
      row.append(
        cell(entry.position),
        cell(entry.prompt, notes.join(' · ')),
        cell(`${entry.revision}`, entry.outdated ? 'há uma revisão mais nova' : null),
        cell(`${entry.applications}`),
      );
      body.append(row);
    }
    table.append(body);
    wrap.append(table);

    const actions = document.createElement('div');
    actions.className = 'actions';
    const reproduce = document.createElement('button');
    reproduce.type = 'button';
    reproduce.textContent = 'Reproduzir este lote';
    reproduce.disabled = batch.installed;
    reproduce.title = batch.installed ? 'Este lote já está no jogo.' : '';
    reproduce.addEventListener('click', () => reproduceBatch(batch, reproduce));
    actions.append(reproduce);

    item.append(head, meta, wrap, actions);
    return item;
  }

  async function loadHistory() {
    try {
      const result = await api().history_list();
      if (result.error) throw new Error(result.error);
      list.replaceChildren(...result.batches.map(batchItem));
      empty.hidden = result.batches.length > 0;
    } catch (error) {
      status.textContent = `Falha ao carregar o histórico. ${error.message}`;
    }
  }

  async function reproduceBatch(batch, button) {
    button.disabled = true;
    status.textContent = 'Preparando a reprodução…';
    try {
      const preview = await api().history_reproduce(batch.id);
      if (preview.error) throw new Error(preview.error);
      status.textContent = '';
      window.dispatchEvent(new CustomEvent('toolkit-batch-preview', { detail: preview }));
      document.querySelector('#shuffle-tab').click();
    } catch (error) {
      status.textContent = error.message;
      button.disabled = false;
    }
  }

  window.addEventListener('toolkit-pagechange', event => {
    if (event.detail === 'history') {
      status.textContent = '';
      loadHistory();
    }
  });
  window.addEventListener('toolkit-installation-changed', () => {
    if (!$('#history-page').hidden) loadHistory();
  });
})();

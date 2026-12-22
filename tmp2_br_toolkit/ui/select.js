// Themed pickers. Every <select> keeps working as the source of truth (value, options, change events),
// hidden behind a button and a list drawn with the app's theme. Inputs tied to a <datalist> get the
// same list as filtered suggestions instead of the browser's balloon. Scripts that rebuild options or
// set `select.value` need no change: the mirror follows them.
(() => {
  const SEARCH_FROM = 12;
  let serial = 0;
  let openPicker = null;

  const fold = text => text.normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLocaleLowerCase('pt-BR');

  function closeOpen() {
    if (openPicker) openPicker.close();
  }

  function placeList(anchor, list) {
    const rect = anchor.getBoundingClientRect();
    const below = window.innerHeight - rect.bottom - 8;
    const above = rect.top - 8;
    const upward = below < 200 && above > below;
    // At least as wide as the field, wider when the field is narrow, never past the window.
    const width = Math.min(Math.max(rect.width, 260), window.innerWidth - 16);
    list.style.left = `${Math.max(8, Math.min(rect.left, window.innerWidth - width - 8))}px`;
    list.style.width = `${width}px`;
    list.style.maxHeight = `${Math.max(120, Math.min(320, upward ? above : below))}px`;
    list.style.top = upward ? '' : `${rect.bottom + 4}px`;
    list.style.bottom = upward ? `${window.innerHeight - rect.top + 4}px` : '';
  }

  function accessibleName(control) {
    if (control.getAttribute('aria-label')) return control.getAttribute('aria-label');
    const label = control.closest('label') || (control.id && document.querySelector(`label[for="${control.id}"]`));
    if (!label) return '';
    const text = [...label.childNodes].filter(node => node.nodeType === Node.TEXT_NODE).map(node => node.textContent).join(' ');
    return text.trim();
  }

  // Select ------------------------------------------------------------------------------------

  function enhanceSelect(select) {
    if (select.dataset.picker || select.multiple) return;
    select.dataset.picker = 'select';
    const id = `picker-${++serial}`;
    const wrap = document.createElement('div');
    wrap.className = 'picker';
    const button = document.createElement('button');
    button.type = 'button';
    button.className = 'picker-button';
    button.id = `${id}-button`;
    button.setAttribute('aria-haspopup', 'listbox');
    button.setAttribute('aria-expanded', 'false');
    button.setAttribute('aria-controls', `${id}-list`);
    const label = document.createElement('span');
    label.className = 'picker-label';
    button.append(label);
    const panel = document.createElement('div');
    panel.className = 'picker-panel';
    panel.hidden = true;
    const search = document.createElement('input');
    search.type = 'search';
    search.className = 'picker-search';
    search.placeholder = 'Filtrar…';
    search.setAttribute('aria-label', 'Filtrar opções');
    search.autocomplete = 'off';
    const list = document.createElement('div');
    list.className = 'picker-list';
    list.id = `${id}-list`;
    list.setAttribute('role', 'listbox');
    panel.append(search, list);

    select.before(wrap);
    wrap.append(button, select);
    document.body.append(panel);
    select.classList.add('picker-native');
    select.tabIndex = -1;
    select.setAttribute('aria-hidden', 'true');

    let items = [];
    let active = -1;

    function selectedText() {
      const option = select.selectedOptions[0];
      return option ? option.textContent : '';
    }

    function sync() {
      label.textContent = selectedText() || '—';
      button.disabled = select.disabled;
      wrap.hidden = select.hidden;
      const name = accessibleName(select);
      if (name) button.setAttribute('aria-label', `${name}: ${label.textContent}`);
    }

    function render() {
      const query = fold(search.value.trim());
      list.replaceChildren();
      items = [];
      let lastGroup = null;
      for (const option of select.options) {
        if (option.hidden) continue;
        if (query && !fold(option.textContent).includes(query)) continue;
        const group = option.parentElement.tagName === 'OPTGROUP' ? option.parentElement.label : null;
        if (group && group !== lastGroup) {
          const heading = document.createElement('div');
          heading.className = 'picker-group';
          heading.setAttribute('role', 'presentation');
          heading.textContent = group;
          list.append(heading);
        }
        lastGroup = group;
        const item = document.createElement('div');
        item.className = 'picker-option';
        item.id = `${id}-option-${items.length}`;
        item.setAttribute('role', 'option');
        item.setAttribute('aria-selected', String(option.selected));
        if (option.disabled) item.setAttribute('aria-disabled', 'true');
        item.textContent = option.textContent;
        item.addEventListener('mousedown', event => event.preventDefault());
        item.addEventListener('click', () => choose(option));
        list.append(item);
        items.push({ item, option });
      }
      if (!items.length) {
        const empty = document.createElement('div');
        empty.className = 'picker-empty';
        empty.textContent = 'Nada encontrado.';
        list.append(empty);
      }
      setActive(Math.max(0, items.findIndex(entry => entry.option.selected)));
    }

    function setActive(index) {
      items.forEach(entry => entry.item.classList.remove('active'));
      active = items.length ? Math.min(Math.max(index, 0), items.length - 1) : -1;
      const entry = items[active];
      const owner = search.hidden ? button : search;
      if (entry) {
        entry.item.classList.add('active');
        entry.item.scrollIntoView({ block: 'nearest' });
        owner.setAttribute('aria-activedescendant', entry.item.id);
      } else {
        owner.removeAttribute('aria-activedescendant');
      }
    }

    function choose(option) {
      if (option.disabled) return;
      const changed = select.value !== option.value;
      select.value = option.value;
      close(true);
      if (changed) {
        select.dispatchEvent(new Event('input', { bubbles: true }));
        select.dispatchEvent(new Event('change', { bubbles: true }));
      }
    }

    function open() {
      if (button.disabled) return;
      closeOpen();
      search.hidden = select.options.length < SEARCH_FROM;
      search.value = '';
      render();
      panel.hidden = false;
      placeList(button, panel);
      button.setAttribute('aria-expanded', 'true');
      wrap.classList.add('open');
      openPicker = picker;
      if (!search.hidden) search.focus();
    }

    function close(refocus) {
      if (panel.hidden) return;
      panel.hidden = true;
      button.setAttribute('aria-expanded', 'false');
      button.removeAttribute('aria-activedescendant');
      wrap.classList.remove('open');
      if (openPicker === picker) openPicker = null;
      if (refocus) button.focus();
    }

    let typed = '';
    let typedTimer;

    function keys(event) {
      const isOpen = !panel.hidden;
      if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
        event.preventDefault();
        if (!isOpen) return open();
        setActive(active + (event.key === 'ArrowDown' ? 1 : -1));
      } else if (event.key === 'Home' && isOpen) {
        event.preventDefault();
        setActive(0);
      } else if (event.key === 'End' && isOpen) {
        event.preventDefault();
        setActive(items.length - 1);
      } else if (event.key === 'Enter' || (event.key === ' ' && event.target === button)) {
        event.preventDefault();
        if (!isOpen) return open();
        if (items[active]) choose(items[active].option);
      } else if (event.key === 'Escape' && isOpen) {
        event.preventDefault();
        event.stopPropagation();
        close(true);
      } else if (event.key === 'Tab' && isOpen) {
        close(false);
      } else if (event.target === button && event.key.length === 1 && !event.ctrlKey && !event.metaKey && !event.altKey) {
        // Type-ahead, as a native select does.
        clearTimeout(typedTimer);
        typed += fold(event.key);
        typedTimer = setTimeout(() => { typed = ''; }, 700);
        if (!isOpen) {
          const match = [...select.options].find(option => !option.disabled && fold(option.textContent).startsWith(typed));
          if (match) choose(match);
        } else {
          const index = items.findIndex(entry => fold(entry.option.textContent).startsWith(typed));
          if (index >= 0) setActive(index);
        }
      }
    }

    button.addEventListener('click', () => (panel.hidden ? open() : close(true)));
    button.addEventListener('keydown', keys);
    search.addEventListener('keydown', keys);
    search.addEventListener('input', render);
    select.addEventListener('change', sync);
    select.addEventListener('input', sync);
    new MutationObserver(() => {
      sync();
      if (!panel.hidden) render();
    }).observe(select, { childList: true, subtree: true, attributes: true, attributeFilter: ['disabled', 'hidden', 'label'], characterData: true });

    // Scripts set select.value or selectedIndex directly; mirror those too.
    for (const property of ['value', 'selectedIndex']) {
      const native = Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, property);
      Object.defineProperty(select, property, {
        configurable: true,
        get() { return native.get.call(this); },
        set(value) { native.set.call(this, value); sync(); },
      });
    }

    const picker = { close, contains: node => wrap.contains(node) || panel.contains(node) };
    sync();
  }

  // Suggestions for inputs with a datalist ------------------------------------------------------

  function enhanceSuggestions(input) {
    if (input.dataset.picker) return;
    const datalist = document.getElementById(input.getAttribute('list'));
    if (!datalist) return;
    input.dataset.picker = 'suggest';
    input.removeAttribute('list');  // no browser balloon
    const id = `picker-${++serial}`;
    const panel = document.createElement('div');
    panel.className = 'picker-panel suggestions';
    panel.hidden = true;
    const list = document.createElement('div');
    list.className = 'picker-list';
    list.id = `${id}-list`;
    list.setAttribute('role', 'listbox');
    panel.append(list);
    document.body.append(panel);
    input.setAttribute('role', 'combobox');
    input.setAttribute('aria-autocomplete', 'list');
    input.setAttribute('aria-expanded', 'false');
    input.setAttribute('aria-controls', list.id);

    let items = [];
    let active = -1;

    function render() {
      const query = fold(input.value.trim());
      const values = [...datalist.options].map(option => option.value).filter(Boolean);
      const matches = values.filter(value => fold(value).includes(query) && fold(value) !== query).slice(0, 50);
      list.replaceChildren();
      items = matches.map((value, index) => {
        const item = document.createElement('div');
        item.className = 'picker-option';
        item.id = `${id}-option-${index}`;
        item.setAttribute('role', 'option');
        item.setAttribute('aria-selected', 'false');
        item.textContent = value;
        item.addEventListener('mousedown', event => event.preventDefault());
        item.addEventListener('click', () => choose(value));
        list.append(item);
        return { item, value };
      });
      active = -1;
      input.removeAttribute('aria-activedescendant');
      return items.length > 0;
    }

    function setActive(index) {
      items.forEach(entry => entry.item.classList.remove('active'));
      if (!items.length) return;
      active = (index + items.length) % items.length;
      items[active].item.classList.add('active');
      items[active].item.scrollIntoView({ block: 'nearest' });
      input.setAttribute('aria-activedescendant', items[active].item.id);
    }

    function show() {
      if (input.disabled || !render()) return close();
      if (panel.hidden) closeOpen();
      panel.hidden = false;
      placeList(input, panel);
      input.setAttribute('aria-expanded', 'true');
      openPicker = picker;
    }

    function close() {
      if (panel.hidden) return;
      panel.hidden = true;
      input.setAttribute('aria-expanded', 'false');
      input.removeAttribute('aria-activedescendant');
      if (openPicker === picker) openPicker = null;
    }

    function choose(value) {
      input.value = value;
      close();
      input.dispatchEvent(new Event('input', { bubbles: true }));
      input.dispatchEvent(new Event('change', { bubbles: true }));
      close();
    }

    input.addEventListener('focus', show);
    input.addEventListener('input', () => { if (document.activeElement === input) show(); });
    input.addEventListener('blur', () => setTimeout(close, 120));
    input.addEventListener('keydown', event => {
      if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
        event.preventDefault();
        if (panel.hidden) show();
        setActive(active + (event.key === 'ArrowDown' ? 1 : -1));
      } else if (event.key === 'Enter' && !panel.hidden && items[active]) {
        event.preventDefault();
        choose(items[active].value);
      } else if (event.key === 'Escape' && !panel.hidden) {
        event.preventDefault();
        event.stopPropagation();
        close();
      }
    });
    const picker = { close, contains: node => node === input || panel.contains(node) };
  }

  function enhance(root) {
    root.querySelectorAll('select').forEach(enhanceSelect);
    root.querySelectorAll('input[list]').forEach(enhanceSuggestions);
  }

  document.addEventListener('mousedown', event => {
    if (openPicker && !openPicker.contains(event.target)) closeOpen();
  });
  window.addEventListener('resize', closeOpen);
  document.addEventListener('scroll', event => {
    if (openPicker && !openPicker.contains(event.target)) closeOpen();
  }, true);

  function start() {
    enhance(document);
    new MutationObserver(records => {
      for (const record of records) {
        for (const node of record.addedNodes) {
          if (node.nodeType !== Node.ELEMENT_NODE) continue;
          if (node.matches('select')) enhanceSelect(node);
          else if (node.matches('input[list]')) enhanceSuggestions(node);
          else enhance(node);
        }
      }
    }).observe(document.body, { childList: true, subtree: true });
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start);
  else start();
  window.toolkitPickers = { enhance };
})();

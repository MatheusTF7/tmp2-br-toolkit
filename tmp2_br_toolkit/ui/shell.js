const screens = document.querySelectorAll('[data-screen]');
const menuButtons = document.querySelectorAll('.menu [data-page]');
let currentPage = 'installation';

function navigate(page) {
  if (page === currentPage) return;
  currentPage = page;
  for (const button of menuButtons) {
    if (button.dataset.page === page) button.setAttribute('aria-current', 'page');
    else button.removeAttribute('aria-current');
  }
  for (const screen of screens) screen.hidden = !screen.dataset.screen.split(' ').includes(page);
  for (const header of document.querySelectorAll('[data-catalog-header]')) {
    header.hidden = header.dataset.catalogHeader !== page;
  }
  for (const audio of document.querySelectorAll('audio')) audio.pause();
  window.dispatchEvent(new CustomEvent('toolkit-pagechange', { detail: page }));
  window.scrollTo(0, 0);
  document.querySelector('.page:not([hidden]) .page-header:not([hidden]) h1').focus({ preventScroll: true });
}

for (const button of document.querySelectorAll('[data-page], [data-go]')) {
  button.addEventListener('click', () => navigate(button.dataset.page || button.dataset.go));
}

const appearanceForm = document.querySelector('#appearance-form');
const appearanceStatus = document.querySelector('#appearance-status');
let pendingAppearance = Promise.resolve();

function paintAppearance({theme, backdrop}) {
  document.documentElement.dataset.theme = theme;
  document.documentElement.dataset.backdrop = backdrop;
  appearanceForm.elements.theme.value = theme;
  appearanceForm.elements.backdrop.value = backdrop;
}

window.addEventListener('pywebviewready', async () => {
  try {
    paintAppearance(await window.pywebview.api.get_appearance());
  } catch (error) {
    appearanceStatus.textContent = `Falha ao carregar a aparência. ${error.message}`;
  } finally {
    for (const fieldset of appearanceForm.querySelectorAll('fieldset')) fieldset.disabled = false;
  }
});

appearanceForm.addEventListener('change', () => {
  const theme = appearanceForm.elements.theme.value;
  const backdrop = appearanceForm.elements.backdrop.value;
  paintAppearance({ theme, backdrop });
  appearanceStatus.textContent = '';
  pendingAppearance = pendingAppearance.then(async () => {
    try {
      const result = await window.pywebview.api.update_appearance(theme, backdrop);
      if (result.error) throw new Error(result.error);
      appearanceStatus.textContent = '';
    } catch (error) {
      appearanceStatus.textContent = `A aparência não foi salva. ${error.message}`;
    }
  });
});

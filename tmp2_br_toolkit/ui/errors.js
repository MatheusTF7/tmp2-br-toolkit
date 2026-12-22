// Loaded first and without defer, so errors of every other script reach the log and the banner.
(() => {
  let reported = 0;

  function api() {
    return window.pywebview && window.pywebview.api;
  }

  async function copyText(text) {
    try {
      await navigator.clipboard.writeText(text);
      return true;
    } catch {
      const area = document.createElement('textarea');
      area.value = text;
      area.setAttribute('readonly', '');
      area.style.position = 'fixed';
      area.style.opacity = '0';
      document.body.append(area);
      area.select();
      const copied = document.execCommand('copy');
      area.remove();
      return copied;
    }
  }

  async function copyDiagnostics() {
    const result = await api().get_diagnostics();
    if (result.error) throw new Error(result.error);
    return { text: result.text, copied: await copyText(result.text) };
  }

  window.toolkitDiagnostics = { copyDiagnostics };

  function showBanner(message) {
    const banner = document.querySelector('#error-banner');
    if (!banner) return;
    document.querySelector('#error-banner-text').textContent = message;
    banner.hidden = false;
  }

  function report(message, source, line) {
    reported += 1;
    if (reported > 20) return;
    const text = String(message || 'Erro desconhecido');
    if (api()) api().report_client_error(text, source || '', line || 0).catch(() => {});
    showBanner(text.length > 200 ? `${text.slice(0, 200)}…` : text);
  }

  window.addEventListener('error', event => {
    if (event.target && event.target !== window) return; // media or image load errors are handled where they occur
    report(event.message, event.filename, event.lineno);
  });
  window.addEventListener('unhandledrejection', event => {
    const reason = event.reason;
    report(reason && reason.message ? reason.message : String(reason), 'promise', 0);
  });

  document.addEventListener('DOMContentLoaded', () => {
    const banner = document.querySelector('#error-banner');
    const status = document.querySelector('#about-status');
    const reportBox = document.querySelector('#about-report');

    document.querySelector('#error-dismiss').addEventListener('click', () => { banner.hidden = true; });
    document.querySelector('#error-copy').addEventListener('click', async event => {
      const button = event.currentTarget;
      try {
        const { copied } = await copyDiagnostics();
        button.textContent = copied ? 'Diagnóstico copiado' : 'Não foi possível copiar';
      } catch {
        button.textContent = 'Falha ao gerar o diagnóstico';
      }
    });
    document.querySelector('#about-copy').addEventListener('click', async () => {
      status.textContent = 'Gerando…';
      try {
        const { text, copied } = await copyDiagnostics();
        reportBox.textContent = text;
        status.textContent = copied ? 'Diagnóstico copiado para a área de transferência.' : 'Não foi possível copiar. Use "Ver diagnóstico" e copie o texto.';
      } catch (error) {
        status.textContent = `Falha ao gerar o diagnóstico. ${error.message}`;
      }
    });
    document.querySelector('#about-show').addEventListener('click', async () => {
      try {
        const result = await api().get_diagnostics();
        if (result.error) throw new Error(result.error);
        reportBox.textContent = result.text;
        reportBox.hidden = false;
      } catch (error) {
        status.textContent = `Falha ao gerar o diagnóstico. ${error.message}`;
      }
    });
  });

  window.addEventListener('pywebviewready', async () => {
    try {
      const info = await api().get_app_info();
      document.querySelector('#about-version').textContent = `TMP2 BR Toolkit ${info.version}`;
    } catch {
      // The version line keeps its default text.
    }
  });
})();

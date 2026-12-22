# Checklist de release

Siga na ordem. Um item que falhar interrompe o release.

## Antes do build

- [ ] O `LICENSE` (GPL-3.0-or-later) está no repositório, e [licencas.md](licencas.md) reflete os componentes desta versão.
- [ ] `__version__` em `tmp2_br_toolkit/__init__.py` tem a versão nova, e o plano e o README descrevem o que entrou.
- [ ] A árvore de trabalho está limpa (`git status`) e no commit que será publicado.
- [ ] A prova controlada no jogo foi feita com esta versão, na instalação usada pela Steam (não numa cópia):
  - [ ] o enunciado, as alternativas e os acentos aparecem no anfitrião e nos celulares;
  - [ ] a resposta correta pontua;
  - [ ] a narração e a introdução tocam;
  - [ ] Restaurar originais deixa a instalação idêntica, e a Steam não acusa diferença em "Verificar integridade".

## Build

```powershell
powershell -ExecutionPolicy Bypass -File packaging\build.ps1 -Voice "<caminho de um modelo .onnx baixado>"
```

O script para no primeiro erro e executa, em ordem:
1. auditoria do repositório (`tools/audit_repo.py`);
2. Ruff;
3. Pytest;
4. PyInstaller;
5. coleta das licenças;
6. autoteste do executável;
7. zip.

- [ ] O autoteste passou em todos os itens, inclusive `voz`.
- [ ] `licencas/LEIA-ME.txt` lista todos os componentes, e nenhum aparece sem licença.

## Teste do pacote, numa máquina ou conta limpa

- [ ] Extrair o zip numa pasta com espaços e acentos no caminho e abrir o executável.
- [ ] Sem WebView2, o app explica o que falta e fecha. Com WebView2, a janela abre.
- [ ] Baixar uma voz, gerar e ouvir uma narração.
- [ ] Ler uma instalação, aprovar uma pergunta, aplicar uma troca de teste e restaurar.
- [ ] "Copiar diagnóstico" não traz caminhos, nome de usuário nem e-mail.
- [ ] O log em `%LOCALAPPDATA%\TMP2 BR Toolkit\logs` registra a abertura e o encerramento.

## Publicação

- [ ] `python tools/audit_repo.py` sem problemas (o build já roda, mas rode de novo se algo mudou).
- [ ] O release traz o zip, o código-fonte da toolkit e os links do código-fonte do Piper e do FFmpeg nas versões incluídas.
- [ ] As notas do release dizem que o app não é oficial, que não inclui conteúdo do jogo e que as vozes são baixadas à parte.
- [ ] Criar a tag `v<versão>` no commit do build.

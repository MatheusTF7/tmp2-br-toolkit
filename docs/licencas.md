# Licenças e distribuição

Levantamento dos componentes que o pacote Windows inclui, das obrigações que eles trazem e do que ainda precisa ser decidido antes do primeiro release público. Este documento não é parecer jurídico.

## O que o pacote inclui

O build (`packaging/build.ps1`) gera a pasta `licencas/` ao lado do executável, a partir de `tools/third_party.py`. A lista sai das dependências de `requirements-desktop.txt`, e o build para se algum pacote não trouxer licença.

| Componente | Uso no app | Licença |
|---|---|---|
| piper-tts (Piper) | síntese da narração, no mesmo processo | GPL-3.0-or-later |
| eSpeak NG (dados e `espeakbridge`, dentro do piper-tts) | fonemas | GPL-3.0-or-later |
| FFmpeg (binário do imageio-ffmpeg, compilação "essentials" do gyan.dev) | codificação Ogg Vorbis, em processo separado | GPL-3.0-or-later nesta compilação |
| onnxruntime | execução do modelo de voz | MIT (com avisos de terceiros em `ThirdPartyNotices.txt`) |
| numpy, protobuf, flatbuffers, packaging | dependências do onnxruntime e do Piper | BSD, Apache-2.0 e afins |
| pywebview, bottle, proxy_tools | janela | BSD-3-Clause, MIT |
| pythonnet, clr_loader, cffi, pycparser | ponte com o WebView2 | MIT, MIT-0, BSD-3-Clause |
| imageio-ffmpeg, pathvalidate, typing_extensions | utilitários | BSD-2-Clause, MIT, PSF-2.0 |
| Python | runtime embutido pelo PyInstaller | PSF-2.0 |
| PyInstaller (bootloader) | inicialização do executável | GPL-2.0-or-later com exceção que permite distribuir o executável sob qualquer licença |

Não vão no pacote:
- o WebView2 Runtime, que é do Windows;
- as vozes, que o usuário baixa pelo app;
- nenhum arquivo do jogo.

## Obrigações da GPL ao distribuir

O Piper e o eSpeak NG rodam no mesmo processo do app. Por isso, o executável distribuído é uma obra combinada com componentes GPL-3. Na prática, ao publicar o zip é preciso:

1. **Incluir os textos das licenças.** O build já faz isso (`licencas/`).
2. **Oferecer o código-fonte correspondente** dos componentes GPL, na versão exata do pacote:
   - piper-tts: o sdist do PyPI ou a tag do repositório `OHF-Voice/piper1-gpl` correspondente à versão em `licencas/`;
   - FFmpeg: o código da versão indicada em `licencas/ffmpeg/VERSION.txt`, junto com a configuração da compilação publicada pelo gyan.dev.

   Isso pode ser cumprido com links ou cópias junto do release.
3. **Distribuir o código da toolkit sob uma licença compatível com a GPL-3**, já que ela forma uma obra combinada com o Piper. Isso está resolvido: a toolkit é GPL-3.0-or-later.

O FFmpeg roda em processo separado, o que em geral conta como agregação, e não como obra combinada. Mesmo assim, redistribuir o binário exige o texto da licença e a oferta do código-fonte.

## Licença da toolkit

**GPL-3.0-or-later** ([LICENSE](../LICENSE)), decidida em 22/12/2026. O projeto não tem fins comerciais e pede créditos a quem modificar ou redistribuir. A GPL garante os créditos e o código-fonte aberto em qualquer redistribuição, e combina com o Piper e o eSpeak NG, que vão no executável.

Uma cláusula "sem uso comercial" foi considerada e descartada. A GPL proíbe restrições adicionais, então essa cláusula impediria o zip de incluir o Piper. Além disso, ela tiraria o projeto da categoria de código aberto.

O pacote leva o `LICENSE` na raiz da pasta do app.

## Decisões pendentes

- **Vozes** (conferido em 22/12/2026). O app não redistribui as vozes, então isto vale para o crédito exibido e para o uso da narração, não para o zip.
  - **Cadu:** conjunto de dados CC0, base também CC0. Não há obrigação.
  - **Faber:** dados de treino CC0, mas o ajuste fino partiu do modelo base `hifi_tts_92`. Esse modelo foi treinado com a leitora 92 (Cori Samuel) do Hi-Fi TTS, que a OpenSLR (recurso 109) publica sob **CC BY 4.0** e que vem de audiolivros do LibriVox. O repositório `rhasspy/piper-checkpoints` declara MIT para os checkpoints. Por cautela, trate a voz como sujeita à atribuição da CC BY 4.0. A tela Modelos mostra esse crédito junto da voz, e o README e as notas do release devem repetir o crédito quando a Faber for a voz recomendada.
- **Marcas.** O app e a documentação citam o jogo só para descrever com o que ele funciona, e o `LEIA-ME.txt` diz que não é um produto oficial. Não usar logotipos nem artes do jogo.

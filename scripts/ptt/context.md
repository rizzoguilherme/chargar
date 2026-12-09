# PTT do Chargar (microfone do tablet)

Push-to-talk *fail-closed* do `Virtual Mic for AudioRelay`: o microfone fica mutado (`OFF`) e só abre
enquanto `F9` está pressionado (`ON`). Roda no logon pelo atalho `Chargar-PTT.lnk` da pasta Inicializar,
que chama `AutoHotkey64.exe` (v2) com `Chargar-PTT.ahk` desta pasta.

- `Chargar-PTT.ahk`: hotkey `F9`, watchdog a cada `PollIntervalMs` que muta de novo se algo desmutar, indicador
  flutuante e menu da bandeja. Mute por `SoundGetMute`/`SoundSetMute` nativos: nada de processo externo por
  consulta (o `SoundVolumeView` a cada 500 ms prendia o cursor de "carregando").
- Indicador no visual da HUD (`C:\dev\jarvis\vivo\assets\styles.css`: fundo `#000502`, verde `#00ff41`,
  Consolas, borda na cor do estado). Arrasta com o mouse sem roubar o foco; a posição fica em
  `C:\Chargar\PTT\logs\indicador.ini` (fora do git) e volta a `24,24` se cair fora da tela.
- `config.ini`: dispositivo (nome como o AutoHotkey lista em `SoundGetName`), intervalos, indicador e pastas.
  Log e `ptt-state.txt` vão para `C:\Chargar\PTT\logs`, fora do git.
- `mic-off.ico`, `mic-on.ico`: ícones da bandeja.

Mudou o script? Reinicie o PTT rodando o mesmo comando do atalho (`#SingleInstance Force` troca a instância;
a antiga muta ao sair). Histórico: `HANDOFF-estado-atual.md` (28/11 e 02/12/2026).

# Palmas ESP32-S3 (v6)

Liga o PC por duas palmas ou por `GET /ligar`; os dois também digitam a senha do Windows.
Hardware, pinagem e calibração: ver o resumo técnico em `docs/handoffs/HANDOFF-pc-ligar.md`.

## Gravar
1. Copie `segredos.h.example` para `segredos.h` (fora do git) e preencha Wi-Fi, token (`openssl rand -hex 24`), IP do PC.
2. Arduino IDE: placa ESP32S3 Dev Module, **USB Mode: USB-OTG (TinyUSB)**, USB CDC On Boot: Enabled. Grave pela porta **COM (UART)**.
3. Porta nativa no PC (vira teclado e Serial). Alimentação: carregador de parede.
4. No Serial (115200): `senha <texto>` grava a senha na NVS; `senha?` confere; `senha-apagar` remove; `log` mostra o registro das últimas tentativas (palma, `ligar=...`, `senha: ...`); `rt` pulsa o relé por 400 ms sem checar o PC (só teste de bancada).

## Regras
- **Proteções:** sem confirmação extra antes do pulso (decisão do dono: uma checagem só); se a placa reiniciar entre o pulso e a senha, a flag `pend` na NVS refaz a espera e digita. IP fixo opcional: `IP_FIXO_BYTES` e `GATEWAY_BYTES` em `segredos.h` (ver o `.example`).
- **Palmas e `/ligar` digitam a senha** (decisão do dono, 26/11/2026). Só acontece se o PC estava desligado e o relé pulsou; se o MCP do PC (8700) já responde, não digita. Risco: qualquer par de palmas com o PC desligado faz o logon.
- Só digita se o PC estava desligado e o relé foi acionado por aquele pedido, `SENHA_ESPERA_MS` depois (25 s; o PC liga em ~19 s).
- `GET /ligar`, `GET /estado` e `GET /log` (registro em RAM, sem cabo serial) exigem `Authorization: Bearer <TOKEN_LIGAR>`; resposta `{"resultado":"ligando|ja_ligado|pausa|sem_wifi"}`.
- Layout do teclado: pt-BR.
- **Verificação de logon (05/12/2026):** 20 s depois de digitar, a placa confere se o PC logou (8790/8700 abertas); se não, digita de novo (2 tentativas). O `/log` mostra `senha: pc logou`, `senha: nao logou, retentando` ou `senha: nao logou`.

## Nível da voz → tela do Jarvis (v7)
**Estado (26/11/2026):** a v7 é o firmware final validado (`11740f6`) mais o envio do nível. Compila (77 % da flash). **Gravada na placa em 01/12/2026** (`arduino-cli`, BOOT+RST); `/ligar` pelo Telegram testado com o PC desligado: relé pulsa e a senha é digitada 29 s depois. Palmas com a v7 ainda não testadas. Antes de gravar, confira que `segredos.h` tem `IP_FIXO_BYTES`/`GATEWAY_BYTES` se a placa depende de IP fixo.
O mesmo microfone alimenta a tela `C:\dev\jarvis\vivo`: o núcleo e as barras radiais se mexem com a sua voz.
- O firmware manda `n <0..255>` por **UDP** ao PC (`PC_IP`, porta `NIVEL_PORTA`, padrão 8792), ~16 vezes por segundo; silêncio repetido não gera pacote. UDP não bloqueia, então a detecção de palmas não é afetada. Sem token: só anima a tela.
- O receptor (`C:\dev\jarvis\palmas\receptor.py`) escuta essa porta, aceita só IP privado e pacote válido, e repassa `nivel:<0..1>` à tela por SSE. Se o Windows pedir, libere UDP 8792 (as regras do `python.exe` Private/Public já devem cobrir).
- **Calibrar:** no Serial, `nivel` liga/desliga a impressão do RMS e do valor enviado. Fale perto do microfone e ajuste `NIVEL_LOG_MIN` / `NIVEL_LOG_MAX` (log10 do RMS de 24 bits; padrão 3,6 a 5,2) até a barra ir de ~0 no silêncio a ~255 na voz alta.
- Não é reconhecimento de fala: só o volume. Áudio para transcrição seria outra etapa (streaming de PCM).

## Chargar → ESP32
O Chargar (e5) continua rodando `ssh … wake` no tablet (`pc_wake.py`, sem mudança). No tablet, o
`~/wake-send` passa a chamar o ESP32, com o WoL antigo de reserva:

```sh
#!/data/data/com.termux/files/usr/bin/sh
curl -fsS --max-time 20 -H "Authorization: Bearer $(cat ~/.esp32-token)" http://<IP-DO-ESP32>/ligar \
  | grep -qE '"(ligando|ja_ligado)"' \
  || wol <linha antiga do wake-send>
```
`~/.esp32-token` (chmod 600) tem o mesmo valor de `TOKEN_LIGAR`. Reserve o IP do ESP32 no roteador.

## Riscos conhecidos
- A senha fica na flash do ESP32 sem criptografia: quem tem a placa e um cabo a lê. Use uma conta local só para isso, ou PIN.
- Com a ponte IN-OUT soldada, o 5 V do USB do PC e o do carregador dividem o trilho: confira que a placa não realimenta a porta do PC (multímetro) antes de deixar ligada.
- **Testado em hardware em 26/11/2026:** com o PC desligado, duas palmas ligam o PC em ~1 s e a senha é digitada. Repetido depois de regravar o firmware final (commit `11740f6`, com `pend`, `/log` e IP fixo opcional): funcionou.
- **Pinos:** SCK 7 (era 15), WS 16, SD 5, relé IN 17, LED 48. `AGUDOS_MIN` 25 (palma 31–56, mesa 10–18, porta 0–12).
- **Relé (módulo Songle SRD-05VDC, 3 pinos, active-low):** o VCC fica no **3V3**, não no 5V. Com 5 V no VCC o IN fica preso em ~3,8 V pelo diodo de proteção da ESP32 e o relé fecha de leve o tempo todo (travou o botão de ligar do PC). Fecha = `OUTPUT` LOW; solto = `INPUT_PULLUP`. Fios do relé em NO + COM (nunca NC). Solução limpa, se o 3V3 falhar: diodo 1N4148 (ânodo no IN, cátodo no GPIO17) com o VCC no 5V.
- **Serial pelo PC:** abrir a porta com DTR ligado pode derrubar a placa para o modo de gravação (COM10). Se acontecer, aperte RST uma vez. Para ler o `log` sem derrubar, não abra a serial antes de testar.
- **Pegadinha de gravação:** em modo TinyUSB a placa não reinicia sozinha para o upload; segure BOOT, aperte RST, solte BOOT, grave e aperte RST de novo.

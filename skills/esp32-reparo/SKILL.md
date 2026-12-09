---
name: esp32-reparo
description: Diagnostica e conserta ESP32-S3/Arduino que parou de funcionar ou cujo componente quebrou: microfone INMP441 sem sinal, palmas que não disparam, placa que não responde no Wi-Fi nem na porta COM, upload que falha, senha que não digita, relé que não aciona. Use sempre que o dono disser que a placa, o microfone ou o firmware quebrou de novo, que "parou de funcionar", ou pedir para testar uma peça antes de soldar, mesmo sem citar a skill.
---

# esp32-reparo

Placa quebrada tem pouca causa e muita aparência. Separe **hardware**, **firmware** e **rede** com um teste por vez, do mais barato ao mais caro, e só então mexa em código.

## Ordem

1. **Leia o estado:** `HANDOFF-estado-atual.md` e `docs/handoffs/HANDOFF-pc-ligar.md` (o que já foi testado em hardware).
2. **Ache o sintoma em `references/sintomas.md`** e rode só o teste da linha. Não regrave o firmware de produção para "ver se melhora".
3. **Microfone sem solda:** use `firmware/mic_teste/mic_teste.ino`. Ele lê os dois canais, acusa tudo zero, ruído aleatório, travado, L/R errado e espera a palma (LED verde + `SOM OK`). Monte com `esp32-montagem` (`circuits/mic-teste.json`).
4. **Compile antes de entregar** (o CLI vem no Arduino IDE; não está no PATH):
   ```
   & "$env:LOCALAPPDATA\Programs\Arduino IDE\resources\app\lib\backend\resources\arduino-cli.exe" compile --fqbn esp32:esp32:esp32s3 firmware/<sketch>
   ```
5. **Volte ao estado bom:** terminado o teste, regrave `firmware/palmas_esp32` (versão do git). A senha na NVS sobrevive à regravação normal; só "apagar flash inteira" a perde.
6. **Registre:** causa e prova no handoff da frente; erro novo vira linha em `references/sintomas.md`.

## Regras de segurança

- Gravar sketch de teste para o Palmas e o `/ligar`/palmas param; avise antes.
- Nunca imprima a senha, o token nem `segredos.h`; `senha?` só diz se existe.
- Alimentação do módulo: 3V3 para INMP441. 5 V o queima.
- Escrita remota ou na e5 fora do que o AGENTS.md permite: relate e espere.

Par: `esp32-montagem` (mostra a ligação em animação).

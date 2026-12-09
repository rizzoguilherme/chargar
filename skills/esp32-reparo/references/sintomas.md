# Sintomas do ESP32-S3 (Palmas) e primeiro teste

Pinos do Palmas: SCK 7, WS 16, SD 5, relé IN 17, LED 48. Fonte: `firmware/palmas_esp32/palmas_esp32.ino`.

| Sintoma | Causa provável | Teste mais barato | Conserto |
|---|---|---|---|
| `mic_teste` diz "SEM DADO (tudo zero)" | SD, SCK ou WS solto; VDD sem 3V3 | multímetro: 3,3 V entre VDD e GND do módulo; refaça o contato | refazer fio; se persistir, módulo morto |
| "RUIDO ALEATORIO" parado | SD solto captando lixo | apertar o fio do SD | solda ou fio melhor |
| "TRAVADO (sem ruido proprio)" | módulo morto ou SD preso em nível | trocar por outro INMP441 | trocar o módulo |
| "vivo (canal D)" | L/R no 3V3 ou solto | olhar o fio L/R | L/R ao GND (firmware v6 lê o esquerdo) |
| Vivo, mas não chega a SOM OK | contato intermitente ou palma longe | bater palma a 20 cm do furo | firmar fios; só então calibrar `LIMIAR` em `palmas_esp32` |
| Palmas não disparam, mic_teste OK | calibração (`LIMIAR`, `AGUDOS_MIN`) | ler as linhas `som: pico=...` do Palmas e ver qual regra rejeita | ajustar a constante rejeitada |
| Upload falha, "porta ocupada" (COM) | outro programa segura a porta | fechar Serial Monitor/IDE antigo | tentar a porta nativa (COM10/11) |
| Não responde `/estado` no Wi-Fi | PC sem IP da LAN, ou placa sem Wi-Fi | `ping` no roteador e na placa; ler o Serial | renovar DHCP no PC; reserva de IP no roteador |
| `/ligar` pulsa mas senha não digita | espera curta, PC já logado, senha não cadastrada | Serial: `senha?`, linha `senha digitada` | `SENHA_ESPERA_MS` (25 s), recadastrar com `senha <texto>` |
| Placa some do USB ao ligar relé | brownout pela queda de tensão | trocar cabo/carregador | alimentar pelo carregador de parede |

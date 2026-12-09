---
name: esp32-montagem
description: Gera um guia visual animado (HTML com fios que se desenham passo a passo, sinal correndo, lista de peças e alertas) de como montar um circuito com ESP32-S3, Arduino ou componente eletrônico. Use sempre que o dono pedir para ligar, montar, soldar ou testar microfone INMP441, relé, LED, sensor ou qualquer módulo em placa ESP32/Arduino, ou disser "como ligo", "me mostra a montagem", "o que preciso comprar/ter", mesmo sem citar imagem ou diagrama.
---

# esp32-montagem

O dono entende melhor vendo o fio entrar do que lendo tabela de pinos. Esta skill transforma um circuito em JSON numa página animada, e o JSON sai do firmware real, não da memória.

## Fluxo

1. **Pinagem vem do código.** Leia as constantes do `.ino` (`PIN_*`) em `firmware/` e o datasheet do módulo (Context7 para a API da placa/biblioteca; Exa ou Firecrawl para datasheet e fórum). Pino que você não conseguiu confirmar entra no JSON com o texto "confirmar", nunca inventado.
2. **Copie `circuits/mic-teste.json`** como modelo e ajuste. Campos: `titulo`, `sub`, `alertas[]`, `partes[]` (`id`, `nome`, `tipo`, `pinos[]`), `fios[]` (`de`/`para` no formato `parte.pino`, `cor` = vermelho, preto, cinza, azul, verde, amarelo ou laranja, `rotulo`, `vel`; `lp` e `ldy` afastam rótulo sobreposto, `k` muda a curva), `passos[]` (`titulo`, `texto`, `fios[]` com os índices que o passo desenha; `ondas` e `led` ligam o som e o LED no passo final), `lista[]` (`item`, `qtd`, `nota`), `leituras[]` (`saida`, `significa`, `faca`).
   - `tipo: "esp32s3-devkitc1"` desenha a placa real com os 44 pinos (ids `3V3`, `G5`, `G15`, `GND`, `5V`, `TX`...; `pinos` vazio). `tipo: "mic-redondo"` desenha o disco com os furos na ordem de `pinos`. Sem `tipo`, sai uma caixa genérica com pinos.
   - Peça nova que o dono precise ver como é na vida real: escreva uma função `desenhar...` no `assets/template.html` com as medidas do datasheet (7 px por mm) e registre a lista de pinos em `ESP_PINOS` ou equivalente no `scripts/montar_visual.py`.
   - A página segue o tema Terrazzo do Hallmark (cores dos objetos como tokens `--obj-*` e `--fio-*`). Depois de mexer no template, rode `node ~/.claude/skills/hallmark/scripts/sloplint.mjs <html> --scope app --genre modern-minimal`.
3. **Gere e abra:**
   ```
   python skills/esp32-montagem/scripts/montar_visual.py <circuito.json> var/esp32/<nome>.html
   ```
   O script recusa pino inexistente e fio que nenhum passo desenha. `var/` fica fora do git. Entregue ao dono com `SendUserFile` (`display: render`).
4. **Confira renderizado** (painel do navegador): chame `mostrar(n)` no último passo e olhe se rótulos não se sobrepõem.

## Conteúdo que não pode faltar no JSON

- Alerta de tensão (3V3 vs 5 V) sempre que o módulo for 3,3 V.
- Alerta do que a regravação apaga ou para (o Palmas deixa de ligar o PC enquanto outro sketch estiver na placa).
- Passo "sem solda" quando o dono quiser testar antes de soldar: encaixe por fricção de pino inclinado ou jumper com fita; contato ruim imita módulo morto.
- Lista do que precisa ter, em ordem de uso.

## Limites

- Só desenha ligação ponto a ponto, duas ou mais peças em colunas; não substitui esquema elétrico nem calcula corrente.
- Relé e ligação ao botão do PC: confirme com o dono como está ligado antes de desenhar; não há circuito pronto no repositório.

Par: `esp32-reparo` (quando o circuito já montado falha).

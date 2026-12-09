// Playwright MCP browser_run_code_unsafe: função com página local servida na porta 18766.
async (page) => {
  const context = await page.context().browser().newContext();
  try {
    await context.addInitScript(() => {
      window.decisoesTeste = [];
      window.WebSocket = class {
        static OPEN = 1;
        readyState = 1;
        constructor() {
          window.socketTeste = this;
          queueMicrotask(() => this.onopen());
        }
        send(payload) {
          const message = JSON.parse(payload);
          if (message.type === 'auth') {
            this.onmessage({data: JSON.stringify({type: 'ready'})});
          }
          if (message.type === 'decision') window.decisoesTeste.push(message);
        }
      };
    });
    const browserPage = await context.newPage();
    const resultados = [];
    for (const [width, height] of [[420, 720], [375, 720], [420, 520]]) {
      await browserPage.setViewportSize({width, height});
      await browserPage.goto('http://127.0.0.1:18766/janela_client.html');
      await browserPage.locator('#token-campo').fill('chave-sintetica-layout');
      await browserPage.locator('#entrar').click();
      for (const long of [false, true]) {
        await browserPage.evaluate((long) => {
          const deliver = (message) => window.socketTeste.onmessage({data: JSON.stringify(message)});
          for (const text of ['Testando', 'Às ordens, senhor. Em que posso ser útil?', 'Abra o YouTube', 'Comando enviado, senhor! Por favor, confirme a ação no cartão para que eu possa abrir o YouTube.']) {
            deliver({type: 'error', text});
          }
          const text = 'O assistente quer gravar — PC: abrir na tela\n(pasta, arquivo ou site) (casa.pc_abrir):\n{\n  "alvo": "app:youtube"\n}\n\nToque em Confirmar/Recusar ou reaja 👍/👎.\nO pedido vale por 5 minutos.';
          deliver({type: 'card', card: long ? 8 : 7, text: long ? text.repeat(12) : text});
        }, long);
        const geometry = await browserPage.evaluate(() => {
          const button = document.querySelector('#confirmar');
          const b = button.getBoundingClientRect();
          const c = document.querySelector('#cartao').getBoundingClientRect();
          const h = document.querySelector('#historico').getBoundingClientRect();
          return {
            hit: document.elementFromPoint(b.x + b.width / 2, b.y + b.height / 2)?.id,
            contained: b.bottom <= c.bottom,
            separated: c.bottom <= h.top + 1,
            horizontal: document.documentElement.scrollWidth <= innerWidth,
          };
        });
        if (geometry.hit !== 'confirmar' || !geometry.contained || !geometry.separated || !geometry.horizontal) {
          throw new Error(JSON.stringify({width, height, long, geometry}));
        }
        await browserPage.locator('#confirmar').click({timeout: 1500});
        const decision = await browserPage.evaluate(() => window.decisoesTeste.at(-1));
        if (decision?.card !== (long ? 8 : 7) || decision.confirm !== true) throw new Error('Decisão ausente');
        await browserPage.evaluate((card) => window.socketTeste.onmessage({
          data: JSON.stringify({type: 'decided', card, result: 'Confirmado sintético'}),
        }), long ? 8 : 7);
        if (!await browserPage.locator('#cartao').isHidden()) throw new Error('Cartão não fechou');
        resultados.push({width, height, long, decision});
      }
    }
    return resultados;
  } finally {
    await context.close();
  }
}

# F4 — Vídeo do Instagram (Reels públicos): ganchos, ideia central, ferramentas usadas

Autor: Sondador · Data: 04/11/2026 · Escopo: pesquisa e testes descartáveis; nada instalado no `.venv` do projeto nem no Python global; nenhum código do projeto alterado.
Legenda: **[F]** fato verificado (fonte ou comando rodado) · **[P]** palpite ou inferência.

## Ambiente dos testes
- yt-dlp **2026.10.26** (última da PyPI em 04/11/2026: `pip index versions yt-dlp`), instalado num **venv temporário** em `%TEMP%` (Python 3.11.9), fora do repositório. Sem `ffmpeg` nem `yt-dlp` no PATH do PC.
- `.venv` do projeto: Python 3.11.9, **PyAV 18.1.0** (`av`), sem Pillow. Só importei o `av`; não instalei nada.
- Reel de teste: público, de uma conta de astronauta da NASA em colaboração com @nasa (254 mil curtidas, 2,7 mil comentários), 58 s. Sem login, sem cookies, sem `--cookies-from-browser`.

## (a) Já existe pronto? Avaliação antes de construir

| Opção | O que é | Processamento | Veredito |
|---|---|---|---|
| MCPs hospedados: TranscriptMagic, ReelScribe, Shortform Kit, TransClipper | Recebem a URL do Reel e devolvem transcrição/metadados | Na nuvem do serviço; a URL e o interesse do operador saem da máquina | **Descartar**: terceiro no caminho, só transcrição (sem quadros), preço por crédito (TranscriptMagic: 3 grátis/mês, depois a partir de US$ 9/mês; ReelScribe: 25 créditos grátis) |
| `guimatheus92/mcp-video-analyzer` v0.11.0 (13/10/2026, MIT, 110 estrelas) | MCP em Node 22.12+ que junta transcrição, quadros (caminhos de arquivo), metadados e OCR; Instagram via yt-dlp | Local, mas usa `ffmpeg-static`, yt-dlp e Chrome; se `OPENAI_API_KEY` existir, **o áudio vai à OpenAI** | **Não adotar**: pacote npm de um só autor rodando no PC, duplica o Whisper do projeto, devolve caminhos (a visão do Gemma exige código nosso de qualquer forma). Serve de referência |
| `bradautomates/claude-video` (skill `/watch`) e `maryfellowes/video-watch-mcp` | Skill/MCP que orquestra yt-dlp + ffmpeg + Whisper | Local, mas exigem `ffmpeg` e (o primeiro) Whisper por API opcional | **Não adotar**: exigem ffmpeg, que o PC não tem, e foram feitos para Claude como visão, não para Gemma+ASR locais |
| Skills de "reel analyzer" (ootto.ai, mcpmarket) | Só instruções (SKILL.md) sobre como analisar gancho e estrutura | Nenhum: pedem o vídeo ou a transcrição ao usuário | **Aproveitar a ideia do roteiro** (gancho 0–3 s, batidas, ferramentas), sem dependência |

Fontes: busca em 04/11/2026; README e páginas citadas em https://github.com/guimatheus92/mcp-video-analyzer, https://github.com/bradautomates/claude-video, https://github.com/maryfellowes/video-watch-mcp, https://transcriptmagic.com/instagram-transcript-mcp/, https://www.ootto.ai/blog/30-claude-skills-for-instagram. **[F]** Li só descrições e READMEs; não executei nenhum deles. **[P]** Não achei plugin/skill/MCP que una baixar + transcrever + descrever quadros 100% local com Whisper e Gemma do projeto; pode existir fora da busca.

## (b) Baixar um Reel público hoje

### Resultado do teste (yt-dlp 2026.10.26, sem login)
- **[F]** Um post de foto da NASA respondeu "There is no video in this post" (a página foi alcançada sem login).
- **[F]** Reel: `-F` listou 12 formatos (um áudio `m4a` de 80 kbps, três `mp4` sem informação e oito `mp4` DASH só de vídeo, VP9, de 716x1272 e 892x1584).
- **[F]** Metadados: 2 de 3 chamadas funcionaram (`-F` e `--dump-single-json`); **a primeira (`--print`) falhou** com "Instagram sent an empty media response… use --cookies". Repetida, passou. O JSON trouxe uploader, curtidas, comentários e legenda, mas **`duration`, `width` e `height` vieram `None`** (a duração real, 58,058 s, só saiu do PyAV).
- **[F]** Download: `-f "dash-…a,dash-…v"` (áudio + vídeo de 197 kbps) **em 3 s**: m4a 569 KiB, mp4 1,36 MiB. Sem `ffmpeg` o yt-dlp **não consegue juntar** os dois; basta baixar separados (é o que o pipeline precisa). Os três `mp4` "unknown" (possivelmente progressivos) não foram testados.
- **[F]** Limpeza: ver "O que apaguei" no fim.

### Contexto e limites
- **[F]** Guias contam que quase tudo exige cookies: https://ytdlp.org/guides/yt-dlp-for-instagram ("why you need browser cookies for almost everything"); a mensagem "rate-limit reached or login required" junta três situações (post indisponível, limite do IP, sessão exigida): https://saveapi.org/en/guides/yt-dlp-instagram/; issues https://github.com/yt-dlp/yt-dlp/issues/11151 e https://github.com/yt-dlp/yt-dlp/issues/11166. **Meu teste contradiz isso para um Reel público, hoje, neste IP.** **[P]** Depende de IP, horário e do conteúdo; contar com falhas intermitentes (1 em 3 chamadas falhou).
- **[F] Termos de uso do Instagram** (https://help.instagram.com/581066165581870, lido em 04/11/2026): proíbem "accessing or collecting information in an automated way without our express permission, regardless of whether such automated access or collection is undertaken while logged-in". Os termos da Meta (https://m.facebook.com/terms/) dizem o mesmo: "You may not access or collect data from our Products using automated means (without our prior permission)". **Baixar com yt-dlp viola os termos, com ou sem login.** Consequência plausível **[P]**: bloqueio do IP; sem login do operador, não há conta a banir. O risco jurídico/contratual é do operador (mesma lógica da exceção de 03/11 para assinaturas).
- **[P]** Sem login: sem risco para a conta do operador. Manter assim (regra do plano).

## (c) Pipeline local mínimo: PyAV extrai áudio e quadros, sem ffmpeg

Testado com os arquivos baixados, no `.venv` do projeto (`python -I`):
- **[F] Áudio:** `av.open` decodifica o m4a: 58,0 s em **0,04 s**. O `asr_server.py` aceita até 10 MB e 300 s e decodifica com a mesma API (`av.open(BytesIO)`), então o m4a baixado vai direto, sem converter. **Não chamei o ASR** (o token dele fica fora do `.env/` e as chaves não podem ser lidas); tempo de transcrição **não medido**.
- **[F] Quadros:** o VP9 decodifica no PyAV; 6 quadros em intervalos iguais, redimensionados para 512 px de largura e gravados em JPEG, em **0,31 s**; cada JPEG tem 38–41 KB (assinatura `ffd8ff` conferida).
- **[F] Armadilhas do PyAV 18 (para quem implementar):** `time_base` do codec exige `fractions.Fraction`, não tupla; **reaproveitar o mesmo codificador `mjpeg` entre quadros dá `EINVAL`** (`avcodec_send_frame()` retornou 22): criar um codificador novo por quadro, com `qscale` e `pix_fmt="yuvj420p"`. Sem Pillow, `frame.to_image()` não existe.
- **[P]** Reels longos (acima de 300 s) são recusados pelo ASR atual; limitar a duração antes (por exemplo, 180 s).

Fluxo sugerido na ponte do PC (tarefa nova `video`): validar URL → yt-dlp (argv em lista, sem shell) em pasta temporária → PyAV (áudio e N quadros) → ASR do PC → Gemma visão → texto do resultado → apagar a pasta, inclusive em erro.

## (d) Modos A e B, com tokens medidos

### Medição dos quadros (Gemma local, `gemma-64k`, via API do PC)
- **[F]** 6 quadros de 512x906 + instrução curta: **1.314 tokens de entrada** (cerca de 205 por quadro, já descontado o texto), **255 de saída**, **51,5 s** de relógio. **[P]** parte desse tempo pode ser carga ou troca de modelo na GPU, não separei; a primeira chamada pode ser mais lenta que as seguintes. Resposta correta em português, descrevendo astronautas flutuando na ISS.

### Modo A: Claude (consulta, só texto) sintetiza transcrição + descrição dos quadros
- **[F]** Medido com as flags da ponte (`claude -p --restricted --tools "" --permission-mode dontAsk --strict-mcp-config --no-session-persistence --disable-slash-commands --output-format json --model sonnet --effort medium`, pedido por stdin em pasta vazia), com um texto de cerca de 250 tokens (legenda + quadros + tarefa): **2.420 tokens de contexto** (2 de entrada + 1.769 de cache criado + 649 de cache lido), **286 de saída**, US$ 0,0100 (preço de lista, Sonnet 5.5), 5 s. A resposta trouxe gancho, ideia central e equipamentos visíveis, sem inventar ferramentas.
- **[F]** Cuidado: sem `--restricted` e com a configuração normal do usuário, o mesmo "ok" custou **cerca de 21 mil tokens de contexto por turno** (medido na F3). Para o modo A, manter `--restricted` e `--tools ""`.

### Modo B: resumo curto pelo Gemma local
- **[F]** Parte dos quadros: já medida acima. **[P]** Parte do resumo (texto de ~700 tokens de entrada, ~250 de saída, mais barato e rápido que os quadros): estimativa, **não medida**. O Gemma "como sintetizador" tem ponto fraco documentado em referência entre documentos (0/9 em dois saltos, `AGENTS.md`), mas síntese de um único texto curto é outro caso; **[P]** deve bastar.

### Estimativa por uso (Reel de ~60 s, 6 quadros)
| | Gemma (local, grátis) | Claude (assinatura) | Total |
|---|---|---|---|
| Modo B | ~1,3 mil entrada + ~0,26 mil saída (quadros, **medido**) + ~0,7 mil + ~0,25 mil (resumo, **estimado**) = ~2,5 mil | 0 | **~2,5 mil, só local** |
| Modo A | ~1,3 mil + ~0,26 mil (quadros, **medido**) | ~2,4 mil contexto + ~0,3 mil saída (**medido**) | **~4,3 mil, dos quais ~2,7 mil na assinatura** |
| ASR | 0 token de LLM; tempo **não medido** | 0 | — |
Cada quadro a mais soma ~205 tokens de entrada. Teto sugerido: 8 quadros.

## Segurança (regras do plano aplicadas)
- **[F]** Vídeo, legenda, fala e texto na tela são **conteúdo não confiável e público**. A síntese roda **sem ferramentas** (Gemma por chamada direta de chat, sem `execute_code`; Claude com `--tools ""`) e o resultado volta como texto citado e marcado como fonte externa/pública. **[P]** Pela mesma lógica do `web_ler`, depois de um Reel a conversa não deve disparar escrita sem `CONFIRMO ESCRITA` explícito, e o texto do vídeo nunca entra em sessão com escrita (F3).
- **Entrada:** aceitar só `https://www.instagram.com/reel/<id>/` (e `/p/`, `/tv/` se quiser), sem redirecionamento, sem parâmetros; o yt-dlp aceita centenas de sites, então a lista de hosts tem de estar **antes** da chamada. **[P]** Usar `--no-config`, `--no-playlist`, `--max-filesize`, `--socket-timeout`, `--match-filters "duration<=180"` (as quatro últimas não testadas).
- **Mídia não confiável** passa por decodificador nativo (FFmpeg dentro do PyAV): **[P]** rodar o PyAV num subprocesso com tempo e memória limitados; atualizar o `av` quando houver CVE.
- **Privacidade:** nada privado vai ao Instagram (a URL é pública); os quadros só vão ao Gemma local; o modo A envia ao Claude apenas **texto derivado de conteúdo público**, nunca o arquivo. Apagar a pasta temporária ao fim (arquivo apagado após o uso, regra do plano).
- **Frequência:** limitar (por exemplo, 10 por hora) para não queimar o IP; um por vez.

## Recomendação
1. **Construir um pipeline pequeno e local**, não adotar nenhum dos prontos: yt-dlp (versão fixada, em venv próprio ou no `.venv`, a decidir) + PyAV + ASR do PC + Gemma visão. Três módulos curtos (`video_download`, `video_frames`, `video_resumo`) e uma tarefa `video` na ponte, como o plano já prevê.
2. **Modo B (Gemma) como padrão**, gratuito e sem tocar a assinatura; **modo A só sob pedido** (por exemplo `/reel claude <url>`), com o limite de uso da F2.
3. Roteiro de análise inspirado nas skills de reel analyzer: gancho (0–3 s), ideia central, ferramentas/equipamentos citados **só quando aparecerem em fala, legenda ou texto na tela** (o teste com NASA mostrou que o modelo não deve inventar), para quem serve.
4. Registrar na documentação o conflito com os termos do Instagram e a política de falha ("não consegui baixar este Reel"), em vez de insistir ou pedir cookies.

## Riscos
- **Termos do Instagram** (acima) e bloqueio de IP; falha intermitente já vista (1 em 3).
- **Fragilidade do extrator:** o Instagram muda e o yt-dlp quebra com frequência (issues citadas); exige atualizar a versão fixada de vez em quando.
- **Dependência nova** (`yt-dlp`): precisa de justificativa no PR (`AGENTS.md`); código baixado de terceiro roda no PC.
- **Injeção de prompt** por legenda, fala ou texto na tela; **mídia malformada** no decodificador.
- **Custo de GPU:** 51 s para os quadros pode bloquear o Gemma local (uma requisição por vez) e atrasar o chat.
- **Direitos autorais:** analisar e resumir sem guardar nem redistribuir o vídeo.

## O que exige ação do operador
- Aceitar o risco contratual de baixar Reels automaticamente apesar dos termos do Instagram (sem login, apenas público).
- Aprovar a dependência `yt-dlp` e onde instalá-la (`.venv` do projeto ou venv separado).
- Decidir se o modo A (assinatura do Claude) fica ligado e com qual teto.
- Definir os limites: duração máxima (sugestão 180 s), quadros (sugestão 6–8) e quantidade por hora (sugestão 10).
- Reiniciar a ponte do PC depois do deploy (administrador, um clique), como nas outras frentes.
- Não é preciso ffmpeg nem login no Instagram.

## O que apaguei
- Os dois arquivos do Reel (m4a e mp4), os 12 JPEGs de teste e o venv temporário do yt-dlp estavam em `%TEMP%` (pastas `sondador-*`). A remoção está descrita na mensagem de fechamento; qualquer resto está só nesses diretórios, fora do repositório.

## Fontes
- yt-dlp 2026.10.26 (PyPI) e comandos rodados em 04/11/2026: `yt-dlp -F`, `--dump-single-json`, `-f`; `.venv/Scripts/python.exe -I` com `av` 18.1.0; chamada ao Gemma local e ao `claude -p` conforme descrito.
- https://help.instagram.com/581066165581870 · https://m.facebook.com/terms/ · https://ytdlp.org/guides/yt-dlp-for-instagram · https://saveapi.org/en/guides/yt-dlp-instagram/ · https://github.com/yt-dlp/yt-dlp/issues/11151 · https://github.com/yt-dlp/yt-dlp/issues/11166
- Ferramentas prontas: links na tabela (a).
- `central_ia/asr_server.py` (limites de 10 MB e 300 s) e `AGENTS.md` (regras de privacidade e ponte).

## Ficou de fora
- ASR (Whisper) não exercitado; tempo de transcrição desconhecido.
- Resumo do modo B não medido; só estimado.
- Formatos progressivos `mp4` do yt-dlp e as flags de limite (`--max-filesize`, `--match-filters`) não testados.
- Só um Reel testado, num único horário e IP; sem teste de carga nem de bloqueio.

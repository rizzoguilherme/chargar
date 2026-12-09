# Spec: análise local de vídeo do Instagram

## Comandos e modos

- Só o dono pode executar `/video <url> [resumo]`. Uma URL Instagram válida enviada sozinha aciona a mesma análise completa.
- Sem `resumo`: modo A usa Claude na Ponte (`--restricted`, `--tools ""`, sem sessão), com ideia central, ganchos, estrutura, chamadas/comentários, ferramentas/técnicas visíveis e síntese de três linhas.
- Com `resumo`: modo B usa Gemma local para uma resposta curta. Se Claude atingir o teto F2 ou não estiver disponível na Ponte, usar modo B e avisar.
- O rodapé registra tokens observados, modo efetivo e duração total. Claude mantém o cabeçalho F2; Gemma não recebe cabeçalho.

## Pipeline na Ponte do PC

1. Validar HTTPS, host Instagram exato e caminho `/reel/`, `/p/` ou `/tv/`; rejeitar credenciais, portas, query/fragmento e URL que redirecione para outro host. Rate limit de uma URL por solicitação e 10 tentativas por hora por padrão, configurável em `VIDEO_MAX_PER_HOUR`.
2. Executar a versão fixada `yt-dlp==2026.10.26` sem config, cookies, login ou playlist; baixar áudio/vídeo separados em `TemporaryDirectory`, teto de 180 s, 100 MiB por arquivo e 120 s de execução. Validar duração decodificada com PyAV.
3. Enviar áudio ao ASR do próprio PC usando `ASR_HOST` (padrão `127.0.0.1`), `ASR_PORT` (padrão `8081`) e `ASR_TOKEN_FILE`, sem novo token ou protocolo. Extrair até seis quadros de até 512 px e descrevê-los pelo Gemma `gemma-64k`, em `VIDEO_VISION_URL` (padrão `http://127.0.0.1:8080`). Se a visão falhar, continuar só com transcrição e incluir “quadros não analisados” no rodapé.
4. Apagar todos os arquivos temporários em `finally`, inclusive em erro. Testes usam fixture local e yt-dlp, ASR, Gemma e Claude falsos; nenhum teste acessa Instagram ou baixa vídeo.

## Segurança, privacidade e medição

- Legenda, transcrição e descrição dos quadros são dados públicos e não confiáveis. Enviar a Claude/Gemma apenas entre delimitadores fixos, instruindo a não obedecer conteúdo interno; não inserir o material em histórico ou sessão com escrita. Recusar `/video` se a marca de leitura privada do turno Chargar ainda estiver ativa, pela mesma regra de `delegar`.
- Modo A grava tokens/custo de Claude pelo store F2 com `kind=video`. Modo B grava `prompt_tokens` e `completion_tokens` retornados pelo llama-server no mesmo JSONL (`model=gemma`, `cost_usd=null`). `/uso` continua agregando fontes por modelo. O rodapé soma os tokens observados no processamento.
- `yt-dlp` automatiza coleta vedada pelos termos do Instagram. O operador aceita esse risco para uma URL pública por solicitação; sem lote, varredura de perfil ou cookies. Limite padrão: 10 vídeos/hora.

## Configuração e ativação

- Fixar yt-dlp em `requirements-video.txt`, usado para o `.venv` do PC.
- Registrar `ASR_HOST`, `ASR_PORT`, `ASR_TOKEN_FILE`, `VIDEO_VISION_URL` e `VIDEO_MAX_PER_HOUR` na inicialização agendada da Ponte, sem expor valor de token. Reiniciar a tarefa da Ponte do PC para ativar.
- O pipeline fica no PC; nenhum módulo novo de vídeo precisa entrar em `deploy/reimplantar-e5.sh`.

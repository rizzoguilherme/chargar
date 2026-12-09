#!/data/data/com.termux/files/usr/bin/bash
# Script para o Termux no tablet Android de casa:
# Captura comando de voz ("Ok, Google" / atalho Termux:Widget), envia ao Chargar na e5
# via Tailscale (POST /voz), exibe no terminal e fala a resposta em voz alta no tablet.
set -euo pipefail

E5_HOST="${CHARGAR_VOICE_HOST:-}"
VOICE_PORT="${CHARGAR_VOICE_PORT:-8085}"
TOKEN_FILE="${CHARGAR_VOICE_TOKEN_FILE:-$HOME/.chargar_voz_token}"

if [ -z "$E5_HOST" ] && [ -f "$HOME/.chargar_e5_ip" ]; then
  E5_HOST=$(tr -d ' \r\n' < "$HOME/.chargar_e5_ip")
fi

if [ -z "$E5_HOST" ] || [ ! -f "$TOKEN_FILE" ]; then
  echo "Erro: Configuração do Chargar ausente no tablet." >&2
  exit 1
fi

TEXTO="${1:-}"
if [ -z "$TEXTO" ]; then
  TEXTO=$(timeout 12 termux-speech-to-text 2>/dev/null || true)
fi
if [ -z "$TEXTO" ]; then
  echo "Uso: chargar-voz \"sua pergunta\" (ou instale o app Android Termux:API para usar o microfone)." >&2
  exit 0
fi

echo "Você: $TEXTO"
TOKEN=$(tr -d ' \r\n' < "$TOKEN_FILE")
PAYLOAD=$(jq -nc --arg t "$TEXTO" '{text: $t}')

RESPOSTA=$(curl -sS --max-time 60 -X POST "http://${E5_HOST}:${VOICE_PORT}/voz" \
  -H "Authorization: Bearer ${TOKEN}" \
  -H "Content-Type: application/json" \
  -d "$PAYLOAD" | jq -r '.reply // "Não consegui falar com o Chargar."' || echo "Falha de conexão com a e5.")

echo "Chargar: $RESPOSTA"

if command -v espeak >/dev/null 2>&1 && command -v play-audio >/dev/null 2>&1; then
  espeak -v pt-br "$RESPOSTA" --stdout 2>/dev/null | play-audio - 2>/dev/null || true
else
  timeout 8 termux-tts-speak -l pt-BR "$RESPOSTA" 2>/dev/null || true
fi

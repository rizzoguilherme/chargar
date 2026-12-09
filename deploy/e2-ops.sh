#!/bin/bash
# Comando forçado da chave do Chargar na e2 (authorized_keys: command=...). Só estas operações,
# sem argumentos livres: o texto pedido é comparado inteiro, nunca interpolado em comando.
set -u
case "${SSH_ORIGINAL_COMMAND:-}" in
  status)
    systemctl is-active central-ia-gru-worker
    ;;
  logs)
    journalctl -u central-ia-gru-worker -n 100 --no-pager
    ;;
  memoria)
    free -m
    ;;
  restart)
    sudo systemctl restart central-ia-gru-worker
    sleep 2
    systemctl is-active central-ia-gru-worker
    ;;
  *)
    echo "comando nao permitido: use status, logs, memoria ou restart" >&2
    exit 2
    ;;
esac

# Implantação (e5, e2, systemd)

Units systemd (`central-ia-*.service`), `reimplantar-e5.sh` (copia lista fixa de módulos e reinicia só o Chargar), `chargar-e5.sh`, `e2-ops.sh`, `redis/` (`docker-compose.yml` do cache local) e exemplos de configuração (`*.example.json`).

**"e5" é o nome do papel** (servidor do Chargar, nos scripts, units e `IP-E5`), não do provedor: desde 21/11/2026 é a VM `vm-servidor` no GCP; a e5 da Oracle está parada.

Armadilhas: módulo novo entra na lista do `reimplantar-e5.sh`; `central-ia-mcp-web`, `-mcp-notion` e `-mcp-tesouraria` (`:8716`) reiniciam à mão. O `IP-E5` vem de `.env/hosts-tailscale.txt` (agora a VM do GCP; ver `docs/handoffs/HANDOFF-migracao-gcp.md`). Laboratório de VMs: `lab/`.

---
Mudou, criou ou moveu arquivo aqui? Atualize este `context.md` no mesmo commit.

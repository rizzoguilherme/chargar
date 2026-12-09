---
name: secure-coding
description: Use ao escrever ou alterar código que lê entradas externas, usa segredos, banco de dados, arquivos, rede ou comandos do sistema. Checklist de segurança.
---

# Secure coding

Antes de entregar, confirme cada item e corrija o que falhar.

1. **Segredos:** nada de chave, token ou senha no código, testes, logs ou exemplos. Use variável de ambiente.
2. **Entrada externa:** valide tipo, tamanho e formato antes de usar (arquivos, JSON, formulários, argumentos).
3. **Injeção:** sem `eval`/`exec`; sem `shell=True`; consultas SQL parametrizadas; caminhos de arquivo normalizados e restritos a uma pasta base.
4. **Dados pessoais:** CPF, CNPJ, nomes e e-mails fora de logs e mensagens de erro.
5. **Dependências:** só pacotes necessários, versão fixada, de fonte confiável.
6. **Erros:** exceções específicas, sem engolir erro (`except: pass`) e sem expor detalhes internos ao usuário.
7. **Verificação:** rode `ruff check` e `pre-commit run --all-files` (Ruff e Gitleaks; o Semgrep roda no CI).

Na dúvida, pare e pergunte antes de continuar.

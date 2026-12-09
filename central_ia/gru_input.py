"""Leitura da mensagem do operador, de arquivo ou entrada padrão, com limite de tamanho."""

from typing import TextIO

# Limite máximo de bytes que pode ser lido de uma mensagem
LIMIT_BYTES: int = 32768


def read_message(path: str | None, stdin: TextIO) -> str:
    """
    Lê uma mensagem de um arquivo UTF‑8 ou da entrada padrão.

    * Se ``path`` for ``None`` a função lê todo o conteúdo de ``stdin``.
      Caso contrário, abre ``path`` em modo binário apenas para a leitura
      dos primeiros ``LIMIT_BYTES + 1`` bytes, permitindo detectar
      excesso sem carregar todo o arquivo na memória.

    Parâmetros
    ----------
    path: str | None
        Caminho para o arquivo que contém a mensagem, ou ``None`` para
        ler da entrada padrão.
    stdin: TextIO
        Stream de texto que representa a entrada padrão.

    Retorna
    -------
    str
        O texto da mensagem exatamente como foi lido.  O conteúdo não
        é processado ou limpo de bordas.

    Levanta
    -------
    ValueError
        - Se a mensagem for vazia ou consistir apenas de espaços em
          branco.
        - Se exceder o limite de ``32768`` bytes.
        - Se o arquivo não puder ser encontrado ou não for UTF‑8
          válido.
        As mensagens de erro são curtas, em português e não contêm
        detalhes sensíveis do conteúdo ou do caminho.

    Observações
    ------------
    Todos os erros são levantados com ``raise ValueError(...) from None``
    para evitar propagação de rastreamentos de exceção que possam
    vaziar informações sensíveis.
    """
    # ------------------------ Leitura de stdin -------------------------
    if path is None:
        # Lê a entrada inteira de stdin, permitindo que o usuário decida
        # se essa input é aceitável ou não.
        text = stdin.read(LIMIT_BYTES + 1)
        try:
            encoded = text.encode("utf-8")
        except UnicodeEncodeError:
            # Caso haja caracteres não codificáveis em UTF-8 (o que é
            # improvável para TextIO, mas mantido para completude).
            raise ValueError("Mensagem inválida em UTF‑8.") from None

        if len(encoded) > LIMIT_BYTES:
            raise ValueError("Limite de 32768 bytes excedido.") from None

    # ------------------------ Leitura de arquivo ----------------------
    else:
        try:
            with open(path, "rb") as f:
                data = f.read(LIMIT_BYTES + 1)  # ler no máximo 1 byte extra
        except (FileNotFoundError, IsADirectoryError, PermissionError):
            raise ValueError("Arquivo não encontrado ou inválido.") from None

        if len(data) > LIMIT_BYTES:
            raise ValueError("Limite de 32768 bytes excedido.") from None

        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            raise ValueError("Arquivo não encontrado ou inválido.") from None

    # ------------------------ Validação de conteúdo -------------------
    if not text.strip():
        raise ValueError("Mensagem vazia ou apenas espaços em branco.") from None

    return text

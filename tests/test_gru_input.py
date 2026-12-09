"""Leitura da mensagem de arquivo ou entrada padrão, com limites e sem vazar conteúdo."""

import io
import tempfile
import unittest
from pathlib import Path

from central_ia.gru_input import read_message

LIMIT = 32768


class _BoundedStream(io.StringIO):
    """Falha se alguém ler a entrada inteira em vez de um trecho limitado."""

    def read(self, size: int | None = -1) -> str:
        if size is None or not 0 <= size <= LIMIT + 1:
            raise AssertionError("leitura sem limite")
        return super().read(size)


class ReadMessageTests(unittest.TestCase):
    def _file(self, data: bytes) -> str:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        path = Path(directory.name) / "mensagem.txt"
        path.write_bytes(data)
        return str(path)

    def test_sem_caminho_le_a_entrada_padrao(self):
        self.assertEqual(read_message(None, io.StringIO("olá\nmundo")), "olá\nmundo")

    def test_com_caminho_le_o_arquivo_em_utf8(self):
        path = self._file("Ação\nR$ 1,00".encode())
        self.assertEqual(read_message(path, io.StringIO("ignorada")), "Ação\nR$ 1,00")

    def test_vazio_ou_so_espacos_e_recusado(self):
        for text in ("", "  \n\t "):
            with self.assertRaises(ValueError):
                read_message(None, io.StringIO(text))

    def test_limite_de_32768_bytes_vale_para_stdin_e_arquivo(self):
        self.assertEqual(len(read_message(None, io.StringIO("a" * LIMIT))), LIMIT)
        self.assertEqual(len(read_message(self._file(b"a" * LIMIT), io.StringIO(""))), LIMIT)
        with self.assertRaises(ValueError):
            read_message(None, io.StringIO("a" * (LIMIT + 1)))
        with self.assertRaises(ValueError):
            read_message(self._file(b"a" * (LIMIT + 1)), io.StringIO(""))

    def test_stdin_e_lida_com_limite_de_memoria(self):
        with self.assertRaises(ValueError):
            read_message(None, _BoundedStream("a" * (LIMIT * 3)))
        self.assertEqual(read_message(None, _BoundedStream("ok")), "ok")

    def test_limite_conta_bytes_e_nao_caracteres(self):
        with self.assertRaises(ValueError):
            read_message(None, io.StringIO("ã" * (LIMIT // 2 + 1)))

    def test_arquivo_inexistente_ou_fora_de_utf8_e_recusado(self):
        with self.assertRaises(ValueError):
            read_message("/nao/existe/mensagem.txt", io.StringIO(""))
        with self.assertRaises(ValueError):
            read_message(self._file(b"\xff\xfe\x00"), io.StringIO(""))

    def test_erros_nao_vazam_conteudo_nem_caminho(self):
        marker = "SEGREDO123"
        cases = [
            lambda: read_message(None, io.StringIO(marker + "a" * LIMIT)),
            lambda: read_message("/pasta-markera-xyz/mensagem.txt", io.StringIO("")),
            lambda: read_message(self._file(marker.encode() + b"\xff"), io.StringIO("")),
        ]
        for call in cases:
            with self.assertRaises(ValueError) as caught:
                call()
            message = str(caught.exception)
            self.assertNotIn(marker, message)
            self.assertNotIn("pasta-markera-xyz", message)


if __name__ == "__main__":
    unittest.main()

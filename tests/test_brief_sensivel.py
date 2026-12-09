"""Brief com dado sensível: fica fora de test_brief.py, que vai ao executor local."""

import unittest

from central_ia.brief import check_brief
from tests.test_brief import make_brief


class BriefSensivelTest(unittest.TestCase):
    def test_dado_sensivel(self):
        cnpj = "12.345.678/0001-90"
        problems = check_brief(make_brief(contexto=f"## Contexto\nEmpresa {cnpj}\n\n"))
        self.assertTrue(any("dado sensível" in p for p in problems))
        self.assertFalse(any(cnpj in p for p in problems))


if __name__ == "__main__":
    unittest.main()

"""Mapeamento da solicitação preparada para os campos do formulário PagTesouro."""

import unittest

from central_ia.gru_form import FIELD_LABELS, to_form_fields


class GruFormTests(unittest.TestCase):
    def test_campos_usam_formato_do_formulario(self):
        prepared = {
            "company": "Empresa Exemplo",
            "cnpj": "00000000000000",
            "principal": "1234.50",
            "message_date": "2026-10-16",
            "competence": "10/2026",
            "due_date": "26/10/2026",
            "ug": "160777",
            "service": "033325",
        }
        fields = to_form_fields(prepared)
        self.assertEqual(tuple(fields), FIELD_LABELS)
        self.assertEqual(fields["Valor Principal"], "123450")
        self.assertEqual(fields["Competência"], "10/2026")
        self.assertEqual(fields["Vencimento"], "26/10/2026")


if __name__ == "__main__":
    unittest.main()

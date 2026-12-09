"""Chamada mínima ao executor local para ver qual modelo respondeu; sem dados sensíveis."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from central_ia.local_agent import LocalAgent  # noqa: E402

reply = LocalAgent().invoke("Responda apenas: OK", 120)
print("status =", reply.status, "| error_code =", reply.error_code)  # noqa: T201
print("modelo =", reply.model or "não informado")  # noqa: T201
print("resposta =", (reply.content or "")[:80])  # noqa: T201

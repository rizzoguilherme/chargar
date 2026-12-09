"""Protocolo do verificador: executar apenas no contêiner sem privilégios."""

import importlib.util
import json
import os
import sys


def main() -> int:
    """Retorna resultados observados; o host decide os critérios de aceitação."""
    if os.name != "posix" or os.getuid() != 65534:
        return 2
    cases = json.load(sys.stdin)
    spec = importlib.util.spec_from_file_location("candidate", "/task/transform.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    results = []
    for case in cases:
        value = bytes.fromhex(case["bytes"]) if isinstance(case, dict) else case
        try:
            result = module.normalize_spaces(value)
            results.append(
                {"value": result} if isinstance(result, str) else {"error": "invalid_type"}
            )
        except BaseException as error:
            results.append({"error": type(error).__name__})
    json.dump(results, sys.stdout, ensure_ascii=False)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

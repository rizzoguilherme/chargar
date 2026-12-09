"""Verificação externa do contêiner antes de iniciar qualquer código proposto."""

import json
import subprocess
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from central_ia.sandbox import DockerVerifier, SandboxError
from central_ia.workspace import Workspace

_SOURCE = "def normalize_spaces(text: str) -> str:\n    return ' '.join(text.split())\n"


def workspace(root):
    (root / "transform.py").write_text(_SOURCE, encoding="utf-8")
    return Workspace(root, ("transform.py",))


class DockerFake:
    def __init__(
        self,
        writable=False,
        cleanup_failed=False,
        env=None,
        create_timeout=False,
        remove_timeout=False,
    ):
        self.calls, self.mounts = [], []
        self.writable, self.cleanup_failed = writable, cleanup_failed
        self.env = env or []
        self.created = False
        self.create_timeout, self.remove_timeout = create_timeout, remove_timeout

    def __call__(self, command, cwd):
        def invoke(actual, **kwargs):
            self.calls.append(actual)
            code, output = 0, ""
            if actual[1] == "create":
                self.created = True
                if self.create_timeout:
                    raise subprocess.TimeoutExpired("docker", 1)
                self.mounts = [
                    actual[index + 1] for index, arg in enumerate(actual) if arg == "--mount"
                ]
                output = "a" * 64
            elif actual[1] == "inspect":
                output = json.dumps(
                    {
                        "Image": DockerVerifier.IMAGE,
                        "Config": {
                            "Env": self.env,
                            "User": "65534:65534",
                            "Entrypoint": ["python"],
                            "Cmd": ["-I", "-B", "/acceptance/invoke_transform.py"],
                        },
                        "HostConfig": {
                            "NetworkMode": "none",
                            "ReadonlyRootfs": True,
                            "Privileged": False,
                            "CapDrop": ["ALL"],
                            "PidsLimit": 32,
                            "Memory": 134217728,
                            "NanoCpus": 1000000000,
                            "SecurityOpt": ["no-new-privileges:true"],
                            "Devices": [],
                            "LogConfig": {"Type": "none"},
                        },
                        "Mounts": [
                            {
                                "Source": mount.split("source=", 1)[1].split(",", 1)[0],
                                "Destination": mount.split("target=", 1)[1].split(",", 1)[0],
                                "RW": self.writable,
                                "Type": "bind",
                            }
                            for mount in self.mounts
                        ],
                    }
                )
            elif actual[1] == "start":
                output = json.dumps(
                    [
                        {"value": ""},
                        {"value": ""},
                        {"value": "um dois três"},
                        {"value": "já normal"},
                    ]
                    + [{"error": "TypeError"}] * 4
                )
            elif actual[1] == "rm":
                if self.remove_timeout:
                    raise subprocess.TimeoutExpired("docker", 1)
                if self.cleanup_failed:
                    code = 1
                else:
                    self.created = False
            elif actual[1] == "ps":
                output = "a" * 64 if self.created else ""
            return subprocess.CompletedProcess(actual, code, output, "")

        return invoke


class SandboxTests(unittest.TestCase):
    def test_relatorio_forjado_nao_aprova_proposta_sem_funcao(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            fake = DockerFake()
            (root / "transform.py").write_text("import os\nprint('forged')\nos._exit(0)\n")
            verifier = DockerVerifier(
                Workspace(root, ("transform.py",)),
                root / "state",
                ("docker.exe",),
                process_factory=fake,
            )
            self.assertFalse(verifier())
            self.assertEqual(fake.calls, [])

    def test_create_ambiguo_reconcilia_por_nome_e_label(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            fake = DockerFake(create_timeout=True)
            verifier = DockerVerifier(
                workspace(root), root / "state", ("docker.exe",), process_factory=fake
            )
            with self.assertRaises(SandboxError):
                verifier()
            self.assertTrue(any(command[1] == "rm" for command in fake.calls))
            self.assertFalse(fake.created)

    def test_timeout_rm_preserva_identidade_e_bloqueia_nova_verificacao(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            fake = DockerFake(remove_timeout=True)
            verifier = DockerVerifier(
                workspace(root), root / "state", ("docker.exe",), process_factory=fake
            )
            with self.assertRaises(SandboxError):
                verifier()
            self.assertTrue(any(command[1] == "ps" for command in fake.calls))
            self.assertTrue(list((root / "state/pending").glob("*.json")))
            count = sum(command[1] == "create" for command in fake.calls)
            with self.assertRaises(SandboxError):
                verifier()
            self.assertEqual(sum(command[1] == "create" for command in fake.calls), count)

    def test_nome_tiktoken_nao_e_credencial_mas_custom_token_e(self):
        for env, allowed in [
            (["TIKTOKEN_CACHE_DIR=/cache"], True),
            (["CUSTOM_TOKEN=synthetic"], False),
        ]:
            with self.subTest(env=env), TemporaryDirectory() as folder:
                root = Path(folder)
                fake = DockerFake(env=env)
                verifier = DockerVerifier(
                    workspace(root),
                    root / "state",
                    ("docker.exe",),
                    process_factory=fake,
                )
                if allowed:
                    self.assertTrue(verifier())
                else:
                    with self.assertRaises(SandboxError):
                        verifier()

    def test_aceitacao_independente_e_cleanup(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "transform.py").write_text(_SOURCE, encoding="utf-8")
            fake = DockerFake()
            verifier = DockerVerifier(
                workspace(root),
                root / "state",
                ("docker.exe",),
                process_factory=fake,
            )
            self.assertTrue(verifier())
            self.assertTrue(any(command[1] == "rm" for command in fake.calls))

    def test_mount_gravavel_bloqueia_antes_do_start(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            fake = DockerFake(writable=True)
            verifier = DockerVerifier(
                workspace(root),
                root / "state",
                ("docker.exe",),
                process_factory=fake,
            )
            with self.assertRaises(SandboxError):
                verifier()
            self.assertFalse(any(command[1] == "start" for command in fake.calls))

    def test_falha_de_remocao_nunca_vira_aceitacao(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            fake = DockerFake(cleanup_failed=True)
            verifier = DockerVerifier(
                workspace(root),
                root / "state",
                ("docker.exe",),
                process_factory=fake,
            )
            with self.assertRaises(SandboxError):
                verifier()

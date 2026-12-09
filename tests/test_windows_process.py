"""Provas reais com processos sintéticos, sem chamadas de modelo ou rede."""

import ctypes
import os
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from central_ia.windows_process import WindowsRunner
from central_ia.cli_agents import CliAgent, ProcessUnconfirmed


@unittest.skipUnless(os.name == "nt", "Transporte específico do Windows")
class WindowsProcessTests(unittest.TestCase):
    def test_stderr_em_memoria_somente_quando_solicitado_pelo_operador(self):
        with TemporaryDirectory() as folder:
            command = (
                sys.executable,
                "-I",
                "-c",
                "import sys; sys.stderr.write('synthetic_status')",
            )
            result = WindowsRunner(command, Path(folder), capture_stderr=True)(
                command, input="", timeout=5
            )
            self.assertEqual(result.stderr, "synthetic_status")

    def test_erro_win32_sem_confirmacao_chega_ao_controlador_com_terminated_false(self):
        from central_ia.windows_process import _kernel

        real = _kernel()

        class FailedCalls:
            def __getattr__(self, name):
                if name in {"TerminateJobObject", "GetExitCodeProcess"}:

                    def denied(*args):
                        ctypes.set_last_error(5)
                        return False

                    return denied
                return getattr(real, name)

        with TemporaryDirectory() as folder:
            command = (sys.executable, "-I", "-c", "import time; time.sleep(10)")
            runner = WindowsRunner(command, Path(folder))

            def transport(args, **kwargs):
                return runner(command, **kwargs)

            with patch("central_ia.windows_process._kernel", return_value=FailedCalls()):
                reply = CliAgent("claude", ("synthetic.exe",), transport).invoke("", 0.2)
            self.assertEqual(reply.error_code, "process_unconfirmed")
            self.assertFalse(reply.terminated)

    def test_ambiente_nao_repassa_credenciais_ou_provedor_alternativo(self):
        with (
            TemporaryDirectory() as folder,
            patch.dict(
                os.environ,
                {
                    "CENTRAL_IA_OMNIROUTE_KEY": "synthetic",
                    "ANTHROPIC_API_KEY": "synthetic",
                    "CLAUDE_CODE_USE_BEDROCK": "1",
                    "CLAUDE_CODE_OAUTH_TOKEN": "synthetic",
                },
            ),
        ):
            command = (
                sys.executable,
                "-I",
                "-c",
                "import os,json; "
                "print(json.dumps([os.environ.get(k) for k in "
                "['CENTRAL_IA_OMNIROUTE_KEY','ANTHROPIC_API_KEY',"
                "'CLAUDE_CODE_USE_BEDROCK','CLAUDE_CODE_OAUTH_TOKEN']]))",
            )
            result = WindowsRunner(command, Path(folder))(command, input="", timeout=5)
            self.assertEqual(result.stdout.strip(), "[null, null, null, null]")

    def test_falha_de_termino_no_caminho_excepcional_exige_atencao(self):
        from central_ia.windows_process import _kernel

        real = _kernel()

        class FailedTermination:
            def __getattr__(self, name):
                if name == "TerminateJobObject":
                    return lambda *args: False
                return getattr(real, name)

        with TemporaryDirectory() as folder:
            command = (sys.executable, "-I", "-c", "import time; time.sleep(10)")
            runner = WindowsRunner(command, Path(folder))
            with (
                patch("central_ia.windows_process._kernel", return_value=FailedTermination()),
                patch.object(runner, "_communicate", side_effect=OSError("synthetic_io_error")),
                self.assertRaises(ProcessUnconfirmed),
            ):
                runner(command, input="", timeout=5)

    def test_stdin_literal_saida_e_cwd(self):
        with TemporaryDirectory() as folder:
            command = (
                sys.executable,
                "-I",
                "-c",
                "import sys,os; sys.stdout.write(sys.stdin.read()); "
                "sys.stderr.write('diagnostico'); sys.exit(3)",
            )
            runner = WindowsRunner(command, Path(folder))
            prompt = 'texto; $(comando) " aspas e acentuação'
            result = runner(command, input=prompt, timeout=10, shell=False)
            self.assertEqual(result.returncode, 3)
            self.assertEqual(result.stdout, prompt)
            self.assertEqual(result.stderr, "")

    def test_recusa_comando_diferente_e_shell(self):
        with TemporaryDirectory() as folder:
            command = (sys.executable, "-c", "pass")
            runner = WindowsRunner(command, Path(folder))
            with self.assertRaises(ValueError):
                runner((sys.executable, "-c", "raise SystemExit(1)"), input="", timeout=1)

    def test_limite_combinado_de_stdout_e_stderr(self):
        with TemporaryDirectory() as folder:
            command = (
                sys.executable,
                "-I",
                "-c",
                "import sys,time; sys.stdout.write('x'*180000); sys.stdout.flush(); "
                "sys.stderr.write('y'*180000); sys.stderr.flush(); time.sleep(10)",
            )
            with self.assertRaisesRegex(ValueError, "output_limit"):
                WindowsRunner(command, Path(folder))(command, input="", timeout=5)

    def test_timeout_encerra_filho_e_nao_apenas_pai(self):
        with TemporaryDirectory() as folder:
            pid_path = Path(folder) / "child.pid"
            script = (
                "import subprocess,sys,time; from pathlib import Path; "
                "child=subprocess.Popen([sys.executable,'-I','-c','import time; time.sleep(60)']); "
                f"Path({str(pid_path)!r}).write_text(str(child.pid)); time.sleep(60)"
            )
            command = (sys.executable, "-I", "-c", script)
            with self.assertRaises(subprocess.TimeoutExpired):
                WindowsRunner(command, Path(folder))(command, input="", timeout=2)
            self.assertTrue(pid_path.is_file(), "Processo filho não chegou a iniciar")
            self.assert_process_terminated(int(pid_path.read_text()))

    def test_filho_termina_mesmo_quando_pai_sai_com_sucesso(self):
        with TemporaryDirectory() as folder:
            script = (
                "import subprocess,sys; "
                "child=subprocess.Popen([sys.executable,'-I','-c','import time; time.sleep(60)']); "
                "sys.stdout.write(str(child.pid)); sys.stdout.flush()"
            )
            command = (sys.executable, "-I", "-c", script)
            reply = WindowsRunner(command, Path(folder))(command, input="", timeout=10)
            self.assertEqual(reply.returncode, 0)
            self.assert_process_terminated(int(reply.stdout))

    def assert_process_terminated(self, pid):
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.OpenProcess.argtypes = [ctypes.c_ulong, ctypes.c_int, ctypes.c_ulong]
        kernel.OpenProcess.restype = ctypes.c_void_p
        kernel.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
        kernel.CloseHandle.argtypes = [ctypes.c_void_p]
        handle = kernel.OpenProcess(0x100000, False, pid)
        if handle:
            try:
                self.assertEqual(kernel.WaitForSingleObject(handle, 0), 0)
            finally:
                kernel.CloseHandle(handle)

"""Transporte Win32 com stdin em memória e job criado antes de liberar o processo.

O job controla o ciclo de vida dos processos; não restringe arquivos ou rede.
Somente comandos fixados pelo operador podem ser executados.
"""

import ctypes as c
import os
import subprocess
import threading
import time
from ctypes import wintypes as w
from pathlib import Path

from central_ia.cli_agents import OutputLimitExceeded, ProcessUnconfirmed
from central_ia.workspace import _plain


class _Security(c.Structure):
    """SECURITY_ATTRIBUTES para os três handles herdados."""

    _fields_ = [("length", w.DWORD), ("descriptor", w.LPVOID), ("inherit", w.BOOL)]


class _Startup(c.Structure):
    """STARTUPINFOW, mantendo o alinhamento nativo."""

    _fields_ = [
        ("cb", w.DWORD),
        ("reserved", w.LPWSTR),
        ("desktop", w.LPWSTR),
        ("title", w.LPWSTR),
        *[
            (name, w.DWORD)
            for name in ("x", "y", "xsize", "ysize", "xchars", "ychars", "fill", "flags")
        ],
        ("show", w.WORD),
        ("reserved_size", w.WORD),
        ("reserved_ptr", w.LPVOID),
        ("stdin", w.HANDLE),
        ("stdout", w.HANDLE),
        ("stderr", w.HANDLE),
    ]


class _StartupEx(c.Structure):
    """STARTUPINFOEXW para herança explícita dos handles de stdio."""

    _fields_ = [("startup", _Startup), ("attributes", w.LPVOID)]


class _Process(c.Structure):
    """PROCESS_INFORMATION com handles do processo e thread inicial."""

    _fields_ = [("process", w.HANDLE), ("thread", w.HANDLE), ("pid", w.DWORD), ("tid", w.DWORD)]


class _BasicLimits(c.Structure):
    """JOBOBJECT_BASIC_LIMIT_INFORMATION."""

    _fields_ = [
        ("process_time", c.c_int64),
        ("job_time", c.c_int64),
        ("flags", w.DWORD),
        ("min_working", c.c_size_t),
        ("max_working", c.c_size_t),
        ("active_limit", w.DWORD),
        ("affinity", c.c_size_t),
        ("priority", w.DWORD),
        ("scheduling", w.DWORD),
    ]


class _Limits(c.Structure):
    """JOBOBJECT_EXTENDED_LIMIT_INFORMATION com kill-on-close."""

    _fields_ = [
        ("basic", _BasicLimits),
        ("io", c.c_uint64 * 6),
        *[
            (name, c.c_size_t)
            for name in ("process_memory", "job_memory", "peak_process", "peak_job")
        ],
    ]


class _Accounting(c.Structure):
    """Contagem de processos ativos, incluindo descendentes no job."""

    _fields_ = [
        ("times", c.c_int64 * 4),
        ("faults", w.DWORD),
        ("total", w.DWORD),
        ("active", w.DWORD),
        ("terminated", w.DWORD),
    ]


def _kernel() -> object:
    kernel = c.WinDLL("kernel32", use_last_error=True)
    signatures = {
        "CreateJobObjectW": (w.HANDLE, [w.LPVOID, w.LPCWSTR]),
        "SetInformationJobObject": (w.BOOL, [w.HANDLE, c.c_int, w.LPVOID, w.DWORD]),
        "QueryInformationJobObject": (w.BOOL, [w.HANDLE, c.c_int, w.LPVOID, w.DWORD, w.LPVOID]),
        "AssignProcessToJobObject": (w.BOOL, [w.HANDLE, w.HANDLE]),
        "TerminateJobObject": (w.BOOL, [w.HANDLE, w.UINT]),
        "TerminateProcess": (w.BOOL, [w.HANDLE, w.UINT]),
        "CloseHandle": (w.BOOL, [w.HANDLE]),
        "CreatePipe": (w.BOOL, [c.POINTER(w.HANDLE), c.POINTER(w.HANDLE), w.LPVOID, w.DWORD]),
        "SetHandleInformation": (w.BOOL, [w.HANDLE, w.DWORD, w.DWORD]),
        "InitializeProcThreadAttributeList": (
            w.BOOL,
            [w.LPVOID, w.DWORD, w.DWORD, c.POINTER(c.c_size_t)],
        ),
        "UpdateProcThreadAttribute": (
            w.BOOL,
            [w.LPVOID, w.DWORD, c.c_size_t, w.LPVOID, c.c_size_t, w.LPVOID, w.LPVOID],
        ),
        "DeleteProcThreadAttributeList": (None, [w.LPVOID]),
        "CreateProcessW": (
            w.BOOL,
            [
                w.LPCWSTR,
                w.LPWSTR,
                w.LPVOID,
                w.LPVOID,
                w.BOOL,
                w.DWORD,
                w.LPVOID,
                w.LPCWSTR,
                w.LPVOID,
                w.LPVOID,
            ],
        ),
        "ResumeThread": (w.DWORD, [w.HANDLE]),
        "WaitForSingleObject": (w.DWORD, [w.HANDLE, w.DWORD]),
        "GetExitCodeProcess": (w.BOOL, [w.HANDLE, c.POINTER(w.DWORD)]),
        "OpenProcess": (w.HANDLE, [w.DWORD, w.BOOL, w.DWORD]),
        "OpenThread": (w.HANDLE, [w.DWORD, w.BOOL, w.DWORD]),
        "CancelSynchronousIo": (w.BOOL, [w.HANDLE]),
        "IsProcessInJob": (w.BOOL, [w.HANDLE, w.HANDLE, c.POINTER(w.BOOL)]),
        "ReadFile": (w.BOOL, [w.HANDLE, w.LPVOID, w.DWORD, c.POINTER(w.DWORD), w.LPVOID]),
        "WriteFile": (w.BOOL, [w.HANDLE, w.LPVOID, w.DWORD, c.POINTER(w.DWORD), w.LPVOID]),
    }
    for name, (result, arguments) in signatures.items():
        function = getattr(kernel, name)
        function.restype, function.argtypes = result, arguments
    return kernel


def _check(success: object) -> None:
    if not success:
        code = c.get_last_error()
        if code == 5:
            raise PermissionError("windows_permission_denied")
        if code in {2, 3}:
            raise FileNotFoundError("windows_entrypoint_missing")
        raise OSError(code, "windows_process_error")


def _environment() -> dict[str, str]:
    allowed = {
        "SYSTEMROOT",
        "WINDIR",
        "PATH",
        "TEMP",
        "TMP",
        "USERPROFILE",
        "APPDATA",
        "LOCALAPPDATA",
        "PROGRAMDATA",
        "HOMEDRIVE",
        "HOMEPATH",
        "PROGRAMFILES",
        "PROGRAMFILES(X86)",
        "COMMONPROGRAMFILES",
        "PROCESSOR_ARCHITECTURE",
    }
    return {key: value for key, value in os.environ.items() if key.upper() in allowed}


class WindowsRunner:
    """Executa exatamente uma linha de argumentos confiável com limites e job sem breakaway."""

    def __init__(
        self, command: tuple[str, ...], cwd: Path, *, capture_stderr: bool = False
    ) -> None:
        """Fixa comando e diretório antes de receber qualquer prompt de agente."""
        if os.name != "nt":
            raise OSError("windows_required")
        if (
            not command
            or not all(isinstance(arg, str) and "\x00" not in arg for arg in command)
            or not Path(command[0]).is_absolute()
            or Path(command[0]).suffix.lower() != ".exe"
        ):
            raise ValueError("invalid_entrypoint")
        _plain(cwd.absolute())
        if not cwd.is_dir():
            raise ValueError("invalid_process_directory")
        self.command, self.cwd = command, cwd.absolute()
        self.capture_stderr = capture_stderr

    def __call__(
        self, command: tuple[str, ...], *, input: str, timeout: float, shell: bool = False
    ) -> subprocess.CompletedProcess[str]:
        """Entrega contexto por stdin; descarta stderr e nunca salva saída bruta em disco."""
        if (
            shell is not False
            or command != self.command
            or not isinstance(input, str)
            or not 0 < timeout <= 300
            or len(input.encode("utf-8")) > 262144
        ):
            raise ValueError("invalid_process_request")
        _plain(self.cwd)
        return self._run(input.encode("utf-8"), timeout)

    def _run(self, data: bytes, timeout: float) -> subprocess.CompletedProcess[str]:
        kernel = _kernel()
        handles = []
        threads = []
        attributes = None
        info = _Process()
        assigned = False
        attributes_ready = False
        io_handles: set[int] = set()

        def owned(handle: int) -> int:
            _check(handle)
            handles.append(handle)
            return handle

        def close(handle: int) -> None:
            if handle in handles:
                handles.remove(handle)
                kernel.CloseHandle(handle)

        job = owned(kernel.CreateJobObjectW(None, None))
        try:
            limits = _Limits()
            limits.basic.flags = 0x2008  # KILL_ON_JOB_CLOSE | ACTIVE_PROCESS, sem breakaway.
            limits.basic.active_limit = 32
            _check(kernel.SetInformationJobObject(job, 9, c.byref(limits), c.sizeof(limits)))
            security = _Security(c.sizeof(_Security), None, True)

            def pipe() -> tuple[int, int]:
                read, write = w.HANDLE(), w.HANDLE()
                _check(kernel.CreatePipe(c.byref(read), c.byref(write), c.byref(security), 0))
                return owned(read.value), owned(write.value)

            stdin_read, stdin_write = pipe()
            stdout_read, stdout_write = pipe()
            stderr_read, stderr_write = pipe()
            io_handles.update((stdin_write, stdout_read, stderr_read))
            for handle in (stdin_write, stdout_read, stderr_read):
                _check(kernel.SetHandleInformation(handle, 1, 0))
            inherited = (w.HANDLE * 3)(stdin_read, stdout_write, stderr_write)
            size = c.c_size_t()
            kernel.InitializeProcThreadAttributeList(None, 1, 0, c.byref(size))
            if not size.value:
                _check(False)
            attributes = c.create_string_buffer(size.value)
            _check(kernel.InitializeProcThreadAttributeList(attributes, 1, 0, c.byref(size)))
            attributes_ready = True
            _check(
                kernel.UpdateProcThreadAttribute(
                    attributes, 0, 0x20002, inherited, c.sizeof(inherited), None, None
                )
            )
            startup = _StartupEx()
            startup.startup.cb = c.sizeof(startup)
            startup.startup.flags = 0x100  # STARTF_USESTDHANDLES
            startup.startup.stdin, startup.startup.stdout, startup.startup.stderr = inherited
            startup.attributes = c.cast(attributes, w.LPVOID)
            env = c.create_unicode_buffer(
                "\x00".join(f"{key}={value}" for key, value in sorted(_environment().items()))
                + "\x00\x00"
            )
            line = c.create_unicode_buffer(subprocess.list2cmdline(self.command))
            # Nenhuma shell: CreateProcessW recebe executável explícito e argv do operador.
            _check(
                kernel.CreateProcessW(
                    self.command[0],
                    line,
                    None,
                    None,
                    True,
                    0x08080404,
                    env,
                    str(self.cwd),
                    c.byref(startup),
                    c.byref(info),
                )
            )
            owned(info.process)
            owned(info.thread)
            _check(kernel.AssignProcessToJobObject(job, info.process))
            assigned = True
            for handle in inherited:
                close(handle)
            if kernel.ResumeThread(info.thread) == 0xFFFFFFFF:
                _check(False)
            return self._communicate(
                kernel,
                job,
                info.process,
                stdin_write,
                stdout_read,
                stderr_read,
                data,
                timeout,
                close,
                threads,
            )
        finally:
            # Inclusive exceções/KeyboardInterrupt: nenhum processo iniciado fica sem dono.
            confirmed = True
            if info.process:
                if assigned:
                    confirmed = job in handles and self._finish_tree(
                        kernel, job, info.process, threads, close, timeout
                    )
                else:
                    confirmed = bool(kernel.TerminateProcess(info.process, 1))
                    confirmed = kernel.WaitForSingleObject(info.process, 2000) == 0 and confirmed
            # Fechar o último handle do job antes dos pipes também cobre falha nativa de término.
            close(job)
            alive = any(thread.is_alive() for thread in threads)
            for handle in list(reversed(handles)):
                if alive and handle in io_handles:
                    continue  # Falha de I/O exige atenção; não bloquear CloseHandle indefinidamente.
                close(handle)
            if attributes_ready:
                kernel.DeleteProcThreadAttributeList(attributes)
            if not confirmed or alive:
                raise ProcessUnconfirmed("cli", timeout) from None

    def _communicate(
        self,
        kernel: object,
        job: int,
        process: int,
        stdin: int,
        stdout: int,
        stderr: int,
        data: bytes,
        timeout: float,
        close: object,
        threads: list[threading.Thread],
    ) -> subprocess.CompletedProcess[str]:
        overflow, io_error = threading.Event(), threading.Event()
        lock = threading.Lock()
        chunks, errors, total = [], [], 0

        def read(handle: int, keep: bool) -> None:
            nonlocal total
            buffer, count = c.create_string_buffer(4096), w.DWORD()
            while kernel.ReadFile(handle, buffer, len(buffer), c.byref(count), None):
                if not count.value:
                    return
                with lock:
                    total += count.value
                    if total > 262144:
                        overflow.set()
                    elif keep:
                        chunks.append(buffer.raw[: count.value])
                    elif self.capture_stderr:
                        errors.append(buffer.raw[: count.value])
            if c.get_last_error() not in {109, 232}:  # broken pipe / no data
                io_error.set()

        def write() -> None:
            try:
                for offset in range(0, len(data), 4096):
                    chunk, count = data[offset : offset + 4096], w.DWORD()
                    if not kernel.WriteFile(stdin, chunk, len(chunk), c.byref(count), None):
                        if c.get_last_error() not in {109, 232}:
                            io_error.set()
                        return
                    if count.value != len(chunk):
                        io_error.set()
                        return
            finally:
                close(stdin)

        threads.extend(
            [
                threading.Thread(target=read, args=(stdout, True), daemon=True),
                threading.Thread(target=read, args=(stderr, False), daemon=True),
                threading.Thread(target=write, daemon=True),
            ]
        )
        for thread in threads:
            thread.start()
        deadline, timed_out = time.monotonic() + timeout, False
        while kernel.WaitForSingleObject(process, 10) == 258:
            timed_out = time.monotonic() >= deadline
            if timed_out or overflow.is_set() or io_error.is_set():
                break
        code = w.DWORD()
        _check(kernel.GetExitCodeProcess(process, c.byref(code)))
        if not self._finish_tree(kernel, job, process, threads, close, timeout):
            raise ProcessUnconfirmed("cli", timeout)
        if overflow.is_set():
            raise OutputLimitExceeded("output_limit")
        if timed_out:
            raise subprocess.TimeoutExpired("cli", timeout)
        if io_error.is_set():
            raise OSError("process_io_error")
        return subprocess.CompletedProcess(
            self.command,
            code.value,
            b"".join(chunks).decode("utf-8"),
            b"".join(errors).decode("utf-8") if self.capture_stderr else "",
        )

    def _finish_tree(
        self,
        kernel: object,
        job: int,
        process: int,
        threads: list[threading.Thread],
        close: object,
        timeout: float,
    ) -> bool:
        """Limpeza idempotente: confirmar processo, membros, job e threads em prazo limitado."""
        deadline = time.monotonic() + 2
        confirmed, members = True, []
        try:
            try:
                members = self._members(kernel, job, timeout)
            except (OSError, subprocess.TimeoutExpired):
                confirmed = False
            if not kernel.TerminateJobObject(job, 1):
                confirmed = False
                close(job)  # kill-on-close antes de aguardar ou cancelar I/O.
            for handle in [process, *members]:
                remaining = max(0, int((deadline - time.monotonic()) * 1000))
                if kernel.WaitForSingleObject(handle, remaining) != 0:
                    confirmed = False
            if confirmed:
                accounting = _Accounting()
                while True:
                    if not kernel.QueryInformationJobObject(
                        job, 1, c.byref(accounting), c.sizeof(accounting), None
                    ):
                        confirmed = False
                        break
                    if accounting.active == 0:
                        break
                    if time.monotonic() >= deadline:
                        confirmed = False
                        break
                    time.sleep(0.01)
            for thread in threads:
                thread.join(timeout=max(0, deadline - time.monotonic()))
            for thread in threads:
                if thread.is_alive() and thread.native_id:
                    handle = kernel.OpenThread(1, False, thread.native_id)
                    if handle:
                        kernel.CancelSynchronousIo(handle)
                        kernel.CloseHandle(handle)
            for thread in threads:
                thread.join(timeout=0.1)
            return confirmed and not any(thread.is_alive() for thread in threads)
        finally:
            for handle in members:
                kernel.CloseHandle(handle)

    def _members(self, kernel: object, job: int, timeout: float) -> list[int]:
        buffer = c.create_string_buffer(8 + c.sizeof(c.c_size_t) * 32)
        _check(kernel.QueryInformationJobObject(job, 3, buffer, len(buffer), None))
        count = w.DWORD.from_buffer(buffer, 4).value
        handles = []
        try:
            for index in range(count):
                pid = c.c_size_t.from_buffer(buffer, 8 + index * c.sizeof(c.c_size_t)).value
                handle = kernel.OpenProcess(0x101000, False, pid)
                if not handle:
                    if c.get_last_error() == 87:  # processo já removido
                        continue
                    raise ProcessUnconfirmed("cli", timeout)
                belongs = w.BOOL()
                if not kernel.IsProcessInJob(handle, job, c.byref(belongs)):
                    kernel.CloseHandle(handle)
                    raise ProcessUnconfirmed("cli", timeout)
                if belongs.value:
                    handles.append(handle)
                else:
                    kernel.CloseHandle(handle)
            return handles
        except BaseException:
            for handle in handles:
                kernel.CloseHandle(handle)
            raise

"""Windows Job Object Process Containment for Nix Agent.

Attaches spawned subprocesses to a kernel-enforced Windows Job Object with:
  - JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE (no orphan processes survive)
  - JOB_OBJECT_LIMIT_ACTIVE_PROCESS (caps child process fan-out / fork bombs)
  - JOB_OBJECT_LIMIT_JOB_MEMORY (caps total memory usage)

Gracefully degrades to a no-op context manager on non-Windows platforms.
"""

from __future__ import annotations

import os
import subprocess
from contextlib import contextmanager
from typing import Iterator

if os.name == "nt":
    import ctypes
    from ctypes import wintypes

    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    JOB_OBJECT_LIMIT_ACTIVE_PROCESS = 0x00000008
    JOB_OBJECT_LIMIT_JOB_MEMORY = 0x00000200
    JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x00002000
    JobObjectExtendedLimitInformation = 9
    PROCESS_SET_QUOTA = 0x0100
    PROCESS_TERMINATE = 0x0001

    class _IO_COUNTERS(ctypes.Structure):
        _fields_ = [
            ("ReadOperationCount", ctypes.c_uint64),
            ("WriteOperationCount", ctypes.c_uint64),
            ("OtherOperationCount", ctypes.c_uint64),
            ("ReadTransferCount", ctypes.c_uint64),
            ("WriteTransferCount", ctypes.c_uint64),
            ("OtherTransferCount", ctypes.c_uint64),
        ]

    class _JOBOBJECT_BASIC_LIMIT_INFORMATION(ctypes.Structure):
        _fields_ = [
            ("PerProcessUserTimeLimit", ctypes.c_int64),
            ("PerJobUserTimeLimit", ctypes.c_int64),
            ("LimitFlags", wintypes.DWORD),
            ("MinimumWorkingSetSize", ctypes.c_size_t),
            ("MaximumWorkingSetSize", ctypes.c_size_t),
            ("ActiveProcessLimit", wintypes.DWORD),
            ("Affinity", ctypes.c_size_t),
            ("PriorityClass", wintypes.DWORD),
            ("SchedulingClass", wintypes.DWORD),
        ]

    class _JOBOBJECT_EXTENDED_LIMIT_INFORMATION(ctypes.Structure):
        _fields_ = [
            ("BasicLimitInformation", _JOBOBJECT_BASIC_LIMIT_INFORMATION),
            ("IoInfo", _IO_COUNTERS),
            ("ProcessMemoryLimit", ctypes.c_size_t),
            ("JobMemoryLimit", ctypes.c_size_t),
            ("PeakProcessMemoryUsed", ctypes.c_size_t),
            ("PeakJobMemoryUsed", ctypes.c_size_t),
        ]

    _kernel32.CreateJobObjectW.argtypes = [wintypes.LPVOID, wintypes.LPCWSTR]
    _kernel32.CreateJobObjectW.restype = wintypes.HANDLE
    _kernel32.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD]
    _kernel32.SetInformationJobObject.restype = wintypes.BOOL
    _kernel32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    _kernel32.AssignProcessToJobObject.restype = wintypes.BOOL
    _kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    _kernel32.OpenProcess.restype = wintypes.HANDLE
    _kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    _kernel32.CloseHandle.restype = wintypes.BOOL


class JobGuard:
    """Handle to a Windows Job Object; call detach() if handing the process to a background manager."""

    def __init__(self, job_handle: int | None, attached: bool) -> None:
        self._job = job_handle
        self.attached = attached
        self._detached = False

    def detach(self) -> None:
        """Keep the process alive after the context exits (for adopted background tasks)."""
        self._detached = True

    def close(self) -> None:
        if os.name != "nt" or not self._job or self._detached:
            return
        try:
            _kernel32.CloseHandle(self._job)
        except Exception:
            pass
        self._job = None


@contextmanager
def contained_job(
    proc: subprocess.Popen,
    *,
    max_processes: int = 16,
    max_memory_mb: int = 2048,
) -> Iterator[JobGuard]:
    """Attach `proc` to a Windows Job Object; closing the job terminates any lingering children."""
    if os.name != "nt":
        yield JobGuard(None, False)
        return
    job = None
    proc_handle = None
    attached = False
    guard = JobGuard(None, False)
    try:
        job = _kernel32.CreateJobObjectW(None, None)
        if job:
            info = _JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
            info.BasicLimitInformation.LimitFlags = (
                JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
                | JOB_OBJECT_LIMIT_ACTIVE_PROCESS
                | JOB_OBJECT_LIMIT_JOB_MEMORY
            )
            info.BasicLimitInformation.ActiveProcessLimit = max(2, int(max_processes))
            info.JobMemoryLimit = max(128, int(max_memory_mb)) * 1024 * 1024
            _kernel32.SetInformationJobObject(
                job,
                JobObjectExtendedLimitInformation,
                ctypes.byref(info),
                ctypes.sizeof(info),
            )
            proc_handle = _kernel32.OpenProcess(PROCESS_SET_QUOTA | PROCESS_TERMINATE, False, int(proc.pid))
            if proc_handle:
                attached = bool(_kernel32.AssignProcessToJobObject(job, proc_handle))
        guard = JobGuard(job, attached)
        yield guard
    except Exception:
        yield guard
    finally:
        if proc_handle:
            try:
                _kernel32.CloseHandle(proc_handle)
            except Exception:
                pass
        guard.close()

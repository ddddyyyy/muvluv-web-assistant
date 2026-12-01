"""Own worker processes without owning the independently launched game browser."""

import ctypes
import os
import signal
from threading import RLock


class ProcessOwner:
    """Windows job lifetime follows the GUI handle; POSIX uses a private group."""

    def __init__(self):
        self.lock = RLock()
        self.handle = None
        self.process = None
        if os.name != "nt":
            return
        from ctypes import wintypes

        class Limits(ctypes.Structure):
            _fields_ = [
                ("process_time", ctypes.c_int64), ("job_time", ctypes.c_int64),
                ("flags", wintypes.DWORD), ("min_working_set", ctypes.c_size_t),
                ("max_working_set", ctypes.c_size_t), ("active_limit", wintypes.DWORD),
                ("affinity", ctypes.c_size_t), ("priority", wintypes.DWORD),
                ("scheduling", wintypes.DWORD),
            ]

        class IO(ctypes.Structure):
            _fields_ = [(name, ctypes.c_uint64) for name in (
                "read_ops", "write_ops", "other_ops", "read_bytes", "write_bytes", "other_bytes")]

        class Extended(ctypes.Structure):
            _fields_ = [("basic", Limits), ("io", IO), ("process_memory", ctypes.c_size_t),
                        ("job_memory", ctypes.c_size_t), ("peak_process_memory", ctypes.c_size_t),
                        ("peak_job_memory", ctypes.c_size_t)]

        self.kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        signatures = {
            "CreateJobObjectW": ([ctypes.c_void_p, wintypes.LPCWSTR], wintypes.HANDLE),
            "SetInformationJobObject": ([wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD], wintypes.BOOL),
            "AssignProcessToJobObject": ([wintypes.HANDLE, wintypes.HANDLE], wintypes.BOOL),
            "IsProcessInJob": ([wintypes.HANDLE, wintypes.HANDLE, ctypes.POINTER(wintypes.BOOL)], wintypes.BOOL),
            "OpenProcess": ([wintypes.DWORD, wintypes.BOOL, wintypes.DWORD], wintypes.HANDLE),
            "TerminateJobObject": ([wintypes.HANDLE, wintypes.UINT], wintypes.BOOL),
            "CloseHandle": ([wintypes.HANDLE], wintypes.BOOL),
        }
        for name, (args, result) in signatures.items():
            function = getattr(self.kernel, name)
            function.argtypes, function.restype = args, result
        self.handle = self.kernel.CreateJobObjectW(None, None)
        if not self.handle:
            raise ctypes.WinError(ctypes.get_last_error())
        limits = Extended()
        # Kill workers on GUI death; only explicitly detached browser hosts escape.
        limits.basic.flags = 0x2000 | 0x800  # KILL_ON_JOB_CLOSE | BREAKAWAY_OK
        if not self.kernel.SetInformationJobObject(self.handle, 9, ctypes.byref(limits), ctypes.sizeof(limits)):
            error = ctypes.WinError(ctypes.get_last_error())
            self.close()
            raise error

    def attach(self, process):
        self.process = process
        if os.name == "nt":
            self.attach_pid(process.pid)

    def _attach_handle(self, process_handle):
        from ctypes import wintypes
        with self.lock:
            if self.handle is None:
                raise OSError("worker ownership already closed")
            assigned = wintypes.BOOL()
            if not self.kernel.IsProcessInJob(process_handle, self.handle, ctypes.byref(assigned)):
                raise ctypes.WinError(ctypes.get_last_error())
            if not assigned and not self.kernel.AssignProcessToJobObject(self.handle, process_handle):
                raise ctypes.WinError(ctypes.get_last_error())

    def attach_pid(self, pid):
        if os.name != "nt":
            return
        if self.process is not None and pid != self.process.pid:
            import psutil
            try:
                if psutil.Process(pid).ppid() != self.process.pid:
                    raise OSError("worker PID is not a child of its launcher")
            except psutil.Error as exc:
                raise OSError("worker process disappeared during startup") from exc
        # The virtualenv launcher may create its Python child before being assigned.
        process_handle = self.kernel.OpenProcess(0x0100 | 0x0001 | 0x1000, False, pid)
        if not process_handle:
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            self._attach_handle(process_handle)
        finally:
            self.kernel.CloseHandle(process_handle)

    def terminate(self):
        with self.lock:
            if os.name == "nt":
                if self.handle and not self.kernel.TerminateJobObject(self.handle, 130):
                    raise ctypes.WinError(ctypes.get_last_error())
            elif self.process is not None:
                try:
                    os.killpg(self.process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass

    def close(self):
        with self.lock:
            if self.handle is not None:
                self.kernel.CloseHandle(self.handle)
                self.handle = None

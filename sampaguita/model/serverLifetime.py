import ctypes
import sys
from ctypes import wintypes
from functools import lru_cache

END_WITH_JOB = 0x2000
EXTENDED_LIMITS = 9


class BasicLimits(ctypes.Structure):
    _fields_ = [
        ("process_time", ctypes.c_longlong),
        ("job_time", ctypes.c_longlong),
        ("flags", wintypes.DWORD),
        ("smallest_set", ctypes.c_size_t),
        ("largest_set", ctypes.c_size_t),
        ("most_processes", wintypes.DWORD),
        ("affinity", ctypes.c_size_t),
        ("priority", wintypes.DWORD),
        ("scheduling", wintypes.DWORD),
    ]


class ExtendedLimits(ctypes.Structure):
    _fields_ = [
        ("basic", BasicLimits),
        ("counters", ctypes.c_ulonglong * 6),
        ("process_memory", ctypes.c_size_t),
        ("job_memory", ctypes.c_size_t),
        ("peak_process_memory", ctypes.c_size_t),
        ("peak_job_memory", ctypes.c_size_t),
    ]


@lru_cache(maxsize=1)
def windows():
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateJobObjectW.restype = wintypes.HANDLE
    kernel.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    kernel.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    kernel.TerminateJobObject.argtypes = [wintypes.HANDLE, wintypes.UINT]
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    return kernel


def end_with_this_program(process):
    if sys.platform != "win32":
        return process.terminate
    kernel = windows()
    group = kernel.CreateJobObjectW(None, None)
    limits = ExtendedLimits()
    limits.basic.flags = END_WITH_JOB
    isSet = group and kernel.SetInformationJobObject(group, EXTENDED_LIMITS, ctypes.byref(limits), ctypes.sizeof(limits))
    if not isSet or not kernel.AssignProcessToJobObject(group, int(process._handle)):
        problem = ctypes.WinError(ctypes.get_last_error())
        process.kill()
        raise problem

    def end():
        kernel.TerminateJobObject(group, 1)
        kernel.CloseHandle(group)

    return end

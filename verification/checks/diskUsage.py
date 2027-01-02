import ctypes
from collections import Counter
from ctypes import wintypes
from pathlib import Path

LIMIT = 25_000_000_000
ORIGINAL_LIMIT = 3_800_000_000


class FileStandardInfo(ctypes.Structure):
    _fields_ = [
        ("allocation_size", ctypes.c_longlong),
        ("end_of_file", ctypes.c_longlong),
        ("links", wintypes.DWORD),
        ("delete_pending", ctypes.c_ubyte),
        ("directory", ctypes.c_ubyte),
    ]


def measure():
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateFileW.restype = wintypes.HANDLE
    kernel.GetFileInformationByHandleEx.argtypes = [
        wintypes.HANDLE,
        ctypes.c_int,
        ctypes.POINTER(FileStandardInfo),
        wintypes.DWORD,
    ]
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    root = Path(__file__).resolve().parents[2]
    total = Counter()
    neural = Counter()
    for path in root.rglob("*"):
        if not path.is_file():
            continue
        handle = kernel.CreateFileW(str(path), 0, 7, None, 3, 0, None)
        if handle == wintypes.HANDLE(-1).value:
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            info = FileStandardInfo()
            if not kernel.GetFileInformationByHandleEx(handle, 1, ctypes.byref(info), ctypes.sizeof(info)):
                raise ctypes.WinError(ctypes.get_last_error())
        finally:
            kernel.CloseHandle(handle)
        sizes = {"files": 1, "allocated_bytes": info.allocation_size, "logical_bytes": info.end_of_file}
        total.update(sizes)
        if path.is_relative_to(root / ".venv-neural"):
            neural.update(sizes)
    if not neural:
        raise RuntimeError("Missing .venv-neural")
    return {
        "neural": neural,
        "whole_sibling": total,
        "budget_bytes": LIMIT,
        "original_budget_bytes": ORIGINAL_LIMIT,
        "amendment": (
            "2026-12-16: 3.8 GB -> 5.5 GB for the pinned Qwen3-0.6B checkpoint (Sampaguita 2.5P); "
            "2026-12-31: 5.5 GB -> 8 GB for the in-project Python environment; "
            "2027-01-02: 8 GB -> 11 GB for larger models; "
            "2027-01-02: 11 GB -> 25 GB for Qwen3.5-4B and its local server"
        ),
    }

"""Read physical footprint of specific macOS model processes, including compression."""
import ctypes
import os


class Usage(ctypes.Structure):
    # macOS sys/resource.h, rusage_info_v0.
    _fields_ = [
        ("uuid", ctypes.c_uint8 * 16),
        ("user_time", ctypes.c_uint64),
        ("system_time", ctypes.c_uint64),
        ("pkg_idle_wkups", ctypes.c_uint64),
        ("interrupt_wkups", ctypes.c_uint64),
        ("pageins", ctypes.c_uint64),
        ("wired_size", ctypes.c_uint64),
        ("resident_size", ctypes.c_uint64),
        ("phys_footprint", ctypes.c_uint64),
        ("start_abstime", ctypes.c_uint64),
        ("exit_abstime", ctypes.c_uint64),
    ]


def sample(pids):
    lib = ctypes.CDLL("/usr/lib/libproc.dylib", use_errno=True)
    lib.proc_pid_rusage.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.POINTER(Usage)]
    lib.proc_pid_rusage.restype = ctypes.c_int
    total = 0
    data = Usage()
    for pid in pids:
        if lib.proc_pid_rusage(int(pid), 0, ctypes.byref(data)):
            err = ctypes.get_errno()
            raise OSError(err, os.strerror(err))
        total += data.phys_footprint
    return round(total / (1024 * 1024), 1)

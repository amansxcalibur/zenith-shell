import ctypes


def release_free_memory():
    # glibc keeps freed memory around, ~12 MB of it after startup
    trim = getattr(ctypes.CDLL(None), "malloc_trim", None)
    if trim is not None:  # musl has none
        trim(0)

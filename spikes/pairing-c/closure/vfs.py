"""Read the VFS of an open file using Python's loaded SQLite library."""

import ctypes
import _sqlite3


def vfs(path):
    c = ctypes.CDLL(_sqlite3.__file__)
    db = ctypes.c_void_p()
    result = ctypes.c_void_p()
    assert c.sqlite3_open_v2(bytes(path), ctypes.byref(db), 1, None) == 0
    try:
        assert c.sqlite3_file_control(db, b"main", 12, ctypes.byref(result)) == 0
        return ctypes.string_at(result).decode()
    finally:
        c.sqlite3_free(result)
        c.sqlite3_close(db)

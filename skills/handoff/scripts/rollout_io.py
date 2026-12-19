"""Read local rollouts without writing decompressed files or starting programs."""
from contextlib import contextmanager
import io
import os
from pathlib import Path
import sys

try:
    from compression import zstd
except ImportError:
    zstd = None

BAD_DATA = 'Zstandard 会话不完整、损坏或格式不支持，未返回部分历史'
NO_DECODER = '读取 .jsonl.zst 需要带 compression.zstd 的 Python 3.14+ 或本机 libzstd'


def _libraries():
    # Never load a DLL from the thread's workspace or the current directory.
    if os.name == 'nt':
        for key in ('ProgramFiles', 'ProgramW6432', 'LOCALAPPDATA'):
            root = Path(os.environ.get(key, ''))
            if root.is_absolute():
                if key == 'LOCALAPPDATA':
                    root = root / 'Programs'
                yield str(root / 'Git' / 'mingw64' / 'bin' / 'libzstd.dll')
        yield str(Path(sys.base_prefix) / 'Library' / 'bin' / 'libzstd.dll')
    elif sys.platform == 'darwin':
        yield '/opt/homebrew/lib/libzstd.1.dylib'
        yield '/usr/local/lib/libzstd.1.dylib'
    else:
        yield 'libzstd.so.1'
        yield 'libzstd.so'


def _native_reader(source):
    """Use the stable ZSTD_DStream API on interpreters without compression.zstd."""
    try:
        import ctypes as ct
    except ImportError:
        raise ValueError(NO_DECODER) from None

    size, ptr = ct.c_size_t, ct.c_void_p

    class Buffer(ct.Structure):
        _fields_ = [('data', ptr), ('size', size), ('pos', size)]

    for name in _libraries():
        try:
            lib = ct.CDLL(name)
            for symbol, result, args in (
                ('ZSTD_createDStream', ptr, []),
                ('ZSTD_initDStream', size, [ptr]),
                ('ZSTD_freeDStream', size, [ptr]),
                ('ZSTD_isError', ct.c_uint, [size]),
                ('ZSTD_decompressStream', size, [ptr, ct.POINTER(Buffer), ct.POINTER(Buffer)]),
            ):
                func = getattr(lib, symbol)
                func.restype, func.argtypes = result, args
            break
        except (OSError, AttributeError):
            continue
    else:
        raise ValueError(NO_DECODER)

    class Reader(io.RawIOBase):
        def __init__(self):
            self.chunk = ct.create_string_buffer(131072)
            self.input = Buffer(ct.addressof(self.chunk), 0, 0)
            self.ctx = lib.ZSTD_createDStream()
            self.finished = False
            if not self.ctx or lib.ZSTD_isError(lib.ZSTD_initDStream(self.ctx)):
                self.close()
                raise ValueError(BAD_DATA)

        def readable(self):
            return True

        def close(self):
            if getattr(self, 'ctx', None):
                lib.ZSTD_freeDStream(self.ctx)
                self.ctx = None
            super().close()

        def readinto(self, dest):
            if self.closed:
                raise ValueError('closed stream')
            if not dest:
                return 0
            buf = self.input
            output = Buffer(ct.addressof(ct.c_char.from_buffer(dest)), len(dest), 0)
            while not output.pos:
                if buf.pos == buf.size:
                    buf.pos = 0
                    buf.size = source.readinto(self.chunk)
                    if not buf.size and self.finished:
                        return 0
                start = buf.pos
                # Empty input can still flush pending decompressed bytes.
                result = lib.ZSTD_decompressStream(self.ctx, ct.byref(output), ct.byref(buf))
                if lib.ZSTD_isError(result) or (not output.pos and buf.pos == start):
                    raise ValueError(BAD_DATA)
                self.finished = result == 0
            return output.pos

    return io.BufferedReader(Reader(), buffer_size=131072)


@contextmanager
def open_rollout(path):
    if path.suffix != '.zst':
        with path.open('rb') as stream:
            yield stream
    elif zstd is not None:
        try:
            with zstd.open(path, 'rb') as stream:
                yield stream
        except (EOFError, zstd.ZstdError):
            raise ValueError(BAD_DATA) from None
    else:
        with path.open('rb') as source, _native_reader(source) as stream:
            yield stream

"""Read the unencrypted full directory index in Windows Unreal PAK v10+."""
import io
import struct


def exact(stream, n):
    value = stream.read(n)
    if len(value) != n:
        raise ValueError("Incomplete PAK directory index")
    return value


def number(stream, kind):
    return struct.unpack("<"+kind, exact(stream, struct.calcsize("<"+kind)))[0]


def string(stream):
    n = number(stream, "i")
    if abs(n) > 32768:
        raise ValueError("Invalid PAK directory name")
    return exact(stream, n if n >= 0 else -2*n).decode("utf-8" if n >= 0 else "utf-16le").rstrip("\0")


def count(stream, maximum):
    value = number(stream, "i")
    if not 0 <= value <= maximum:
        raise ValueError("Invalid PAK entry count")
    return value


def paths(path):
    size = path.stat().st_size
    with path.open("rb") as f:
        f.seek(max(0, size-4096))
        tail = f.read()
        pos = tail.rfind(b"\xe1\x12\x6f\x5a")
        if pos < 1 or len(tail)-pos < 44:
            return None
        version, start, length = struct.unpack_from("<iqq", tail, pos+4)
        if version < 10 or tail[pos-1] or start < 0 or not 0 < length <= size-start:
            return None
        f.seek(start)
        mount = string(f).rstrip("/")
        entries = count(f, 5_000_000)
        exact(f, 8)
        if number(f, "i"):
            exact(f, 36)
        if not number(f, "i"):
            return None
        offset, n = struct.unpack("<qq", exact(f, 16))
        if offset < 0 or not 0 < n <= min(128*1024*1024, size-offset):
            raise ValueError("Invalid PAK directory offset")
        f.seek(offset)
        directory = io.BytesIO(exact(f, n))
        result = []
        for _ in range(count(directory, 1_000_000)):
            parent = string(directory).strip("/")
            for _ in range(count(directory, entries)):
                leaf = string(directory)
                exact(directory, 4)
                if leaf.lower().endswith(".uasset"):
                    result.append("/".join(filter(None,(mount,parent,leaf))))
        return result


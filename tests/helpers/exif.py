from struct import pack


def tiff(
    entries: list[tuple[int, int, int, bytes]], *, endian: str = '>', following: int = 0, tail: bytes = b''
) -> bytes:
    magic = b'MM\0*' if endian == '>' else b'II*\0'
    return (
        magic
        + pack(endian + 'IH', 8, len(entries))
        + b''.join(pack(endian + 'HHI', tag, kind, count) + value for tag, kind, count, value in entries)
        + pack(endian + 'I', following)
        + tail
    )

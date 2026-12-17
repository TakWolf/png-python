from struct import pack


def replace_u32(data: bytes, offset: int, value: int) -> bytes:
    return data[:offset] + pack('>I', value) + data[offset + 4 :]

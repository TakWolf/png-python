from struct import pack, unpack_from

from tests.helpers.binary import replace_u32


def profile_tags(profile: bytes) -> dict[bytes, bytes]:
    (count,) = unpack_from('>I', profile, 128)
    entries = (unpack_from('>4sII', profile, 132 + 12 * index) for index in range(count))
    return {signature: profile[offset : offset + size] for signature, offset, size in entries}


def rebuild_profile(
    profile: bytes,
    tags: dict[bytes, bytes],
    *,
    version: int | None = None,
    profile_class: bytes | None = None,
    color_space: bytes | None = None,
) -> bytes:
    """Repack a legal directory so each vector isolates tag checks, not bounds."""
    header = bytearray(profile[:128])
    header[84:100] = bytes(16)  # Repacked vectors no longer have the original Profile ID.
    if version is not None:
        header[8] = version
    if profile_class is not None:
        header[12:16] = profile_class
    if color_space is not None:
        header[16:20] = color_space
    entries = []
    body = bytearray()
    offset = 132 + 12 * len(tags)
    for signature, value in tags.items():
        entries.append(pack('>4sII', signature, offset + len(body), len(value)))
        body.extend(value)
        body.extend(bytes(-len(value) % 4))
    result = bytes(header) + pack('>I', len(tags)) + b''.join(entries) + bytes(body)
    return pack('>I', len(result)) + result[4:]


def lut16(inputs: int = 3, outputs: int = 3) -> bytes:
    """A layout vector with two entries per table/grid dimension, not a certified transform."""
    identity = pack('>9i', 65536, 0, 0, 0, 65536, 0, 0, 0, 65536)
    return (
        b'mft2'
        + bytes(4)
        + bytes((inputs, outputs, 2, 0))
        + identity
        + pack('>HH', 2, 2)
        + bytes(4 * inputs + 2 * 2**inputs * outputs + 4 * outputs)
    )


def localized_text(text: str | None = None, *, shared: bool = False) -> bytes:
    if text is None:
        return b'mluc' + bytes(4) + pack('>II', 0, 12)
    encoded = text.encode('utf-16-be')
    count = 2 if shared else 1
    offset = 16 + count * 12
    records = b''.join(language + pack('>II', len(encoded), offset) for language in (b'enUS', b'enGB')[:count])
    return b'mluc' + bytes(4) + pack('>II', count, 12) + records + encoded


def append_tag(profile: bytes, tag: bytes, payload: bytes) -> bytes:
    (count,) = unpack_from('>I', profile, 128)
    entries = [unpack_from('>4sII', profile, 132 + 12 * index) for index in range(count)]
    tags = [(kind, profile[offset : offset + size]) for kind, offset, size in entries] + [(tag, payload)]
    table = bytearray()
    body = bytearray()
    for kind, value in tags:
        table.extend(pack('>4sII', kind, 132 + 12 * len(tags) + len(body), len(value)))
        body.extend(value)
        body.extend(bytes(-len(body) % 4))
    header = bytearray(profile[:128])
    header[84:100] = bytes(16)
    result = bytes(header) + pack('>I', len(tags)) + bytes(table) + bytes(body)
    return replace_u32(result, 0, len(result))

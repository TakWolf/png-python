"""ICC named-color and sequence record vectors; PNG assets stay unmodified."""

from io import BytesIO
from pathlib import Path
from struct import pack, unpack_from

import pytest

from png import PngDocument, PngIccProfile, PngImage, PngUnsupportedError, PngValidationError
from png._icc_records import (
    validate_colorant_context,
    validate_colorant_table,
    validate_named_colors,
    validate_profile_identifiers,
    validate_profile_sequence,
)
from tests.helpers.binary import replace_u32
from tests.helpers.icc import append_tag, localized_text


def _name(value: bytes) -> bytes:
    assert len(value) < 32
    return value + bytes(32 - len(value))


def _colorants(names: tuple[bytes, ...]) -> bytes:
    return (
        b'clrt'
        + bytes(4)
        + pack('>I', len(names))
        + b''.join(_name(name) + pack('>3H', 0, 32768, 65535) for name in names)
    )


@pytest.mark.parametrize(
    'names', [(), (b'',), (b'Black',), (b'Red', b'Green', b'Blue'), (b'A' * 31,), (b'Gray', b'gray'), (b'Tab\tName',)]
)
def test_colorant_table_names_and_exact_record_sizes(names: tuple[bytes, ...]) -> None:
    validate_colorant_table(_colorants(names))


@pytest.mark.parametrize(
    'damage',
    ['short_header', 'reserved', 'count', 'truncated', 'extra', 'unterminated', 'ascii', 'unused', 'duplicate'],
)
def test_colorant_table_bad_names_and_counts(damage: str) -> None:
    data = _colorants((b'Red', b'Green', b'Blue'))
    if damage == 'short_header':
        data = data[:11]
    elif damage == 'reserved':
        data = replace_u32(data, 4, 1)
    elif damage == 'count':
        data = replace_u32(data, 8, 0xFFFFFFFF)
    elif damage == 'truncated':
        data = data[:-1]
    elif damage == 'extra':
        data += bytes(1)
    elif damage == 'unterminated':
        data = data[:12] + b'A' * 32 + data[44:]
    elif damage == 'ascii':
        data = data[:12] + b'\x80' + data[13:]
    elif damage == 'unused':
        data = data[:43] + b'\x01' + data[44:]
    else:
        data = data[:50] + _name(b'Red') + data[82:]
    with pytest.raises(PngValidationError, match='ICC'):
        validate_colorant_table(data)


@pytest.mark.parametrize(
    ('signature', 'device', 'pcs', 'profile_class', 'count', 'valid'),
    [
        (b'clrt', b'RGB ', b'XYZ ', b'mntr', 3, True),
        (b'clrt', b'GRAY', b'XYZ ', b'mntr', 1, True),
        (b'clrt', b'CMYK', b'Lab ', b'prtr', 4, True),
        (b'clrt', b'FCLR', b'Lab ', b'prtr', 15, True),
        (b'clrt', b'RGB ', b'XYZ ', b'mntr', 0, False),
        (b'clrt', b'RGB ', b'XYZ ', b'mntr', 2, False),
        (b'clrt', b'GRAY', b'XYZ ', b'mntr', 3, False),
        (b'clrt', b'GRAY', b'RGB ', b'link', 1, True),
        (b'clot', b'GRAY', b'RGB ', b'link', 3, True),
        (b'clot', b'GRAY', b'RGB ', b'link', 1, False),
        (b'clot', b'RGB ', b'GRAY', b'link', 1, True),
        (b'clot', b'RGB ', b'XYZ ', b'mntr', 3, False),
    ],
)
def test_colorant_table_context_uses_the_correct_side(
    signature: bytes,
    device: bytes,
    pcs: bytes,
    profile_class: bytes,
    count: int,
    valid: bool,
) -> None:
    # Context-only header vectors, not complete color profiles.
    header = bytearray(128)
    header[12:24] = profile_class + device + pcs
    data = memoryview(_colorants(tuple(str(index).encode('ascii') for index in range(count))))
    if valid:
        validate_colorant_context(bytes(header), signature, data)
    else:
        with pytest.raises(PngValidationError, match='ICC'):
            validate_colorant_context(bytes(header), signature, data)


@pytest.mark.parametrize('tag', [b'clrt', b'clot'])
def test_v4_colorant_tags_require_registered_type(v4_profile: bytes, tag: bytes) -> None:
    profile = v4_profile
    profile = append_tag(profile, tag, _named())
    with pytest.raises(PngValidationError, match='invalid tag type'):
        PngIccProfile('Colorant type vector', profile).validate_profile_tags()


@pytest.mark.parametrize('tag', [b'clrt', b'clot'])
def test_v4_colorant_context_is_checked_within_full_profile(v4_profile: bytes, tag: bytes) -> None:
    profile = v4_profile
    profile = append_tag(profile, tag, _colorants((b'Black',)))
    with pytest.raises(PngValidationError, match='ICC'):
        PngIccProfile('Colorant context vector', profile).validate_profile_tags()


def _named(coordinates: int = 3, names: tuple[bytes, ...] = (b'Red', b'Blue')) -> bytes:
    return (
        b'ncl2'
        + bytes(4)
        + pack('>III', 0xA5000000, len(names), coordinates)
        + _name(b'Prefix ')
        + _name(b' Suffix')
        + b''.join(_name(name) + pack('>3H', 0, 32768, 65535) + bytes(2 * coordinates) for name in names)
    )


def _description(text: bytes = b'', *, unicode_text: bool = False) -> bytes:
    encoded = (text.decode('ascii') + '\0').encode('utf-16-be') if unicode_text else b''
    return (
        b'desc'
        + bytes(4)
        + pack('>I', len(text) + 1)
        + text
        + bytes(1)
        + pack('>II', 0, len(encoded) // 2)
        + encoded
        + bytes(70)
    )


def _sequence(records: list[tuple[bytes, bytes]]) -> bytes:
    fixed = b'TEST' + b'MODL' + pack('>Q', 0xA5A5A5A50000000F) + b'CRT '
    return b'pseq' + bytes(4) + pack('>I', len(records)) + b''.join(fixed + maker + model for maker, model in records)


def _identifiers(
    descriptions: tuple[bytes, ...],
    *,
    order: tuple[int, ...] | None = None,
    identifier: bytes = bytes(range(16)),
    padding: bool = True,
) -> bytes:
    if order is None:
        order = tuple(range(len(descriptions)))
    positions = []
    body = bytearray()
    for description in descriptions:
        size = 16 + len(description)
        positions.append((12 + 8 * len(order) + len(body), size))
        body.extend(identifier + description)
        body.extend(bytes(-size % 4))
    if descriptions and not padding:
        count = -positions[-1][1] % 4
        if count:
            del body[-count:]
    return (
        b'psid'
        + bytes(4)
        + pack('>I', len(order))
        + b''.join(pack('>II', *positions[index]) for index in order)
        + bytes(body)
    )


@pytest.mark.parametrize('coordinates', [0, 1, 3, 15])
@pytest.mark.parametrize('names', [(), (b'',), (b'Red', b'Blue'), (b'Same', b'Same')])
def test_named_color_record_counts_and_optional_coordinates(coordinates: int, names: tuple[bytes, ...]) -> None:
    validate_named_colors(_named(coordinates, names))


def test_named_colors_preserve_flag_bits_special_ascii_and_unused_name_bytes() -> None:
    data = _named(0, (b'Tab\tName', b'Line\nName'))
    data = replace_u32(data, 8, 0xA5A50003)  # Reserved-for-ICC usage does not specify a zero value.
    data = data[:20] + b'P\0' + b'\xff' * 30 + data[52:]
    validate_named_colors(data)


@pytest.mark.parametrize(
    ('offset', 'damage'),
    [
        (0, 'header'),
        (4, 'reserved'),
        (12, 'count'),
        (16, 'coordinates'),
        (20, 'terminator'),
        (52, 'terminator'),
        (84, 'terminator'),
        (20, 'high_bit'),
        (52, 'high_bit'),
        (84, 'high_bit'),
        (0, 'short_record'),
        (0, 'extra_record'),
    ],
)
def test_named_color_bad_sizes_and_name_fields(offset: int, damage: str) -> None:
    data = _named()
    if damage == 'header':
        data = data[:83]
    elif damage == 'reserved':
        data = replace_u32(data, offset, 1)
    elif damage in ('count', 'coordinates'):
        data = replace_u32(data, offset, 0xFFFFFFFF)
    elif damage == 'terminator':
        data = data[:offset] + b'A' * 32 + data[offset + 32 :]
    elif damage == 'high_bit':
        data = data[:offset] + b'\x80' + data[offset + 1 :]
    elif damage == 'short_record':
        data = data[:-1]
    else:
        data += bytes(1)
    with pytest.raises(PngValidationError, match='ICC'):
        validate_named_colors(data)


@pytest.mark.parametrize(
    'records',
    [
        [],
        [(_description(), _description())],
        [(localized_text(), localized_text())],
        [(_description(b'A'), localized_text('B'))],
        [(localized_text('A'), _description(b'B'))],
        [(localized_text('A', shared=True), localized_text('PNG\U0001f600'))],
        [(_description(b'Maker', unicode_text=True), _description(b'Model', unicode_text=True))],
        [(_description(b'One'), _description(b'Two')), (localized_text('Three'), localized_text())],
    ],
)
def test_profile_sequence_embedded_text_types_and_unaligned_boundaries(records: list[tuple[bytes, bytes]]) -> None:
    # No padding is inserted between descriptions or records, even at odd offsets.
    validate_profile_sequence(_sequence(records))


@pytest.mark.parametrize(
    'damage',
    [
        'header',
        'reserved',
        'count',
        'fixed_header',
        'missing_model',
        'description_reserved',
        'ascii_count',
        'ascii_terminator',
        'unicode_count',
        'script_count',
        'extra_bytes',
    ],
)
def test_profile_sequence_legacy_description_bounds(damage: str) -> None:
    data = _sequence([(_description(), _description())])
    if damage == 'header':
        data = data[:11]
    elif damage == 'reserved':
        data = replace_u32(data, 4, 1)
    elif damage == 'count':
        data = replace_u32(data, 8, 0xFFFFFFFF)
    elif damage == 'fixed_header':
        # A legal first record followed by an incomplete second fixed header.
        data = replace_u32(data, 8, 2) + bytes(19)
    elif damage == 'missing_model':
        data = data[:-91]
    elif damage == 'description_reserved':
        data = replace_u32(data, 36, 1)
    elif damage == 'ascii_count':
        data = replace_u32(data, 40, 0xFFFFFFFF)
    elif damage == 'ascii_terminator':
        data = data[:44] + b'A' + data[45:]
    elif damage == 'unicode_count':
        data = replace_u32(data, 49, 0xFFFFFFFF)
    elif damage == 'script_count':
        data = data[:55] + bytes((68,)) + data[56:]
    else:
        data += bytes(4)
    with pytest.raises(PngValidationError, match='ICC'):
        validate_profile_sequence(data)


@pytest.mark.parametrize('damage', ['header', 'count', 'stride', 'string_offset', 'odd_length', 'utf16'])
def test_profile_sequence_multilingual_description_bounds(damage: str) -> None:
    maker = localized_text('Maker', shared=True)
    if damage == 'header':
        maker = maker[:12]
    elif damage == 'count':
        maker = replace_u32(maker, 8, 0xFFFFFFFF)
    elif damage == 'stride':
        maker = replace_u32(maker, 12, 11)
    elif damage == 'string_offset':
        maker = replace_u32(maker, 24, 0xFFFFFFFF)
    elif damage == 'odd_length':
        maker = replace_u32(maker, 20, 3)
    else:
        maker = maker[:-2] + b'\xd8\0'
    data = _sequence([(maker, localized_text())])
    with pytest.raises(PngValidationError, match='ICC'):
        validate_profile_sequence(data)


def test_profile_sequence_unknown_description_encoding_is_reported() -> None:
    data = _sequence([(b'zzzz' + bytes(12), localized_text())])
    with pytest.raises(PngUnsupportedError, match='embedded description type'):
        validate_profile_sequence(data)


@pytest.mark.parametrize(
    'descriptions',
    [
        (),
        (localized_text(),),
        (localized_text('A'),),
        (localized_text('Model', shared=True), localized_text('PNG\U0001f600')),
    ],
)
@pytest.mark.parametrize('padding', [False, True])
@pytest.mark.parametrize('identifier', [bytes(16), bytes(range(16))])
def test_profile_identifier_records_and_optional_final_padding(
    descriptions: tuple[bytes, ...],
    padding: bool,
    identifier: bytes,
) -> None:
    validate_profile_identifiers(_identifiers(descriptions, identifier=identifier, padding=padding))


@pytest.mark.parametrize('order', [(0, 1), (1, 0), (0, 0, 1, 0), (1, 0, 1, 0)])
def test_profile_identifiers_allow_shared_records_and_storage_order(order: tuple[int, ...]) -> None:
    validate_profile_identifiers(_identifiers((localized_text('One'), localized_text('Two')), order=order))


def test_profile_identifier_multilingual_extended_stride() -> None:
    description = localized_text('Model')
    description = replace_u32(replace_u32(description, 12, 16), 24, 32)
    description = description[:28] + b'FUTR' + description[28:]
    validate_profile_identifiers(_identifiers((description,)))


@pytest.mark.parametrize(
    'damage',
    [
        'header',
        'reserved',
        'count',
        'table',
        'offset_table',
        'offset_unaligned',
        'offset_outside',
        'size_short',
        'size_cut',
        'size_outside',
        'description_type',
        'description_reserved',
        'description_count',
        'description_stride',
        'string_offset',
        'string_odd_length',
        'string_utf16',
        'padding',
    ],
)
def test_profile_identifier_position_and_description_errors(damage: str) -> None:
    data = _identifiers((localized_text('A'),))
    offset, size = unpack_from('>II', data, 12)
    description = offset + 16
    if damage == 'header':
        data = data[:11]
    elif damage == 'reserved':
        data = replace_u32(data, 4, 1)
    elif damage == 'count':
        data = replace_u32(data, 8, 0xFFFFFFFF)
    elif damage == 'table':
        data = data[:19]
    elif damage == 'offset_table':
        data = replace_u32(data, 12, 12)
    elif damage == 'offset_unaligned':
        data = replace_u32(data, 12, offset + 1)
    elif damage == 'offset_outside':
        data = replace_u32(data, 12, 0xFFFFFFFC)
    elif damage == 'size_short':
        data = replace_u32(data, 16, 31)
    elif damage == 'size_cut':
        data = replace_u32(data, 16, 32)
    elif damage == 'size_outside':
        data = replace_u32(data, 16, 0xFFFFFFFF)
    elif damage == 'description_type':
        data = data[:description] + b'desc' + data[description + 4 :]
    elif damage == 'description_reserved':
        data = replace_u32(data, description + 4, 1)
    elif damage == 'description_count':
        data = replace_u32(data, description + 8, 0xFFFFFFFF)
    elif damage == 'description_stride':
        data = replace_u32(data, description + 12, 11)
    elif damage == 'string_offset':
        data = replace_u32(data, description + 24, 0xFFFFFFFF)
    elif damage == 'string_odd_length':
        data = replace_u32(data, description + 20, 1)
    elif damage == 'string_utf16':
        data = data[: offset + size - 2] + b'\xd8\0' + data[offset + size :]
    else:
        data = data[: offset + size] + b'\x01' + data[offset + size + 1 :]
    with pytest.raises(PngValidationError, match='ICC'):
        validate_profile_identifiers(data)


def test_profile_identifier_strings_cannot_escape_into_another_record() -> None:
    data = _identifiers((localized_text('First'), localized_text('Second')))
    first_offset, first_size = unpack_from('>II', data, 12)
    (second_offset,) = unpack_from('>I', data, 20)
    # Point at the second record's valid string, still within the whole psid.
    target = second_offset + 16 + 28
    description = first_offset + 16
    data = replace_u32(data, description + 24, target - description)
    assert target + 10 <= len(data)
    assert target >= first_offset + first_size
    with pytest.raises(PngValidationError, match='multilingual string'):
        validate_profile_identifiers(data)


def test_profile_identifiers_require_padding_between_stored_records() -> None:
    data = _identifiers((localized_text('One'), localized_text('Second')), identifier=bytes(16))
    offset, size = unpack_from('>II', data, 12)
    (second_offset,) = unpack_from('>I', data, 20)
    assert second_offset - (offset + size) == 2
    # This packed layout was independently observed in a local LittleCMS
    # writer. ICC.1:2022 10.20 explicitly requires aligned record starts.
    packed = data[: offset + size] + data[second_offset:]
    packed = replace_u32(packed, 20, offset + size)
    with pytest.raises(PngValidationError, match='psid record offset'):
        validate_profile_identifiers(packed)
    bad_padding = data[: offset + size] + b'\1' + data[offset + size + 1 :]
    with pytest.raises(PngValidationError, match='psid record alignment padding'):
        validate_profile_identifiers(bad_padding)


@pytest.mark.parametrize('version', [2, 4])
@pytest.mark.parametrize('tag', [b'ncl2', b'pseq', b'psid', b'clrt'])
def test_profile_record_tags_pass_complete_profile_checks(
    icc_profile_bytes: bytes, v4_profile: bytes, version: int, tag: bytes
) -> None:
    profile = icc_profile_bytes if version == 2 else v4_profile
    text = _description(b'Model') if version == 2 else localized_text('Model')
    payload = _named() if tag == b'ncl2' else _sequence([(text, text)])
    if tag == b'psid':
        payload = _identifiers((localized_text('Model'),))
    elif tag == b'clrt':
        payload = _colorants((b'Red', b'Green', b'Blue'))
    PngIccProfile('Record layout vector', append_tag(profile, tag, payload)).validate_profile_tags()


def test_v4_profile_identifier_tag_requires_its_registered_type(v4_profile: bytes) -> None:
    profile = v4_profile
    profile = append_tag(profile, b'psid', localized_text('Wrong tag type'))
    with pytest.raises(PngValidationError, match='invalid tag type'):
        PngIccProfile('Identifier type vector', profile).validate_profile_tags()


def test_private_tag_with_identifier_type_checks_its_records(icc_profile_bytes: bytes) -> None:
    payload = replace_u32(_identifiers((localized_text('Model'),)), 12, 0xFFFFFFFC)
    profile = append_tag(icc_profile_bytes, b'priv', payload)
    with pytest.raises(PngValidationError, match='psid'):
        PngIccProfile('Private identifier vector', profile).validate_profile_tags()


@pytest.mark.parametrize('representation', ['image', 'document'])
@pytest.mark.parametrize('tag', [b'ncl2', b'pseq', b'psid', b'clrt'])
@pytest.mark.parametrize('damaged', [False, True])
def test_icc_record_roundtrip_and_write_protection(
    icc_profile_bytes: bytes,
    png_suite_dir: Path,
    tmp_path: Path,
    representation: str,
    tag: bytes,
    damaged: bool,
) -> None:
    payload = _named() if tag == b'ncl2' else _sequence([(_description(), localized_text('Model'))])
    if tag == b'psid':
        payload = _identifiers((localized_text('Model'),))
    elif tag == b'clrt':
        payload = _colorants((b'Red', b'Green', b'Blue'))
    if damaged:
        payload = replace_u32(payload, 12 if tag == b'ncl2' else 8, 0xFFFFFFFF)
    profile = append_tag(icc_profile_bytes, tag, payload)
    image = PngImage.load(png_suite_dir.joinpath('basn2c08.png'))
    image.metadata.append(PngIccProfile('Record layout vector', profile))
    document = image.to_document()
    raw = b'\x89PNG\r\n\x1a\n' + b''.join(chunk.dump_to_bytes() for chunk in document.chunks)
    restored = PngImage.parse(raw)
    assert restored.find_metadata(b'iCCP')[0].profile == profile
    result = restored if representation == 'image' else PngDocument.parse(raw)
    if not damaged:
        written = PngImage.parse(result.dump_to_bytes())
        assert written.bitmap == image.bitmap
        assert written.find_metadata(b'iCCP')[0].profile == profile
        return
    stream = BytesIO(b'unchanged')
    with pytest.raises(PngValidationError, match='ICC'):
        result.dump(stream)
    assert stream.getvalue() == b'unchanged'
    target = tmp_path.joinpath('existing.png')
    target.write_bytes(b'unchanged')
    with pytest.raises(PngValidationError, match='ICC'):
        result.save(target)
    assert target.read_bytes() == b'unchanged'

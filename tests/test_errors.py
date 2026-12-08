import pickle
from collections.abc import Callable
from copy import copy, deepcopy

import pytest

from png import PngCrcError, PngLimitError


@pytest.fixture(
    params=[
        pytest.param((PngLimitError, ('max_pixels', 10, 20)), id='limit'),
        pytest.param((PngCrcError, (b'IDAT', 1, 2)), id='crc'),
    ]
)
def error(request: pytest.FixtureRequest) -> PngLimitError | PngCrcError:
    error_type, args = request.param
    result = error_type(*args)
    result.__dict__['details'] = {'files': ['source.png']}
    result.add_note('while reading source.png')
    return result


def _assert_restored(error: PngLimitError | PngCrcError, restored: PngLimitError | PngCrcError) -> None:
    assert restored is not error
    assert type(restored) is type(error)
    assert restored.args == error.args
    assert str(restored) == str(error)
    assert vars(restored) == vars(error)


@pytest.mark.parametrize('restore', [copy, deepcopy], ids=['copy', 'deepcopy'])
@pytest.mark.parametrize('edited', [False, True], ids=['original', 'edited'])
def test_copy_structured_error(
    error: PngLimitError | PngCrcError,
    restore: Callable[[PngLimitError | PngCrcError], PngLimitError | PngCrcError],
    edited: bool,
) -> None:
    if edited:
        error.actual += 1
        error.args = ('custom error message',)
    restored = restore(error)
    _assert_restored(error, restored)
    if restore is copy:
        assert restored.__dict__['details'] is error.__dict__['details']
    else:
        assert restored.__dict__['details'] is not error.__dict__['details']
        restored.__dict__['details']['files'].append('another.png')
        assert error.__dict__['details']['files'] == ['source.png']


@pytest.mark.parametrize('protocol', range(pickle.HIGHEST_PROTOCOL + 1))
@pytest.mark.parametrize('edited', [False, True], ids=['original', 'edited'])
def test_pickle_structured_error(error: PngLimitError | PngCrcError, protocol: int, edited: bool) -> None:
    if edited:
        error.actual += 1
        error.args = ('custom error message',)
    restored = pickle.loads(pickle.dumps(error, protocol=protocol))
    _assert_restored(error, restored)
    assert restored.__dict__['details'] is not error.__dict__['details']

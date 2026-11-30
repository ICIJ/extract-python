import json
import sys
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

from pympler import asizeof
from sympy.testing.runtests_pytest import pytest

from extract_core import InputDoc, InputPages, ResultBuffer, SupportedExt


class _TestResultBuffer(ResultBuffer):
    @property
    def current_size(self) -> int:
        return self._current_size

    @property
    def root(self) -> Path:
        return self._root


def _json_save(obj: Any, path: Path) -> None:
    path.write_text(json.dumps(obj))


def _json_load(path: Path) -> Any:
    return json.loads(path.read_text())


def test_result_buffer_in_memory() -> None:
    # Given
    max_size_bytes = sys.maxsize
    save_fn = MagicMock()
    load_fn = MagicMock()
    buffer = _TestResultBuffer(
        max_size_bytes=max_size_bytes, save_fn=save_fn, load_fn=load_fn
    )
    doc_idx = 0
    first = InputPages(
        doc=InputDoc(ext=SupportedExt.PDF, path=Path(""), n_pages=2),
        doc_idx=doc_idx,
        page_range=(0, 1),
    )
    last = InputPages(
        doc=InputDoc(ext=SupportedExt.PDF, path=Path(""), n_pages=2),
        doc_idx=doc_idx,
        page_range=(1, 2),
    )
    # When
    with buffer:
        buffer.add(first, 0)
        buffer.add(last, -1)
        # Then
        assert buffer.current_size == 64
        assert buffer.is_complete(doc_idx)
        all_res = buffer.pop_complete(doc_idx)
        assert all_res == [0, -1]
        assert buffer.current_size == 0


def test_result_buffer_offload_on_fs() -> None:
    # Given
    first_res = 1
    max_size_bytes = asizeof.asizeof(first_res) + 1

    save_fn = MagicMock(side_effect=_json_save)
    load_fn = MagicMock(side_effect=_json_load)
    buffer = _TestResultBuffer(
        max_size_bytes=max_size_bytes, save_fn=save_fn, load_fn=load_fn
    )
    doc_idx = 0
    first = InputPages(
        doc=InputDoc(ext=SupportedExt.PDF, path=Path(""), n_pages=2),
        doc_idx=doc_idx,
        page_range=(0, 1),
    )
    last = InputPages(
        doc=InputDoc(ext=SupportedExt.PDF, path=Path(""), n_pages=2),
        doc_idx=doc_idx,
        page_range=(1, 2),
    )
    # When
    with buffer:
        buffer.add(first, 0)
        save_fn.assert_not_called()
        buffer.add(last, -1)
        save_fn.assert_called_once()
        # Then
        assert buffer.current_size == 32
        assert buffer.is_complete(doc_idx)
        all_res = buffer.pop_complete(doc_idx)
        assert all_res == [0, -1]
        assert buffer.current_size == 0
    assert not buffer.root.exists()


def test_result_buffer_offload_on_fs_should_preserve_root(tmpdir: Path) -> None:
    # Given
    root = Path(tmpdir)
    max_size_bytes = 0
    buffer = _TestResultBuffer(
        max_size_bytes=max_size_bytes, save_fn=_json_save, load_fn=_json_load, root=root
    )
    # When
    with buffer:
        pass
    assert buffer.root.exists()


def test_result_buffer_raise_for_inconsistent_state() -> None:
    # Given
    max_size_bytes = 0
    pages = InputPages(
        doc=InputDoc(ext=SupportedExt.PDF, path=Path(""), n_pages=2),
        doc_idx=0,
        page_range=(0, 1),
    )
    buffer = _TestResultBuffer(
        max_size_bytes=max_size_bytes, save_fn=_json_save, load_fn=_json_load
    )
    # When/Then
    expected = (
        "inconsistent state, type is a context manager, call __enter__ before using it"
    )
    with pytest.raises(ValueError, match=expected):
        buffer.add(pages, 0)

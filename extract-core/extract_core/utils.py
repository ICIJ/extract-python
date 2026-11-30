import logging
import shutil
import uuid
from collections import defaultdict
from collections.abc import Callable
from pathlib import Path
from tempfile import TemporaryDirectory
from types import TracebackType
from typing import Self

from pympler import asizeof

from .objects import InputPages

logger = logging.getLogger(__name__)


class ResultBuffer[R]:
    def __init__(
        self,
        max_size_bytes: int,
        save_fn: Callable[[R, Path], None],
        *,
        load_fn: Callable[[Path], R],
        root: Path | None = None,
    ):
        self._max_bytes = max_size_bytes
        self._save_fn = save_fn
        self._load_fn = load_fn
        self._tmp_dir = None
        if root is None:
            self._tmp_dir = TemporaryDirectory()
            root = Path(self._tmp_dir.name)
        self._root = root
        self.__fs_buffer_path = None
        self._mem_buffer: dict[int, list[R | Path]] = defaultdict(list)
        self._missing_pages: dict[int, int] = dict()
        self._current_size: int = 0

    def __enter__(self) -> Self:
        if self._tmp_dir is not None:
            self._tmp_dir.__enter__()
        self.__fs_buffer_path = self._root / uuid.uuid4().hex
        self.__fs_buffer_path.mkdir()
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        if self._mem_buffer or self._missing_pages:
            logger.warning("closing an non empty buffer")
        if self._tmp_dir is not None:
            self._tmp_dir.__exit__(exc_type, exc_val, exc_tb)
        if self._fs_buffer_path.exists():
            shutil.rmtree(self._fs_buffer_path)
        self._mem_buffer = dict()
        self._missing_pages = dict()

    @property
    def _fs_buffer_path(self) -> Path:
        if not self.__fs_buffer_path:
            msg = (
                f"inconsistent state, {ResultBuffer.__class__.__name__} is a context"
                f" manager, call __enter__ before using it"
            )
            raise ValueError(msg)
        return self.__fs_buffer_path

    def add(self, processed: InputPages, result: R) -> bool:
        size = asizeof.asizeof(result)
        if self._current_size + size > self._max_bytes:
            path = self._page_path(processed.doc_idx)
            self._save_fn(result, path)
            result = path
        else:
            self._current_size += size
        self._mem_buffer[processed.doc_idx].append(result)
        if processed.doc_idx not in self._missing_pages:
            self._missing_pages[processed.doc_idx] = processed.doc.n_pages
        self._missing_pages[processed.doc_idx] -= processed.n_pages
        return self.is_complete(processed.doc_idx)

    def is_complete(self, doc: int) -> bool:
        return self._missing_pages[doc] == 0

    def pop_complete(self, doc: int) -> list[R]:
        if not self.is_complete(doc):
            raise ValueError(f"{doc} is incomplete")
        pages = self._mem_buffer.pop(doc)
        self._missing_pages.pop(doc)
        for i, page in enumerate(pages):
            if isinstance(page, Path):
                page = self._load_fn(page)  # noqa: PLW2901
            else:
                self._current_size -= asizeof.asizeof(page)
            pages[i] = page
        return pages

    def _page_path(self, doc_id: int) -> Path:
        pages = self._mem_buffer[doc_id]
        return self._fs_buffer_path / f"doc-{doc_id}-pages-{len(pages)}"

    def __len__(self) -> int:
        return len(self._mem_buffer)


class PlaceholderBuffer[R](ResultBuffer[R]):
    def __init__(self):
        pass

    def __enter__(self) -> Self:
        raise NotImplementedError()

    def add(self, processed: InputPages, result: R) -> bool:
        raise NotImplementedError()

    def is_complete(self, doc: int) -> bool:
        raise NotImplementedError()

    def pop_complete(self, doc: int) -> list[R]:
        raise NotImplementedError()


def all_subclasses[T](cls: type[T]) -> set[type[T]]:
    return set(cls.__subclasses__()).union(
        [s for c in cls.__subclasses__() for s in all_subclasses(c)]
    )

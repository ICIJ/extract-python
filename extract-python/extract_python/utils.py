import asyncio
import itertools
import logging
import os
from collections import defaultdict, deque
from collections.abc import (
    AsyncGenerator,
    AsyncIterable,
    Awaitable,
    Callable,
    Coroutine,
    Generator,
    Iterable,
    Iterator,
)
from contextlib import asynccontextmanager, contextmanager
from copy import copy
from functools import wraps
from itertools import tee
from pathlib import Path, PurePath
from typing import Any, BinaryIO, Protocol

from extract_core import Error, InputDoc, InputPages, Pages, Result, Status

logger = logging.getLogger(__name__)


def map_and_preserve[I, R](
    fn: Callable[[Iterable[I]], Iterator[R]], inputs: Iterable[I]
) -> tuple[Iterable[I], Iterator[R]]:
    save_inputs, function_inputs = tee(inputs)
    outputs = iter(fn(function_inputs))
    return save_inputs, outputs


def path_to_artifacts_dirname(path: PurePath, sep: str = "_") -> str:
    dirname = f"{path.name[: -len(path.suffix)]}"
    ext = path.suffix
    if ext:
        dirname += sep + ext[1:]
    return dirname


class DocProcessingFn(Protocol):
    def __call__(self, doc: InputDoc, *arg, **kwargs) -> Result: ...


def report_recoverable_errors(
    recoverable_errors: tuple[type[Exception], ...] = tuple(),
) -> Callable[[DocProcessingFn], DocProcessingFn]:
    def make_decorator(f: DocProcessingFn) -> DocProcessingFn:
        @wraps(f)
        def wrapped(doc: InputDoc, *args, **kwargs) -> Result:
            try:
                return f(doc, *args, **kwargs)
            except recoverable_errors as e:
                error = Error.from_exception(e)
                return Result(
                    input=doc, status=Status.FAILURE, errors=[error], output=None
                )

        return wrapped

    return make_decorator


@contextmanager
def chdir(path: Path) -> Generator[None]:
    cwd = Path.cwd()
    try:
        os.chdir(path)
        yield
    finally:
        os.chdir(cwd)


@contextmanager
def reset_env() -> Generator[None]:
    old_env = copy(dict(os.environ))
    try:
        yield
    finally:
        os.environ.clear()
        os.environ.update(old_env)


def write_pages(pages: Iterable[str], page_sep: str, out: BinaryIO) -> Pages:
    pages_byte_sizes = []
    pages = iter(pages)
    content = None
    for p in pages:
        if content:
            pages_byte_sizes.append(out.write((content + page_sep).encode()))
        content = p
    if content:
        pages_byte_sizes.append(out.write(content.encode()))
    return Pages.from_pages_bytes_sizes(pages_byte_sizes)


def chunk_docs(
    docs: Iterable[InputDoc], page_batch_size: int, *, offset: int = 0
) -> Iterable[InputPages]:
    for doc_i, doc in enumerate(docs):
        doc_idx = offset + doc_i
        if doc.n_pages >= page_batch_size:
            yield doc.to_all_pages(doc_idx)
            continue
        for i in range(0, doc.n_pages, page_batch_size):
            start = i
            end = min(start + page_batch_size, doc.n_pages)
            rng = (start, end)
            pages = InputPages(doc=doc, doc_idx=doc_idx, page_range=rng)
            yield pages


class UsageTracker:
    def __init__(self):
        self._usages = defaultdict(int)
        self._lock = asyncio.Lock()
        self._is_free = dict()

    @asynccontextmanager
    async def track(self, obj: Any) -> AsyncGenerator[None]:
        await self.acquire(obj)
        try:
            yield
        finally:
            await self.release(obj)

    async def acquire(self, obj: Any) -> None:
        key = _obj_key(obj)
        async with self._lock:
            if key not in self._is_free:
                self._is_free[key] = asyncio.Event()
            self._usages[key] += 1

    async def release(self, obj: Any) -> None:
        key = _obj_key(obj)
        async with self._lock:
            self._usages[key] -= 1
            if self._usages[key] == 0:
                self._is_free[key].set()

    async def wait_until_free(self, obj: Any) -> None:
        await self._is_free[_obj_key(obj)].wait()


def _obj_key(obj: Any) -> int:
    return id(obj)


# The converter process page_batch_size in parallel (GPU sees page_batch_size batches).
#
# The batching tradeoff is: avoid calling convert_all to many times vs. releasing the
# GIL often enough.
#
# Calling convert_all to many times on the same doc results in overhead. Each time we
# call the function, we create a doc processing backend + reload the doc.
#
# On the other hand we have to use a reasonable max_page_batches otherwise we process
# all the stream in a single call and take the risk to lock the GIL for too long. Some
# docling ops are sadly not async (numpy or torch inference are, but document loading
# and conversion aren't, so the asyncio.to_thread is not helping)
def batch_per_pages(
    docs: Iterable[InputDoc],
    page_batch_size: int,
    *,
    max_page_batches: int,
    chunk_size: int = 1000,
) -> Iterable[tuple[InputPages]]:
    # convert_all only accept to process docs on the exact same page_range
    #
    # We collect by chunk to avoid collecting too many inputs, input docs are
    # lightweight anyway so memory impact should stay limited
    #
    # Additionally, results can be output unordered and partial results are buffered
    # it's OK to process doc pages unordered.
    # TODO: if it's not OK to sort because inputs is l
    max_pages = page_batch_size * max_page_batches
    docs = itertools.batched(docs, chunk_size, strict=False)
    for chunk in docs:
        short_docs = (d for d in chunk if d.n_pages <= max_pages)
        long_docs = (d for d in chunk if d.n_pages > max_pages)
        # Bin fill for docs smaller than max_pages
        offset = yield from _bin_fill(short_docs, max_pages=max_pages)
        # otherwise we just yield chunks of max_pages except the last chunk which is
        # grouped by page_range
        yield from _by_page_ranges(long_docs, max_pages=max_pages, offset=offset)


def _bin_fill(
    docs: Iterable[InputDoc], max_pages: int, offset: int = 0
) -> Generator[tuple[InputPages], None, int]:
    bins = defaultdict(deque)
    doc_idx = offset
    for doc in docs:
        if doc.n_pages > max_pages:
            msg = f"expected docs to have <= {max_pages} pages"
            raise ValueError(msg)
        pages = InputPages(doc=doc, doc_idx=doc_idx)
        doc_idx += 1
        available_space = (s for s in sorted(bins.keys()) if doc.n_pages <= s)
        available_space = next(available_space, max_pages)
        selected = bins[available_space]
        selected = selected.pop() if selected else []
        selected.append(pages)
        available_space -= doc.n_pages
        if available_space == 0:
            yield tuple(selected)
            continue
        bins[available_space].append(selected)
    for range_bins in bins.values():
        for b in range_bins:
            yield tuple(b)
    return doc_idx


def _by_page_ranges(
    docs: Iterable[InputDoc], max_pages: int, offset: int = 0
) -> Generator[tuple[InputPages], None, int]:
    by_range = defaultdict(list)
    doc_idx = offset
    for doc in docs:
        if doc.n_pages < max_pages:
            msg = f"expected docs to have >= {max_pages} pages"
            raise ValueError(msg)

        for i in range(0, doc.n_pages, max_pages):
            start = i
            end = min(start + max_pages, doc.n_pages)
            rng = (start, end)
            rng_size = end - start
            alone_in_batch = rng_size == max_pages
            pages = InputPages(doc=doc, doc_idx=doc_idx, page_range=rng)
            if alone_in_batch:
                yield (pages,)
                continue
            by_range[rng].append(pages)
            is_complete = len(by_range[rng]) == (max_pages // rng_size)
            if is_complete:
                yield tuple(by_range.pop(rng))
        doc_idx += 1
    for v in by_range.values():
        yield tuple(v)
    return doc_idx


async def publish_and_consume[R](
    publisher: Coroutine[Any, Any, Any], *, consumer: AsyncIterable[R]
) -> AsyncIterable[R]:
    # Publish and consume concurrently
    logger.debug("starting publish and consume")
    publish_t = asyncio.create_task(publisher)
    sentinel = object()
    consume_t = asyncio.create_task(anext(consumer, sentinel))
    awaited = [publish_t, consume_t]
    while awaited:
        done, pending = await asyncio.wait(awaited, return_when=asyncio.FIRST_COMPLETED)
        for d in done:
            # Stop everything case of exception
            exc = d.exception()
            if exc:
                for p in pending:
                    p.cancel()
                raise exc
        if publish_t in done:
            awaited = [t for t in awaited if t is not publish_t]
        if consume_t in done:
            res = consume_t.result()
            if res is sentinel:
                awaited = [t for t in awaited if t is not consume_t]
            else:
                yield res
                awaited = [t for t in awaited if t is not consume_t]
                consume_t = asyncio.create_task(anext(consumer, sentinel))
                awaited.append(consume_t)
    logger.debug("done with publish and consume !")


async def _run_with_concurrency(
    aws: Iterable[Coroutine | asyncio.Future], max_concurrency: int
) -> AsyncGenerator:
    max_concurrency = asyncio.Semaphore(max_concurrency)
    aws = (_run_with_semaphore(aw, max_concurrency) for aw in aws)
    async for res in asyncio.as_completed(aws):
        yield await res


async def _run_with_semaphore[T](
    aws: Awaitable[T] | asyncio.Future, sem: asyncio.Semaphore
) -> T:
    async with sem:
        return await aws

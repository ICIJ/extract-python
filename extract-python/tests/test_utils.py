from io import BytesIO
from pathlib import Path

import pytest
from extract_core import InputDoc, InputPages, SupportedExt

from extract_python.utils import batch_per_pages, write_pages


def _read_page(doc: BytesIO, start: int, *, end: int) -> str:
    doc.seek(start)
    return doc.read(end - start).decode("utf-8")


_MD_DOC_0 = """
# First page
content
<div style="page-break-after: always;"></div>
# Second page
content
<div style="page-break-after: always;"></div>
# Third page
content"""

_MD_DOC_0_PAGE_0 = """
# First page
content"""

_MD_DOC_0_PAGE_1 = """
# Second page
content"""

_MD_DOC_0_PAGE_2 = """
# Third page
content"""


@pytest.mark.parametrize(
    ("pages", "page_sep", "expected_n_pages", "expected_page_contents"),
    [
        ([], '\n<div style="page-break-after: always;"></div>\n', 0, []),
        (
            [_MD_DOC_0_PAGE_0],
            '\n<div style="page-break-after: always;"></div>\n',
            1,
            [_MD_DOC_0_PAGE_0],
        ),
        (
            [_MD_DOC_0_PAGE_0, _MD_DOC_0_PAGE_1, _MD_DOC_0_PAGE_2],
            '\n<div style="page-break-after: always;"></div>\n',
            3,
            [
                f'{_MD_DOC_0_PAGE_0}\n<div style="page-break-after: always;"></div>\n',
                f'{_MD_DOC_0_PAGE_1}\n<div style="page-break-after: always;"></div>\n',
                f"{_MD_DOC_0_PAGE_2}",
            ],
        ),
        (
            [_MD_DOC_0_PAGE_0, _MD_DOC_0_PAGE_1, _MD_DOC_0_PAGE_2],
            "\n\n",
            3,
            [
                f"{_MD_DOC_0_PAGE_0}\n\n",
                f"{_MD_DOC_0_PAGE_1}\n\n",
                f"{_MD_DOC_0_PAGE_2}",
            ],
        ),
        (
            [_MD_DOC_0_PAGE_0, _MD_DOC_0_PAGE_1, _MD_DOC_0_PAGE_2],
            "",
            3,
            [f"{_MD_DOC_0_PAGE_0}", f"{_MD_DOC_0_PAGE_1}", f"{_MD_DOC_0_PAGE_2}"],
        ),
    ],
)
def test_write_pages(
    pages: list[str],
    page_sep: str,
    expected_n_pages: int,
    expected_page_contents: list[str],
) -> None:
    # Given
    output = BytesIO()
    # When
    written_pages = write_pages(pages, page_sep, out=output)
    # Then
    assert written_pages.total == expected_n_pages
    byte_ranges = written_pages.byte_ranges
    assert len(byte_ranges) == len(expected_page_contents)
    for byte_range, expected_content in zip(
        byte_ranges, expected_page_contents, strict=True
    ):
        start, end = byte_range
        page = _read_page(output, start, end=end)
        assert page == expected_content


def test_batch_per_pages_should_yield_short_docs_first() -> None:
    # Given
    page_batch_size = 3
    max_page_batches = 2
    docs = [
        InputDoc(ext=SupportedExt.PDF, path=Path("0"), n_pages=8),
        InputDoc(ext=SupportedExt.PDF, path=Path("1"), n_pages=6),
    ]
    # When
    batches = list(
        batch_per_pages(docs, page_batch_size, max_page_batches=max_page_batches)
    )
    # Then
    expected_batches = [
        (
            InputPages(
                doc=InputDoc(ext=SupportedExt.PDF, path=Path("1"), n_pages=6), doc_idx=0
            ),
        ),
        (
            InputPages(
                doc=InputDoc(ext=SupportedExt.PDF, path=Path("0"), n_pages=8),
                doc_idx=1,
                page_range=(0, 6),
            ),
        ),
        (
            InputPages(
                doc=InputDoc(ext=SupportedExt.PDF, path=Path("0"), n_pages=8),
                doc_idx=1,
                page_range=(6, 8),
            ),
        ),
    ]
    assert batches == expected_batches


def test_batch_per_pages_should_bin_short_docs() -> None:
    # Given
    page_batch_size = 3
    max_page_batches = 2
    docs = [
        InputDoc(ext=SupportedExt.PDF, path=Path("0"), n_pages=3),
        InputDoc(ext=SupportedExt.PDF, path=Path("1"), n_pages=4),
        InputDoc(ext=SupportedExt.PDF, path=Path("2"), n_pages=5),
        InputDoc(ext=SupportedExt.PDF, path=Path("3"), n_pages=2),
        InputDoc(ext=SupportedExt.PDF, path=Path("4"), n_pages=1),
    ]
    # When
    batches = list(
        batch_per_pages(docs, page_batch_size, max_page_batches=max_page_batches)
    )
    # Then
    expected_batches = [
        (
            InputPages(
                doc=InputDoc(ext=SupportedExt.PDF, path=Path("1"), n_pages=4), doc_idx=1
            ),
            InputPages(
                doc=InputDoc(ext=SupportedExt.PDF, path=Path("3"), n_pages=2), doc_idx=3
            ),
        ),
        (
            InputPages(
                doc=InputDoc(ext=SupportedExt.PDF, path=Path("2"), n_pages=5), doc_idx=2
            ),
            InputPages(
                doc=InputDoc(ext=SupportedExt.PDF, path=Path("4"), n_pages=1),
                doc_idx=4,
            ),
        ),
        (
            InputPages(
                doc=InputDoc(ext=SupportedExt.PDF, path=Path("0"), n_pages=3), doc_idx=0
            ),
        ),
    ]
    assert batches == expected_batches


def test_batch_per_pages_should_group_long_docs_by_page_ranges() -> None:
    # Given
    page_batch_size = 4
    max_page_batches = 2
    docs = [
        InputDoc(ext=SupportedExt.PDF, path=Path("0"), n_pages=12),
        InputDoc(ext=SupportedExt.PDF, path=Path("1"), n_pages=11),
        InputDoc(ext=SupportedExt.PDF, path=Path("2"), n_pages=12),
        InputDoc(ext=SupportedExt.PDF, path=Path("3"), n_pages=11),
        InputDoc(ext=SupportedExt.PDF, path=Path("4"), n_pages=9),
        InputDoc(ext=SupportedExt.PDF, path=Path("5"), n_pages=10),
    ]
    # When
    batches = list(
        batch_per_pages(docs, page_batch_size, max_page_batches=max_page_batches)
    )
    # Then
    expected_batches = [
        (
            InputPages(
                doc=InputDoc(ext=SupportedExt.PDF, path=Path("0"), n_pages=12),
                doc_idx=0,
                page_range=(0, 8),
            ),
        ),
        (
            InputPages(
                doc=InputDoc(ext=SupportedExt.PDF, path=Path("1"), n_pages=11),
                doc_idx=1,
                page_range=(0, 8),
            ),
        ),
        (
            InputPages(
                doc=InputDoc(ext=SupportedExt.PDF, path=Path("2"), n_pages=12),
                doc_idx=2,
                page_range=(0, 8),
            ),
        ),
        (
            InputPages(
                doc=InputDoc(ext=SupportedExt.PDF, path=Path("0"), n_pages=12),
                doc_idx=0,
                page_range=(8, 12),
            ),
            InputPages(
                doc=InputDoc(ext=SupportedExt.PDF, path=Path("2"), n_pages=12),
                doc_idx=2,
                page_range=(8, 12),
            ),
        ),
        (
            InputPages(
                doc=InputDoc(ext=SupportedExt.PDF, path=Path("3"), n_pages=11),
                doc_idx=3,
                page_range=(0, 8),
            ),
        ),
        (
            InputPages(
                doc=InputDoc(ext=SupportedExt.PDF, path=Path("1"), n_pages=11),
                doc_idx=1,
                page_range=(8, 11),
            ),
            InputPages(
                doc=InputDoc(ext=SupportedExt.PDF, path=Path("3"), n_pages=11),
                doc_idx=3,
                page_range=(8, 11),
            ),
        ),
        (
            InputPages(
                doc=InputDoc(ext=SupportedExt.PDF, path=Path("4"), n_pages=9),
                doc_idx=4,
                page_range=(0, 8),
            ),
        ),
        (
            InputPages(
                doc=InputDoc(ext=SupportedExt.PDF, path=Path("5"), n_pages=10),
                doc_idx=5,
                page_range=(0, 8),
            ),
        ),
        (
            InputPages(
                doc=InputDoc(ext=SupportedExt.PDF, path=Path("4"), n_pages=9),
                doc_idx=4,
                page_range=(8, 9),
            ),
        ),
        (
            InputPages(
                doc=InputDoc(ext=SupportedExt.PDF, path=Path("5"), n_pages=10),
                doc_idx=5,
                page_range=(8, 10),
            ),
        ),
    ]
    assert batches == expected_batches

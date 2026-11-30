from abc import ABC, abstractmethod
from collections.abc import AsyncIterable, Iterable
from pathlib import Path
from typing import Self

from icij_common.registrable import RegistrableFromConfig

from extract_core import BasePipelineConfig

from .objects import InputDoc, InputPages, OutputFormat, Result
from .utils import ResultBuffer


class Pipeline[C: BasePipelineConfig](RegistrableFromConfig, ABC):
    def __init__(self, config: C):
        self._config = config.to_device()
        self._device = self._config.device

    @abstractmethod
    async def extract_content(
        self, docs: Iterable[InputDoc], output_format: OutputFormat, output_path: Path
    ) -> AsyncIterable[Result]: ...

    @abstractmethod
    async def extract_pages_content(
        self,
        pages: Iterable[InputPages],
        output_format: OutputFormat,
        output_path: Path,
        buffer: ResultBuffer,
    ) -> AsyncIterable[Result]: ...

    @classmethod
    def _from_config(cls, config: C) -> Self:
        return cls(config)

    @abstractmethod
    def result_buffer(self) -> ResultBuffer: ...

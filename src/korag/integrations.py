"""LangChain 연결: 조각을 Document로, 그리고 한 줄로 쓰는 로더."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Iterator

from langchain_core.document_loaders import BaseLoader
from langchain_core.documents import Document

from .graph import ingest
from .schema import Chunk


def to_documents(chunks: list[Chunk]) -> list[Document]:
    return [Document(page_content=c.text, metadata=dict(c.meta)) for c in chunks]


class KoragLoader(BaseLoader):
    """HWP·HWPX·PDF·PPTX·DOCX·MD를 같은 방식으로 불러오는 LangChain 로더.

        docs = KoragLoader("공고문.hwpx").load()
    """

    def __init__(self, file_path: str | Path | list[str | Path], **ingest_options: Any) -> None:
        self.paths = file_path if isinstance(file_path, list) else [file_path]
        self.options = ingest_options

    def lazy_load(self) -> Iterator[Document]:
        for path in self.paths:
            yield from to_documents(ingest(path, **self.options).chunks)

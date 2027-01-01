"""korag — 한국 문서를 RAG에 바로 쓸 수 있게 읽고, 검수하고, 잘라 준다."""

from .chunking import chunk
from .graph import BatchResult, IngestResult, build_ingest_graph, ingest, ingest_many
from .parsers.ocr import register_ocr
from .quality import inspect
from .retrieval import HybridIndex, query_terms, tokenize_ko
from .schema import Block, Chunk, Issue, ParsedDoc, QualityReport

__version__ = "0.1.1"
__all__ = [
    "ingest", "ingest_many", "build_ingest_graph", "IngestResult", "BatchResult", "chunk", "inspect",
    "HybridIndex", "query_terms", "tokenize_ko", "register_ocr", "Block", "Chunk", "Issue", "ParsedDoc", "QualityReport",
]

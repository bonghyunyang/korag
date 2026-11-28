"""korag — 한국 문서를 RAG에 바로 쓸 수 있게 읽고, 검수하고, 잘라 준다."""

from .chunking import chunk
from .graph import IngestResult, build_ingest_graph, ingest
from .quality import inspect
from .retrieval import HybridIndex, tokenize_ko
from .schema import Block, Chunk, Issue, ParsedDoc, QualityReport

__version__ = "0.1.0"
__all__ = [
    "ingest", "build_ingest_graph", "IngestResult", "chunk", "inspect",
    "HybridIndex", "tokenize_ko", "Block", "Chunk", "Issue", "ParsedDoc", "QualityReport",
]

from .base import DEFAULT_ORDER, NoEngineError, Parser, engines_for, get, register, status
from .hwp import SyhwpParser
from .office import DocxParser, PptxParser
from .pdf import OpenDataLoaderParser, PyMuPDFParser, VisionParser
from .text import TextParser

for _p in (OpenDataLoaderParser(), PyMuPDFParser(), SyhwpParser(), DocxParser(), PptxParser(), TextParser()):
    register(_p)

__all__ = [
    "DEFAULT_ORDER", "NoEngineError", "Parser", "engines_for", "get", "register", "status",
    "OpenDataLoaderParser", "PyMuPDFParser", "VisionParser", "SyhwpParser", "DocxParser", "PptxParser", "TextParser",
]

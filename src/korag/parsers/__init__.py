from .base import DEFAULT_ORDER, NoEngineError, Parser, engines_for, get, register, status
from .hwp import SyhwpParser
from .hwpml import HwpmlParser
from .office import DocxParser, PptxParser, XlsParser, XlsxParser
from .pdf import OpenDataLoaderParser, PyMuPDFParser, VisionParser
from .text import TextParser

for _p in (OpenDataLoaderParser(), PyMuPDFParser(), SyhwpParser(), HwpmlParser(), DocxParser(), PptxParser(), XlsxParser(), XlsParser(), TextParser()):
    register(_p)

__all__ = [
    "DEFAULT_ORDER", "NoEngineError", "Parser", "engines_for", "get", "register", "status",
    "OpenDataLoaderParser", "PyMuPDFParser", "VisionParser", "SyhwpParser", "HwpmlParser", "DocxParser", "PptxParser", "XlsxParser", "XlsParser", "TextParser",
]

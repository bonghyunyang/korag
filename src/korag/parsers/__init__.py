from .base import DEFAULT_ORDER, NoEngineError, Parser, engines_for, get, register, status
from .hwp import SyhwpParser
from .hwpml import HwpmlParser
from .ocr import (
    AUTO_ORDER, OCR_FIXES, FunctionOcr, OcrEngine, OcrParser, RapidOcrEngine, get_ocr, ocr_status, register_ocr,
    resolve_ocr,
)
from .office import DocxParser, PptxParser, XlsParser, XlsxParser
from .pdf import OpenDataLoaderParser, PypdfiumParser, PyMuPDFParser, VisionParser
from .text import TextParser

for _p in (OpenDataLoaderParser(), PyMuPDFParser(), PypdfiumParser(), SyhwpParser(), HwpmlParser(), DocxParser(), PptxParser(), XlsxParser(), XlsParser(), TextParser()):
    register(_p)

__all__ = [
    "DEFAULT_ORDER", "NoEngineError", "Parser", "engines_for", "get", "register", "status",
    "OpenDataLoaderParser", "PypdfiumParser", "PyMuPDFParser", "VisionParser", "SyhwpParser", "HwpmlParser", "DocxParser", "PptxParser", "XlsxParser", "XlsParser", "TextParser",
    "OcrEngine", "OcrParser", "FunctionOcr", "RapidOcrEngine", "register_ocr", "get_ocr", "ocr_status", "resolve_ocr",
    "AUTO_ORDER", "OCR_FIXES",
]

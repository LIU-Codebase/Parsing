"""Parsing and normalisation of insurance PDFs into a parser-independent JSON format."""
from .pipeline import run, MODES
from .slm import SLMConfig
from .evaluate import evaluate

__all__ = ["run", "MODES", "SLMConfig", "evaluate"]

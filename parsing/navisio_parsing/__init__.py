"""Parsing and normalisation of insurance PDFs into a parser-independent JSON format."""
from .pipeline import run
from .evaluate import evaluate

__all__ = ["run", "evaluate"]

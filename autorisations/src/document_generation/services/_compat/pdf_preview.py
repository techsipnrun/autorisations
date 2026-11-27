"""Compatibilite : utiliser document_generation.services.rendering.pdf_preview."""
from importlib import import_module
import sys

sys.modules[__name__] = import_module("document_generation.services.rendering.pdf_preview")

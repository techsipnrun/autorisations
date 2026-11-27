"""Compatibilite : utiliser document_generation.services.generation.preparation."""
from importlib import import_module
import sys

sys.modules[__name__] = import_module("document_generation.services.generation.preparation")

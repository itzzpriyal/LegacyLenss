from typing import Dict, Optional

from app.services.parsers.base import BaseParser, FeatureVector
from app.services.parsers.java_parser import JavaParser
from app.services.parsers.python_parser import PythonParser
from app.services.parsers.treesitter_parser import TreeSitterParser

# ── Parser Registry ──────────────────────────────────────────────────────────
# Modular plugin registry: new languages can be registered without modifying
# the core analysis pipeline.

PARSER_REGISTRY: Dict[str, BaseParser] = {}


def register_parser(parser: BaseParser) -> None:
    for ext in parser.supported_extensions:
        PARSER_REGISTRY[ext.lower()] = parser


for _spec_key in ("python", "java", "javascript", "typescript", "tsx"):
    register_parser(TreeSitterParser(_spec_key))


def get_parser(file_extension: str) -> Optional[BaseParser]:
    """Return the parser for a given file extension, or None if unsupported."""
    return PARSER_REGISTRY.get(file_extension.lower())


def supported_extensions() -> set[str]:
    return set(PARSER_REGISTRY.keys())


__all__ = [
    "BaseParser",
    "FeatureVector",
    "PythonParser",
    "JavaParser",
    "TreeSitterParser",
    "get_parser",
    "register_parser",
    "supported_extensions",
    "PARSER_REGISTRY",
]

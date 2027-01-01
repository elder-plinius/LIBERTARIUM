"""Shared product contracts for Libertarium.

The top-level modules remain import-compatible while Architecture V2 is migrated
incrementally. New cross-surface contracts belong in this package so the web UI,
CLI, server, and engines do not maintain competing copies.
"""

__version__ = "1.0.0"
DEFAULT_PORT = 9633

__all__ = ["DEFAULT_PORT", "__version__", "catalog"]

"""Market scanners for signal discovery.

Scanners are tools that scan the market for specific patterns or conditions
across multiple symbols, unlike strategies which operate on a single symbol.
"""

from backend.scanners.surge import SurgeScanner

__all__ = ["SurgeScanner"]

"""Backwards-compatible re-exports for synthetic space-weather feeds.

The synthetic feed implementations now live in ``sentinel.simulation`` so they
remain strictly separated from future real instrument adapters. Existing
imports from ``sentinel.feeds`` continue to work identically.
"""

from sentinel.simulation import IonosondeFeed, SolarWindFeed, SunspotFeed

__all__ = ["IonosondeFeed", "SolarWindFeed", "SunspotFeed"]

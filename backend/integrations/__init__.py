"""Integration adapters behind provider-neutral ports (ADR-106).

Only the contract surface is re-exported here. Provider adapters and the mock
are imported explicitly by their consumers so that domain code cannot pick up
vendor-specific payloads by accident.
"""

from backend.integrations import contracts

__all__ = ["contracts"]

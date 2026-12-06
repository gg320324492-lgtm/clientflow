"""Workflow runtime boundary (M4).

The package currently contains only the external operation ledger. Workflow
definitions, the deterministic executor, workers and schedulers arrive in later
M4 cards; they must not bypass the ledger when they cause a provider side
effect.
"""

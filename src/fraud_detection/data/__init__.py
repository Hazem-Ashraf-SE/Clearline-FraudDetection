"""Authorized wallet/processor data ingestion: contract, row-level validation, quarantine, quality and drift.

Builds on the Phase 9 contract (`src/phase9/data_contract.py`) and the Phase 11 read-only adapter
(`src/phase11/real_validation.py`), which are reused unchanged. Offline files only: no database,
network or payment connection exists in this package.
"""

"""Governance layer (Milestone 4B): decision ledger, authority registry, policy, backups, fingerprints, lifecycle.

Development scope only: nothing here is used by production ingestion (schema 3). No real authority records exist;
tests use synthetic identities in temporary directories. See docs/GOVERNANCE.md.
"""

from .store import (GovernanceError, GovernanceNotInitialized, GovernanceState, GovernanceStore,  # noqa: F401
                    NEW_SYSTEM_CONFIRMATION, RECOVERY_CONFIRMATION)

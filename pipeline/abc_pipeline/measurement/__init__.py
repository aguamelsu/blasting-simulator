"""Milestone 4C - scientific measurement reconciliation (development schema ``4.dev-m4c.1``).

* :mod:`.quantities` - physical quantity definitions, documented unit rules (exact factors) and printed precision.
* :mod:`.compare`    - measurement items, deterministic pairing, comparison rules ``cm2`` and the three M4C tables
  (``measurement_characteristics``, ``comparison_methods``, ``comparisons``), a pure function of a schema-3 dataset.
* :mod:`.tables`     - the table schemas.

Nothing here writes files, alters the schema-3 tables or creates governance records. See
``docs/MEASUREMENT_COMPARISON.md``.
"""

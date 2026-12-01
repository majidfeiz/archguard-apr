# ADR 0018: V2.3 structured response boundary

V2.3 uses the SDK structured object and the prospective `archguard.patch-response/v2.3` contract.
It requires exactly schema version, outcome, patch, and changed paths. Raw and fenced-diff recovery
remain isolated legacy compatibility behavior and are not scientific inputs.

This boundary is provider-free, bounded, canonical, and fail-closed. Historical V2.2 raw-response
causes remain unknowable because raw responses were intentionally not retained.

# V2.3 fixture reference and threat model

Fixtures are canonical JSON, read-only inputs. They contain response state, the prospective strict
response object, safe evaluator expectations, and architecture expectations; never commands.
Replay forbids traversal, symlinks, forbidden paths, oversized patches, duplicate/mismatched paths,
and non-canonical input. Evidence contains only classifications, stage booleans, sizes, and hashes.

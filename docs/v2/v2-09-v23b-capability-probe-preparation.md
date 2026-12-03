# V2.3B capability-probe preparation

This phase prepares an offline-only, one-call proposal bound to
`archguard.patch-response/v2.3`, contract fingerprint
`dcab88924310905b0430354efc9341a8466bb4e3898ecf0800fc4558946da6d7`, and V2.3A readiness
`8fdd14c8e821b6f489de1a1a2d0eb501479ef8604b7c31bfa52a9687d20fb943`.

The proposed snapshot is `gpt-5.4-2026-03-05`, reasoning effort `low`, with 2,000 bounded input
tokens and a 4,096-token output bound that includes billable reasoning. Official OpenAI pricing
verified on 2026-12-03 is USD 2.50/M input and USD 15.00/M output, producing a worst-case USD
0.06644 and a USD 0.0670 hard ceiling. The larger prospective output bound responds to V2.2's two
2,000-token max-output failures without altering V2.2.

The synthetic task contains only `status=old` and asks for a change to `status=ready`; it contains
no benchmark source, gold patch, credential, or tool. Success requires separate schema, nonempty
patch extraction, policy, application, and evaluator checks. No-patch, incomplete, and refusal
outcomes are explicitly non-success.

Live execution remains disabled with blocker
`DURABLE_SINGLE_USE_AUTHORIZATION_NOT_IMPLEMENTED`. Until a durable cross-run consumed-token
ledger exists, even the correct future authorization token cannot issue a request. Check-only mode
requires no credential and performs zero outbound requests.

# Responsible design and human-review boundaries

## Intended use

This application is an advisory queue for trained water-utility operators reviewing unusual DMA signals. It helps organize and explain evidence from metrics, pressure events, reports, work orders, and critical-site data. It does not determine that a leak has been confirmed, establish responsibility, or make an enforcement decision.

All bundled data is synthetic. Use synthetic or properly anonymized data in demonstrations; do not enter real resident identities or sensitive operational details.

## What the software may recommend

The software may:

- Rank DMAs for operator attention and display per-role factors, supporting evidence, caveats, and a heuristic confidence score.
- Suggest a verification path such as acoustic verification, pressure survey, meter audit, monitoring, or review-first.
- Mark a DMA as dispatchable under the current crew/shift constraints. This is an eligibility recommendation only: it is not a dispatch or crew assignment.
- Require review when roles disagree, a billing artifact is detected, a feed is stale/offline, confidence is low, or evidence is partial.

Confidence values are not calibrated probabilities. A high score is not proof; a low score is not proof that no issue exists. Operators should inspect the cited evidence and its timestamps before acting.

## Decisions reserved for people

The system does not automatically:

- Dispatch or assign a crew, create or close a case, approve excavation, or operate valves or other infrastructure.
- Decide that theft, fraud, illegal use, or a confirmed leak has occurred.
- Resolve an uncertain landmark by guessing. Ambiguous locations such as an unqualified “Mirpur” must remain for review.

An operator must decide whether to investigate, which crew and action are appropriate, whether field work is safe, and whether a case may be closed. Case actions require an explicit API request with an actor. Assignment, acknowledgement, escalation, and closure append an audit record; existing case ownership is preserved on non-assignment transitions. Closure and resolution codes should reflect human-verified field outcomes, not model suggestions.

## Handling uncertainty and known false positives

- **Billing/metering artifact:** A billing-batch flag or negative apparent loss with flat night flow is treated as an artifact signal, not a physical-leak signal. The policy lowers priority/confidence, requires review, and recommends a meter audit.
- **Demand surge:** A joint increase in metered consumption and inflow without corresponding night-flow/apparent-loss change is surfaced as a heat-demand pattern. It is not, by itself, a leak finding.
- **Report burst:** If citizen reports spike while DMA flow metrics remain flat, fusion marks the conflict, lowers confidence, and recommends `verification_first`. Report volume is not treated as physical confirmation.
- **Stale pressure feed:** The system uses the last available reading, lowers confidence, freezes the rank, and shows the last-live timestamp. A frozen rank is not a current measurement.
- **Offline hydraulic role:** The missing role is surfaced as a `hydraulic_offline` gap. Remaining signals can still be fused, but confidence is reduced and review is required; the absent role must not be interpreted as a normal reading.
- **Fallback mode:** The deterministic fallback uses limited signals such as open work-order age and raw report count. It deliberately lowers confidence and marks every queue item for review. It is a degraded continuity aid, not an equivalent substitute for the full roles.

Use cautious wording such as “suspected loss,” “unusual pattern,” and “needs verification.” The Bangla alert is assembled from stored evidence fields using templates; it does not invent measurements or make an independent diagnosis.

## Privacy, audit, and operational limits

Quarantine snippets redact fields with PII-like names and mask email- and phone-like values. Structured rejection logs omit raw rows. However, the DMA detail API can return stored citizen-report text, and free-text case notes are retained in the audit history and are not globally redacted. Keep the demo synthetic; do not infer that logging safeguards make arbitrary real personal data safe to submit.

This demo has no production identity/access-control or retention program. Before real deployment, the operator organization would need authentication and authorization, least-privilege access, secure transport/storage, retention and deletion rules, incident handling, privacy review, audit governance, and a documented operational approval process.

The heuristics, generated history, and small holdout are not evidence of fitness for live utility operations. Any real deployment requires local data validation, domain-expert review, prospective evaluation, threshold calibration, and field verification. The tool must remain subordinate to human judgment and established utility safety procedures.

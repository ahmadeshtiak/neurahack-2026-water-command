# Data note

## Purpose and provenance

This project is a hackathon decision-support demonstration using the synthetic data supplied in `Data_Pack/`. The data represents DMA metrics, pressure events, citizen reports, work orders, crews, critical sites, and landmarks. It is not a live utility feed and should not be treated as operational ground truth.

The supplied `Data_Pack/samples/dma_metrics.csv` contains 17 original metric records across 8 DMAs. On a clean reset, these rows are loaded as observed sample records (`generated=False`). The source CSV is not modified. The other sample CSVs provide the reference and signal data used by the API and intelligence roles.

## Generated history

The sample metrics do not provide a long, uniform history for every DMA. `app/ingest/extend_history.py` creates 56 synthetic daily metric rows per DMA before its earliest normal (`ok`) baseline observation:

- The default random seed is `42`, making the generated series reproducible.
- Metered consumption, inflow, and night flow are jittered around that DMA's selected baseline using a Gaussian multiplier clipped to 0.97–1.03.
- Generated values are constrained so inflow exceeds metered consumption and night flow remains below inflow divided by 24.
- Every generated row has `data_quality_flags=["ok"]` and `generated=True`.
- Generated rows are written to `Data_Pack_extension/extended_dma_metrics.csv` and inserted into SQLite separately from the original sample rows.

The clean baseline contains 448 generated rows (56 for each of 8 DMAs) plus the 17 original rows, for 465 metric rows total. The generated series is synthetic augmentation for baseline comparison; it is not additional observed evidence.

## Normalization, validation, and quarantine

CSV rows are normalized before JSON Schema and business-rule checks. The ingest path:

- Splits pipe-delimited `data_quality_flags` into arrays; flags are stored in SQLite as JSON arrays.
- Treats blank or literal `null` optional `inflow_kl` values as missing; converts valid numeric strings and rejects malformed numeric values.
- Converts blank or literal `null` nullable work-order assignee roles to SQL `NULL`.
- Validates required fields, non-negative numeric constraints, allowed flag values, strict ISO-8601 UTC metric timestamps ending in `Z`, and DMA IDs against the loaded master set.
- Keeps `ground_truth_tag` only in `ground_truth_validation`; it is removed before a record can enter a signal table or role input.
- Excludes rejected rows from signal tables and records them in `ingest_quarantine` with a rejection reason and a PII-redacted raw snippet. Structured rejection logs include the source file, row index, and reason, not the raw row.

The bundled `invalid_ingest.csv` self-test rejects all six rows with distinct reasons: negative value, invalid timestamp, unknown DMA, invalid flag, invalid number, and missing DMA ID. The holdout validator handles the holdout's partial schema separately. Its self-test flags the injected `DMA-BRD-005` pattern and does not flag `DMA-UTT-011`. The holdout result is a rule-based test, not an independent model evaluation.

## Scenario data

Scenario overlays are synthetic inputs used to exercise known edge cases:

- **A:** billing/metering artifact with negative apparent loss and flat night flow.
- **B:** a burst of reports that conflicts with otherwise flat DMA metrics.
- **C:** stale and offline pressure feeds with per-DMA feed status.
- **D:** simultaneous physical-loss and heat-demand signals.
- **E:** a work-order closure and normalized metrics.

Scenario resets rebuild the baseline before applying an overlay. In Scenario C, feed status is overlaid without replacing the original metric values or timestamps.

## Limitations

- The source set is small and synthetic. Generated history is jitter around one observed baseline per DMA; it does not represent independent historical measurements, weather, seasonality, changing demand, instrument drift, or real-world measurement uncertainty.
- A normal baseline is required to generate history. The generated series is useful for exercising the detector, but cannot establish statistical performance on real networks.
- Holdout checks cover a small number of hand-authored positive and negative examples. They do not measure false-positive rates, recall, calibration, or generalization.
- Temporal and hydraulic detection use deterministic heuristics. Citizen intent and landmark mapping use keyword/rule matching and lightweight text similarity, not a trained or independently validated language model.
- Ranking weights, critical-site proximity, and work-order SLA urgency are demonstration policy choices, not utility-approved operational thresholds.
- A reported confidence is a heuristic fusion score, not a calibrated probability that a leak exists.

Any operational use would require authorized utility data, data-quality review, domain-expert validation, calibration, privacy/security controls, and field verification.

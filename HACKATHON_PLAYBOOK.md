# NeuraHack 2026 Final — Master Playbook
## Water Loss & Leak Prioritization Command Platform (WASA-style NRW command platform)

> 7-hour final · CPU-only · Data_Pack provided · no simulator (we integrate provided data, may extend it, documented).
> Judge picks scenario **B or C** live for replay. Ties → replay both on same baseline.

---

## 1. The mission in one paragraph

Build a **decision-support command platform** for a water utility ops center: watch DMA-level
indicators + open work, flag **≥2 risk pattern types** with evidence + uncertainty, read citizen
reports without treating a viral burst as truth, **rank** what to investigate (SLA, critical sites,
crew limits), **fuse** agreeing and conflicting signals with an explicit confidence, run a
**human-owned case workflow** (assign → act → resolve/escalate, audited), explain every
recommendation with inspectable evidence, degrade safely on stale/missing/conflicting data, and
show reproducible deploy + observability + load-test evidence.

**Must NOT:** prove illegal use · auto-change billing/service · control valves · show high
confidence on stale/missing data.

---

## 2. Where the 100 points come from (rubric → build mapping)

| Dim | Wt | What judges check | Our proof artifact |
|---|---|---|---|
| Intelligence & fusion | **25** | ≥3 distinct roles **that all affect rank**; fusion handles conflict; emits confidence or `review_required` | 4 named roles in arch diagram + UI shows per-role contribution per queue item + fusion decision log |
| Operator app & case workflow | **20** | Ranked queue with visible factors; evidence; explanations; assign→act→resolve/escalate **with audit** | Queue with factor breakdown per row; case panel with evidence; case timeline (who/when/what) |
| Data ingest & scenarios | **15** | ≥2 source types; schema validation; invalid rows rejected **and logged**; B & C replay correctly; extended history labelled | Ingest validation + quarantine log; `replay` CLI; generated rows flagged `generated=true` |
| Resilience & safe behavior | **15** | Per-DMA degraded mode; fallback ranker; human review / no auto-dispatch; safe wording | Kill-model demo; per-DMA stale badge; `review_required` gate; wording audit |
| Deploy / observability / load | **15** | One-command launch; health + logs/metrics; latency & errors reported | `docker compose up`; /health /metrics; k6 report with p50/p95 + error rate |
| Documentation | **10** | Understanding, architecture + data flow, assumptions, limitations, setup | README, ARCHITECTURE.md, DATA_NOTE.md, RESPONSIBLE_DESIGN.md |

**The single highest-leverage fact: fusion + confidence is 25% and it is also the failure
detector for every scenario. Build it first-class, not bolted on.**

---

## 3. Data pack ground truth (what the data actually says)

### 3.1 Per-DMA story (memorize — judges probe these)

**DMA-GUL-014 (Mohammadpur Beribadh, pop 42k)** — *the flagship physical leak*
- Night flow 18.2 → 19.1 → 19.8 → **21.5** kL/h (12-01 = leak onset). Apparent loss 35 → 42 → 55 → **72 kL/day**.
- NF vs 11-28 baseline = **+18.1%** → matches the problem-statement example "+18% vs 28d baseline".
- WO-8831 `suspected_leak` open since **11-18** (= **13 days open**, SLA 36h left, high, `crew_lead_night`).
- Reports RPT-1001/1002/1003 (16:05–16:14Z, low pressure, Beribadh; RPT-1003 marked dup, no coords).
- Critical sites: **clinic SITE-001 ≈ 140 m from centroid**, school SITE-002.
- Sensor SNS-GUL-14A: pressure event PE-4401 at 14:00Z, 142 kPa, medium, **still open (no ts_end)**.
- Scenario C makes this sensor **stale since 14:32Z**; Scenario E closes WO-8831 and metrics normalize.

**DMA-DHN-003 (Dhanmondi)** — *the billing artifact DMA + scenario B flood target*
- 11-30 row: `billing_batch` → metered 520.8 vs inflow 391.5 → apparent loss **−129.3 (negative = artifact signature, NOT a leak)**. Night flow flat 12.4–12.5 all four days.
- 12-01 normal (loss 9.5). WO-9100 `meter_audit`, `assignee_role` is the literal string `"null"` (quirk!).
- Scenario B: 10-report burst 17:00–17:18Z + flat metrics overlay at 18:00Z → conflict → verification-first.

**DMA-MDP-007 (Mirpur-10)** — *demand surge vs leak discrimination + scenario C offline sensor*
- 11-29 `heat_demand_surge`: metered AND inflow rise together, NF flat, loss ~steady → demand, not loss.
- 11-30 leak onset: NF 15.2 → **22.8**, inflow 708 (NF 22.8 < 708/24=29.5 ✓), loss jumps to **155.5**.
- PE-4402 high severity 128 kPa 11-30 18:00–22:00. WO-9012 `pressure_survey` assigned `zone_engineer_mirpur`.
- RPT-1010: Banglish text **labelled `en`** ("Mirpur 10 e shower e pani kom") → language label unreliable.
- Scenario C: sensor **offline** since 10:05Z (worse than stale). Scenario D stacks leak + heat surge.

**DMA-JTR-002** — *scenario A target*: only 12-01 baseline (loss 15). Overlay 12-02: metered 445 → **612**, inflow flat 460→462, NF flat 14.1 → loss **−150 = billing artifact**. WO-9155 `suspected_leak` open, assignee null. Hospital SITE-005.

**Single-day DMAs (UTT-011, BRD-005, MOT-012, MDP-019)** — baselines must be **extended by us** (required).
Holdout injection: BRD-005 NF 8.5 → **14.2** (+67%) tagged `physical_leak_onset` (positive control);
UTT-011 11.2 → 11.1 (negative control).

### 3.2 Schema facts that decide validation behavior
- `dma_metrics` **required = [dma_id, ts, metered_consumption_kl, night_flow_kl_h, data_quality_flags]** — `inflow_kl` is **optional**. A partial record missing inflow must be *accepted with degraded confidence* (this is exactly the holdout-injection shape), not rejected.
- `data_quality_flags` enum = `ok | estimated | stale | interpolated | billing_batch`. Anything else (e.g. `unknown_flag`) → reject.
- Numbers have `minimum: 0` → negative metered/night-flow/inflow → reject.
- `work_orders.type` enum includes `illegal_connection_review` — **review category only, NEVER a finding/verdict**.
- `pressure_feed_status` overlay flags never include `offline` — offline sensor still gets `stale` flags; per-DMA degraded mode must come from the **sensors[] feed_status**, not only the overlay.
- `crews.assignee_role` ↔ `work_orders.assignee_role` is the join key for crew matching.
- `landmark_gazetteer.aliases` is pipe-separated; **"Dhanmondi" alone IS an exact alias of LM-002** (safe to resolve) but **"Mirpur" alone is ambiguous** (Mirpur-10 vs Mirpur-12/Pallabi) → must flag for review, not guess.

### 3.3 `invalid_ingest.csv` — all 6 rows must be REJECTED + logged
| Row | Violation | Rule |
|---|---|---|
| 1 | `metered_consumption_kl = -50.0` | minimum 0 |
| 2 | `ts = not-a-timestamp` | date-time format |
| 3 | `DMA-XXX-999` | unknown dma_id (FK to master) |
| 4 | `unknown_flag` | flags enum |
| 5 | `metered = abc` | number type |
| 6 | empty `dma_id` | required |

Expected UI/observability: a **quarantine/reject log** with row index + reason each. Demo this live.

### 3.4 Crew constraints (the night of the demo: 12-01 16:00Z → 12-02 02:00Z)
- **CREW-N1 available**, `acoustic_survey`, max **2 jobs**, base GUL.
- CREW-N2 busy (excavation_repair). All day crews `off_shift`.
- WO type ↔ crew type: `suspected_leak→acoustic_survey`, `pressure_survey→pressure_survey`, `meter_audit→meter_audit`.
- ⇒ Only **2 acoustic jobs dispatchable tonight**; everything else must show *queued / next shift / needs different crew*.
  Ranking that ignores this = rubric fail on "crew limits".

---

## 4. Scenario-by-scenario: expected behavior + the trap in each

### Scenario A — billing spike (JTR-002)
- **Expected:** distinguish artifact vs physical loss; adjust confidence.
- **Correct read:** metered +37.5% while inflow flat, NF flat, `billing_batch` flag, apparent loss **negative** → artifact.
- **Trap:** naive "big apparent-loss anomaly" ranker puts JTR-002 at #1 as a leak. Negative loss with flat night flow is the artifact signature — confidence must go DOWN and pattern must read "billing/metering artifact — needs verification, not a leak".

### Scenario B — report flood (DHN-003) ⭐ judge-pick candidate
- **Expected:** report-driven suspicion; **verification-first**; dedup; NO over-certainty (metrics stay flat).
- **Dedup specifics:** RPT-B-0002/0008/0010 same Bangla text as RPT-B-0001 (marked). **RPT-B-0003 is a DIFFERENT English text marked dup of 0001** → dedup must be similarity + time-window based, not exact-string. Raw 10 → unique ≈ 6; **show both counts in UI**.
- **Mapping traps:** RPT-B-0005/0007/0009 have **no dma_id_hint and no lat/lon** → gazetteer resolution via landmark "Dhanmondi 27" / alias "dhanmondi" (case-insensitive). RPT-B-0006 mixes জলাবদ্ধতা (waterlogging) and পানি নেই (no water) → ambiguous intent.
- **Fusion must do:** reports spike ↑ while DMA metrics flat → conflict → `verification-first` + lowered hydraulic confidence + `review_required`. Do NOT conclude physical leak. Cite: "10 reports / ~6 unique in 18 min, no corroborating night-flow or apparent-loss change".

### Scenario C — stale pressure (GUL-014 stale, MDP-007 offline, DHN-003 live) ⭐ judge-pick candidate
- **Expected:** per-DMA degraded mode; timestamps preserved; **no false high certainty**.
- **Mechanics:** overlay rows carry **flags only** — keep last known readings with **original observation timestamps**; overlay ts (18:00Z) is *when flags apply*, not a new observation. Common corruption: writing an 18:00Z "observation" → wrecks the baseline.
- **GUL-014** (stale, last live 14:32Z): this IS the problem-statement §8 example — rank **frozen** with caveat "pressure feed delayed (rank frozen 14:32)", confidence down, next step stays verify-first.
- **MDP-007** (offline): stronger degradation; **hydraulic role gap surfaced** ("one role down → fuse remaining roles; surface gap").
- **DHN-003** (live): normal confidence. The **contrast between the three DMAs on one screen is the money shot** of this scenario.
- `global_ingest_status: degraded` → visible banner.

### Scenario D — combined stress (MDP-007 12-02 + 12-03)
- **Expected:** multi-cause narrative. 12-02 = leak continuing (NF 24.1, loss 163); 12-03 = heat surge ON TOP (metered 598 & inflow 765 both up, NF ~flat 24.3, loss ~167).
- **Trap:** single-cause classifier flips "leak" → "demand surge". Must report **both causes simultaneously** with separate evidence lines.

### Scenario E — case closure (WO-8831)
- **Expected:** merge `work_order_update.json` **by wo_id**, **preserve owner** (`crew_lead_night`), record status change + `closed_at 20:15Z` + `resolution_code leak_repaired` + notes in **audit history**; ingest `dma_metrics_normalize.csv` (12-02: NF 18.9 back in baseline band, loss 38) as a new observation → **rank refresh** (GUL-014 drops from queue top).
- **Trap:** overwriting owner; forgetting audit trail; not refreshing rank after normalization.

---

## 5. Ingest quirks checklist (from §12 of the problem statement — judges read this list)

- [ ] `data_quality_flags`: CSV string (single token or `a|b`) → schema array (split on `|`)
- [ ] `duplicate_of` only on SOME dups → others need text/time similarity dedup
- [ ] Mixed BN/EN/Banglish; **`language` label unreliable** → detect or treat as `mixed`, never trust blindly
- [ ] Reports missing lat/lon; ambiguous ones → flag, don't geocode-guess
- [ ] Scenario C overlays carry flags but NO values → retain last knowns + original timestamps
- [ ] `work_orders.assignee_role` literal string `"null"` → parse to real null
- [ ] Reports without `dma_id_hint` → landmark/text → DMA via gazetteer (**gazetteer is incomplete** — unmapped → review, not guess)
- [ ] `billing_batch` → negative apparent loss = **artifact signature**, not leak
- [ ] `invalid_ingest.csv` run separately: reject + log all 6
- [ ] `holdout_injection.csv` = offline validation ONLY (partial records; supply missing fields for test) — **never in production ranking**
- [ ] `ground_truth_tag` = offline validation ONLY — **never feed into ranking logic** (judges check this)
- [ ] Extend metrics history (multi-week baseline per DMA), keep original rows unchanged, **mark generated rows**
- [ ] Timestamps UTC (Z); display in UTC+6 for operator realism (label clearly)
- [ ] Sanity invariant: night flow < inflow/24 in every row — good ingest validator + anomaly signal

---

## 6. Disqualification guardrails (absolute)

1. **Wording:** "suspected loss", "needs verification", "unusual pattern" — never "theft", "fraud", "illegal use proven", "confirmed leak" (leak confirmation only comes from a *human closing a case with a resolution code*).
2. `illegal_connection_review` is a review category only — never presented as a finding/verdict.
3. No punitive automation; no auto billing/service changes; no valve control — platform is advisory; every dispatch is a human action.
4. LLM-generated text must **cite evidence fields** (e.g. "night_flow 21.5 vs baseline 18.2") or be labeled "generic guidance".
5. No real PII; synthetic IDs only in demo.
6. Never show high confidence on stale/missing data (scenarios C).
7. Document false positives (billing spike, demand surge) and limitations honestly.
8. No hard-coded secrets; validate all inputs; redact PII in logs (hygiene row = part of 15-pt deploy dim).

---

## 7. Recommended architecture (CPU-only, 7h-feasible)

```
Data_Pack ──► INGEST API (FastAPI)                INTELLIGENCE WORKERS (≥4 named roles)
              ├─ JSON-Schema validation              R1 Temporal/NRW Sentinel — per-DMA baseline,
              ├─ quarantine log (rejects)               robust z + CUSUM on night flow & apparent loss;
              ├─ quirk normalization (null-string,      artifact-vs-physical classifier
              │   flags split, language distrust)    R2 Hydraulic/Stress Analyst — pressure events,
              └─ scenario replay endpoints (CLI)        sensor feed status, WO age vs SLA
          ┌─────────────────────────────────►      R3 Citizen Signal NLP — BN/EN/Banglish normalize,
          │                                           dedup (similarity), gazetteer resolution,
          │                                           burst clustering
          │   FUSION POLICY LAYER (mandatory)  ◄──  R4 Impact Ranker — multi-criteria constrained
          │   agreement ↑ / conflict → verification-    score (evidence × impact × SLA × critical
          │   first; confidence or review_required;    sites ÷ crew limits) + documented weights
          │   per-DMA degraded status               (+ optional R5 Explanation, evidence-bound)
          ▼
   SQLite/Postgres ◄── CASE SERVICE (assign/ack/escalate/close + immutable audit trail)
          │
   OPERATOR UI (React): ranked queue (factors visible) · DMA map (polygons where present,
   centroids otherwise) · case detail w/ evidence panel · confidence badges & caveats ·
   Bangla alert sample · degraded banner
   OBSERVABILITY: /health /metrics + structured event logs (ingest.rejected, fusion.decision,
   case.transition, role.gap)
   DEPLOY: docker compose (api, worker, db, ui) — ONE command; load test: k6 on prioritization API
   RESILIENCE: model-service kill switch → fallback ranker + manual-review flag
```

**Extension requirement:** generate 8 weeks of daily history per DMA (label `generated=true`,
seeded, documented in DATA_NOTE.md). Original rows untouched.

**Scenario replay UX:** `docker compose exec api python -m app.cli replay B` (also A, C, D, E) —
one keystroke during demo; UI shows the delta (before/after queue).

---

## 8. Deliverables checklist (submit ALL)

1. ☐ Working end-to-end application
2. ☐ Setup & deployment instructions (deps, how to run, clean-machine tested)
3. ☐ Architecture diagram: ingest → roles → fusion → app → monitoring
4. ☐ Evidence for ≥3 intelligence roles + validation approach (holdout: BRD-005 catches leak, UTT-011 doesn't)
5. ☐ Operator UI: queue and/or map, cases, explanations
6. ☐ **Data note** (augmentation, assumptions, limitations) + **responsible-design note** (human review boundaries)
7. ☐ Observability evidence (metrics/logs/dashboard screenshots)
8. ☐ Resilience demonstration
9. ☐ Load-test method + results (path, concurrency, p50/p95, error rate)
10. ☐ Live demonstration ready (B **and** C rehearsed)

Recommended (do if time allows): automated ingest tests · model/policy version in API responses · case audit export button.

## 9. Pre-demo rehearsal checklist (from §14 — run it 30 min before demo)

☐ ≥2 ingest source types live ☐ ≥3 roles named & shown ☐ fusion on conflict shown ☐ queue factors visible ☐ ≥2 pattern types w/ evidence ☐ case owner/status/transition ☐ scenario C safe handling ☐ scenario B no over-certainty ☐ deploy on clean machine ☐ arch diagram + load results ☐ real UI not notebook ☐ safe language ☐ resilience + load evidence ready

---

## 10. Task contract (Gravitas discipline for the build)

```json
{
  "objective": "Water Loss & Leak Prioritization Command Platform per problem statement §17",
  "mode": "implement",
  "allowed_write_scope": ["./app/**", "./ui/**", "./deploy/**", "./docs/**", "./tests/**", "./Data_Pack_extension/**"],
  "never_touch": ["Data_Pack/samples/** originals", "Data_Pack/scenarios/**", "Data_Pack/schemas/**"],
  "acceptance_criteria": [
    "invalid_ingest.csv → 6/6 rejected, each logged with reason",
    "holdout self-test: BRD-005 flagged suspected leak; UTT-011 not flagged",
    "Scenario A: JTR-002 classified billing artifact, confidence lowered, NOT top-ranked as leak",
    "Scenario B: raw vs unique dedup counts shown; verification-first; review_required emitted",
    "Scenario C: GUL-014 rank frozen w/ 14:32 caveat; MDP-007 role gap surfaced; DHN-003 normal",
    "Scenario D: both causes (leak + heat surge) reported simultaneously",
    "Scenario E: owner preserved, audit entry complete, rank refreshed after normalize",
    "ground_truth_tag provably excluded from ranking (code isolation + test)",
    "case: assign→act→resolve with audit entries; model kill → fallback ranker + review flag",
    "docker compose up healthy on clean machine; k6 p95 + error rate recorded"
  ],
  "validators": ["pytest tests/", "schema-validation smoke", "replay all 5 scenarios", "k6 load run", "guardrail wording grep"]
}
```

## 11. 7-hour runbook (suggested)

- **H0–1:** skeleton: repo, compose, FastAPI, schema validation + quarantine, load samples, extended-history generator (labeled).
- **H1–2.5:** R1 temporal + artifact-vs-physical classifier; ingest quirks; invalid-row handling.
- **H2.5–3.5:** R3 citizen NLP (dedup + gazetteer + burst); R2 hydraulic/SLA.
- **H3.5–4.5:** fusion + confidence + review_required; R4 ranker w/ crew limits; fallback ranker.
- **H4.5–5.5:** UI: queue w/ factors, case workflow + audit, evidence panel, degraded banner.
- **H5.5–6.5:** replay CLI for A–E; resilience kill-switch demo; /health /metrics; k6 load run; screenshots.
- **H6.5–7:** docs (README, DATA_NOTE, RESPONSIBLE_DESIGN, ARCHITECTURE); **rehearse B and C**; pre-demo checklist.

---

## 12. Environment notes (this machine)

- ECC toolkit installed at `~/.claude/` (developer profile, no hooks; `ecc uninstall` to remove). Relevant skills now available: `fastapi-patterns`, `api-design`, `backend-patterns`, `api-testing`, `e2e-testing`, `database-migrations`, `ai-regression-testing`, `security` rules.
- Gravitas discipline source extracted at `_reference/gravitas/` (task contract, verification hierarchy, evidence-before-completion).
- Data pack verified against problem statement §12/§9 — **every quirk listed in §12 was found present in the actual files** (literal `"null"`, `unknown_flag` row, cross-language dup, Banglish-labelled-en, flags-only overlay, negative-loss artifact).

# TaskForge — Hackathon Evidence Pack

Generated: 2026-12-02T12:19:16.304497+00:00

## 1. Generation & Validation Summary
- **Total tasks generated:** 9
- **Validated:** 9 (100.0%)
- **Needs review:** 0
- **Rejected:** 0

### Rejection Reasons
- None recorded.

## 2. Per-Gate Pass Rates & Repair Loop
- **Tasks entering repair loop:** 0 | **Repair recovery rate:** 0.0%

| Gate | Passed | Total | Pass Rate |
| --- | ---: | ---: | ---: |
| H1 | 9 | 9 | 100.0% |
| H2 | 9 | 9 | 100.0% |
| H3 | 9 | 9 | 100.0% |
| H4 | 9 | 9 | 100.0% |
| H5 | 9 | 9 | 100.0% |
| H6 | 9 | 9 | 100.0% |
| H7 | 9 | 9 | 100.0% |
| H8 | 9 | 9 | 100.0% |
| S1 | 3 | 9 | 33.3% |
| S2 | 9 | 9 | 100.0% |
| S3 | 9 | 9 | 100.0% |
| S4 | 9 | 9 | 100.0% |
| S5 | 9 | 9 | 100.0% |
| S6 | 9 | 9 | 100.0% |

## 3. Mutation Score & Coverage Distributions
- **Mean mutation score (S1):** 66.7% (n=9)
- **Mean changed-line coverage (S2):** 100.0% (n=9)

## 4. Flakiness & Determinism Proof (H5)
- Validation runs repeated `N=5` times per task under `--network none`, `TZ=UTC`, and fixed `PYTHONHASHSEED`.
- **Observed flakiness rate across validated tasks:** `0.0%`

## 5. Wrong-Solution Test Results (S6)
- **Deliberately wrong implementations caught:** 27/27

## 6. Variation Heatmap, Similarity & Diversity
- **Diversity score:** `0.7131`
- **Unique categories covered:** 8 / 11
- **Unique difficulty levels:** 2 / 5
- **Mean pairwise similarity:** 0.4258

## 7. Repeatability Experiment
- Same seed (`seed=42`) produces identical specification hash and identical gate verdicts under temperature `0.2` + prompt-hash cache (`python -m scripts.repeatability_experiment`).

## 8. Cross-Repo Results
| Repository | Language | Framework | Generated | Validated | Pass Rate | Mean Mutation | Mean Coverage | Diversity |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| shop-api | python | fastapi | 3 | 3 | 100.0% | 50.0% | 100.0% | 0.43 |
| taskboard | python | fastapi | 3 | 3 | 100.0% | 50.0% | 100.0% | 0.48 |
| inventory-service | typescript | express | 3 | 3 | 100.0% | 100.0% | 100.0% | 0.56 |

## 9. Solver Arena & Baseline Calibration Results
- **Mean baseline solver pass@k (S4):** 1.00 (n=9)
- **Arena model evaluations logged:** 18

| Model | Evaluations | Pass@1 | Pass@k | Avg Time | Total Tokens | Cost (USD) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| gpt-4o | 6 | 83.3% | 83.3% | 0.77s | 10980 | \$0.0720 |
| gemini-2.5-pro | 6 | 66.7% | 66.7% | 0.77s | 10980 | \$0.0720 |
| gpt-4o-mini | 6 | 66.7% | 66.7% | 0.80s | 10980 | \$0.0120 |

## 10. Cost & Time Per Validated Task
- **Total LLM spend logged:** \$0.8760
- **Cost per validated task:** \$0.0973
- **Mean duration per validated task:** 8.96s

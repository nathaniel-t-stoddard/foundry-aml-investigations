# Model card: alert prioritisation and entity resolution

Two models run inside the pipeline. Neither makes a decision on its own: one orders a queue that
people work, the other proposes which records describe the same customer and sends the uncertain
pairs to a person. All data is synthetic; see the caveats at the end before reading any number as
a claim about real banks.

## Alert prioritisation

| | |
|---|---|
| Model | scikit-learn `HistGradientBoostingClassifier` (250 iterations, learning rate 0.05, 15 leaves, min 8 samples per leaf, L2 1.0, balanced class weights, fixed seed) |
| Unit | one alert = one customer in one 30-day monitoring period where at least one of 9 rules fired |
| Features | 36 per customer-period: inflows and outflows by channel, cash near and over the $10,000 reporting threshold, branches and out-of-state cash, distinct payers and payees, share moved on within 3 days, high-risk jurisdictions, money returning from abroad, identifiers shared with other customers, account and relationship age, KYC rating, business flags, watchlist proximity, and the rules that fired |
| Labels | the legacy monitoring system's dispositions (SAR filed or closed), joined through resolved customers |
| Output | a score per alert, a priority band per period (top 15% high, next 35% medium, rest low), and reason codes |
| Code | `foundry/transforms-python/src/aml_investigations/utils/monitoring.py`, `datasets/monitoring.py` |

### Intended use

Ordering the alert queue so investigators reach likely SARs sooner. Every alert stays in the queue
and is closed or escalated by a person, with a reason that is logged.

Not for: closing alerts automatically, setting customer risk ratings, or any decision about a
customer without review.

### Evaluation

Rolling-origin backtest: each of periods 2 to 4 is scored by a model trained only on earlier
periods. 232 alerts, 46 SARs. Compared with the order a rules-only queue gives (rule severity,
then money received):

| | Rules only | Model |
|---|---|---|
| PR-AUC | 0.349 | 0.882 |
| Alerts worked to find 80% of SARs | 223 | 42 |
| Alerts worked to find 90% of SARs | 228 | 56 |

Source: `make bench` ([benchmarks.md](benchmarks.md), section 3). The Models page in the app draws
both precision-recall curves.

### Explanations

Reason codes compare an alert's feature values with the labelled history and name the facts that
stand out ("86% of outflow by wire", "$271,405 returned from abroad"). They say which facts drove
priority, not an exact attribution of the score. Values that most alerts share are left out.

Permutation importance on the backtest is dominated by distinct payees; 30 of 36 features change
PR-AUC by less than 0.0005 when shuffled alone. Most of them overlap (cash in, cash deposits and
near-threshold counts move together), so this shows redundancy, not that they carry no signal.

### Known limitations

- **Labels are the legacy system's, not the truth.** The generator makes them noisy on purpose:
  about 8% of suspicious customer-periods were never filed, and about one review in ten ends in a
  defensive filing on benign activity. The model learns that behaviour, including its misses, and
  the metrics above measure agreement with it.
- **Synthetic data is easier than real data.** Typologies are planted from known patterns next to
  benign lookalikes; real laundering adapts. The size of the gap over rules will not transfer.
- **Feedback loop.** In production the model's order influences which alerts get reviewed, and so
  the next labels. A random review sample outside the model's order is needed to measure it.
- **Fairness.** No protected attributes are used, and no geography finer than out-of-state cash.
  KYC rating and business type are inputs; their effect on who gets reviewed should be monitored.

### Monitoring and retraining (recommended)

Track score distribution and alert volume per period, PR-AUC on each newly labelled period, and
the share of SARs found in the bottom priority band. Retrain each period on all labelled history,
and promote a new model only if it beats the current one on the latest period.

## Entity resolution

| | |
|---|---|
| Model | Splink Fellegi-Sunter, DuckDB backend; separate models for people and businesses |
| Training | no labels: the prior from deterministic rules, u probabilities by random sampling, m probabilities by expectation maximisation on blocked pairs |
| Comparisons | people: nickname-resolved first name, last name, date of birth (exact, one digit off, within a month, a year, ten years), address, phone, email; businesses: name, EIN, address, phone |
| Clustering | steward and app decisions first, then links at 95% or above, most likely first; `NO_MATCH` decisions are cannot-link constraints ([ADR 0003](adr/0003-entity-resolution-splink.md)) |
| Human review | pairs between 20% and 95% become `MatchCandidate` objects; decisions flow back through a writeback dataset ([ADR 0007](adr/0007-writeback-of-review-decisions.md)) |

Pairwise results on all 2,585 source records ([benchmarks.md](benchmarks.md), section 2):

| Method | Precision | Recall | F1 |
|---|---|---|---|
| Same SSN last 4 or EIN (legacy rule) | 0.497 | 0.076 | 0.132 |
| Exact name and date of birth | 1.000 | 0.404 | 0.576 |
| Splink and constrained clustering | 0.900 | 0.970 | 0.934 |

Limitations: the generator's error types (typos, nicknames, transposed dates, moves) are the ones
the comparisons were designed for. Real data will have others, and the review band should be
widened until the steward queue shows where the model is weak.

# Benchmark results

25 questions · generator = MODEL_STRONG (`gpt-6-luna`) · judge = same model, judge cost excluded

prices (USD per 1M tokens in / out, as recorded per row): strong 0.1 / 0.5 · fast 0.15 / 0.6

| system | accuracy | gold-page recall | latency (s) | LLM calls | tokens in / out | cost / q (USD) | errors |
|---|---|---|---|---|---|---|---|
| closed_book | 30% | 0% | 6.47 | 1.0 | 51 / 707 | 0.0004 | 0 |
| flat | 86% | 93% | 2.10 | 1.0 | 999 / 83 | 0.0001 | 0 |
| agentic | 86% | 92% | 3.54 | 2.3 | 1930 / 111 | 0.0003 | 0 |
| wiki | 44% | 96% | 2.29 | 1.0 | 1547 / 139 | 0.0002 | 0 |
| graph | 74% | 71% | 1.87 | 1.0 | 2518 / 91 | 0.0003 | 0 |
| hybrid | 92% | 98% | 1.94 | 1.0 | 2708 / 100 | 0.0003 | 0 |

## Accuracy by question type

| type | closed_book | flat | agentic | wiki | graph | hybrid |
|---|---|---|---|---|---|---|
| aggregation (n=2) | 25% | 75% | 100% | 25% | 75% | 75% |
| conflict (n=1) | 0% | 50% | 50% | 100% | 50% | 50% |
| cross_component (n=3) | 33% | 83% | 67% | 33% | 67% | 100% |
| multi_hop (n=4) | 38% | 88% | 88% | 50% | 62% | 88% |
| single_hop (n=13) | 27% | 96% | 96% | 35% | 77% | 96% |
| unanswerable (n=2) | 50% | 50% | 50% | 100% | 100% | 100% |

## One-off indexing cost

| index | LLM calls | tokens in / out | LLM time (s) | cost (USD) |
|---|---|---|---|---|
| wiki | 127 | 194152 / 52328 | 519.2 | 0.0539 |
| graph | 110 | 126083 / 170102 | 1203.0 | 0.0977 |

## Per-question scores

| id | type | closed_book | flat | agentic | wiki | graph | hybrid |
|---|---|---|---|---|---|---|---|
| q01 | single_hop | 0.5 | 1.0 | 1.0 | 0.0 | 1.0 | 1.0 |
| q02 | single_hop | 0.0 | 1.0 | 1.0 | 0.5 | 1.0 | 1.0 |
| q03 | single_hop | 0.5 | 1.0 | 1.0 | 0.5 | 0.5 | 1.0 |
| q04 | single_hop | 0.5 | 1.0 | 1.0 | 0.0 | 1.0 | 1.0 |
| q05 | single_hop | 0.0 | 1.0 | 1.0 | 0.5 | 1.0 | 1.0 |
| q06 | multi_hop | 0.0 | 1.0 | 1.0 | 1.0 | 1.0 | 1.0 |
| q07 | aggregation | 0.5 | 0.5 | 1.0 | 0.5 | 0.5 | 0.5 |
| q08 | single_hop | 0.0 | 1.0 | 1.0 | 0.0 | 1.0 | 1.0 |
| q09 | cross_component | 0.0 | 0.5 | 0.5 | 0.0 | 1.0 | 1.0 |
| q10 | cross_component | 0.5 | 1.0 | 1.0 | 1.0 | 1.0 | 1.0 |
| q11 | conflict | 0.0 | 0.5 | 0.5 | 1.0 | 0.5 | 0.5 |
| q12 | single_hop | 0.5 | 0.5 | 0.5 | 0.5 | 0.5 | 0.5 |
| q13 | single_hop | 0.0 | 1.0 | 1.0 | 0.5 | 1.0 | 1.0 |
| q14 | cross_component | 0.5 | 1.0 | 0.5 | 0.0 | 0.0 | 1.0 |
| q15 | single_hop | 0.0 | 1.0 | 1.0 | 0.0 | 1.0 | 1.0 |
| q16 | single_hop | 0.5 | 1.0 | 1.0 | 0.5 | 1.0 | 1.0 |
| q17 | multi_hop | 1.0 | 1.0 | 1.0 | 0.5 | 0.0 | 1.0 |
| q18 | multi_hop | 0.0 | 0.5 | 0.5 | 0.5 | 0.5 | 0.5 |
| q19 | single_hop | 0.5 | 1.0 | 1.0 | 0.5 | 0.0 | 1.0 |
| q20 | single_hop | 0.0 | 1.0 | 1.0 | 1.0 | 0.0 | 1.0 |
| q21 | aggregation | 0.0 | 1.0 | 1.0 | 0.0 | 1.0 | 1.0 |
| q22 | single_hop | 0.5 | 1.0 | 1.0 | 0.0 | 1.0 | 1.0 |
| q23 | multi_hop | 0.5 | 1.0 | 1.0 | 0.0 | 1.0 | 1.0 |
| q24 | unanswerable | 1.0 | 1.0 | 1.0 | 1.0 | 1.0 | 1.0 |
| q25 | unanswerable | 0.0 | 0.0 | 0.0 | 1.0 | 1.0 | 1.0 |

Prices come from PRICE_* in .env at run time (placeholders unless you set them); indexing cost is priced when the index is built. Latency = max(wall time, recorded LLM time): cache hits replay the original call latency.

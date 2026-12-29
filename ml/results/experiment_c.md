# Experiment C: stronger models, history prior, test-time augmentation (2026-12-29)

**Decision: keep the baseline.** No variant met all three adoption rules: top-3 up by at least 10 points, recall@5 not lower, and at most 5 s/photo on CPU.

11 plates, same candidate filter and scoring as `ml/evaluate.py`, prompt `a photo of {name}, a dining hall dish`. Time is the average per photo on an Apple M3 CPU (4 threads), encoding the photo and all of that meal's dish names (35-151). One plate is worth 9.1 points of top-1 or top-3.

| Variant | Top-1 | Top-3 | Recall@5 | s/photo | Passes? |
|---|---|---|---|---|---|
| **A. Baseline, CLIP ViT-B/32** | 54.5% | 72.7% | 38.5% | 0.31 | - |
| B1. SigLIP base 224 | 45.5% | 63.6% | 43.0% | 1.57 | no: top-3 |
| B1. SigLIP so400m 384 | 63.6% | 81.8% | 56.7% | 7.44 | no: top-3 (+9.1), time |
| B2. CLIP ViT-L/14 | 72.7% | 72.7% | 47.6% | 0.73 | no: top-3 |
| C. Baseline + history | 54.5% | 81.8% | 37.3% | 0.31 | no: top-3 (+9.1), recall@5 |
| D. Baseline + TTA | 45.5% | 54.5% | 50.2% | 0.39 | no: top-3 |
| E. ViT-L/14 + history | 72.7% | 72.7% | 49.8% | 0.73 | no: top-3 |
| E. ViT-L/14 + TTA | 72.7% | 81.8% | 49.8% | 1.27 | no: top-3 (+9.1) |
| E. ViT-L/14 + TTA + history | 72.7% | 72.7% | 47.6% | 1.27 | no: top-3 |
| E. so400m + history | 63.6% | 81.8% | 58.5% | 7.44 | no: top-3 (+9.1), time |
| E. so400m + TTA | 72.7% | **90.9%** | 56.7% | 10.31 | no: time only |
| E. so400m + TTA + history | 72.7% | **90.9%** | 53.6% | 10.31 | no: time only |

E covers two models: so400m is the most accurate in B but over the time limit, and ViT-L/14 is the best one within it. SigLIP base with TTA and/or history was also run; its top-3 stayed at 63.6%.

Download sizes: ViT-B/32 ~0.6 GB, SigLIP base 0.81 GB, ViT-L/14 1.71 GB, SigLIP so400m 384 3.51 GB.

## The closest miss
- SigLIP so400m + TTA gained 18.2 points on both top-3 and recall@5, but takes twice the time limit.
- On a 5-plate timing check, dish names took 7.9 s and the four photo views 2.9 s. Dish names don't change between photos of the same menu, so caching their embeddings might bring it under 5 s. **Not built or tested end to end.** The first photo of a menu would still be slow unless the cache is filled ahead of time, and `/recognize` also makes a second model call for portions, which isn't in these times.
- Its top-3 gain is 2 plates out of 11 (8 to 10), which could be luck.

## Method
- **History prior (C):** `final = model probability + w * log(1 + times dish logged)`. "Model probability" is the softmax score the app already shows.
- **Picking w (0.05, 0.1, 0.2):** for each test plate, the w that did best on the other 10 (top-3, then recall@5, then top-1; ties go to the smallest w). The test plate is also hidden from those 10 plates' histories.
- **App logs added nothing to the history.** The 3 labeled ones are from Nov 9-10, after every eval plate, so the date rule excludes them.
- **The history rows are optimistic.** History includes eval plates dated *after* the test plate, which a live app could never have. Using earlier plates only:

| Past-only history | Top-1 | Top-3 | Recall@5 |
|---|---|---|---|
| Baseline | 54.5% | 72.7% | 33.2% |
| ViT-L/14 | 72.7% | 72.7% | 47.6% |
| so400m | 63.6% | 81.8% | 56.7% |
| so400m + TTA | 72.7% | 90.9% | 53.6% |

- **TTA (D):** average of the embeddings of the original, its mirror image, and center crops at 90% and 75% of each side.
- **SigLIP so400m** was tested at 384 px only, not the 224 px version.

## Reproduce
```bash
.venv/bin/python -m ml.experiment_c   # ~5 min plus downloads; needs data/macros.db with the Oct 31 - Nov 4 menus
```

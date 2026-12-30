# Experiment D: finding more of the dishes on a plate (2026-12-29)

**Decision: replace CLIP with SigLIP, looking at the plate in tiles.** Dishes found in the 5 guesses went from 13 to 26 of 35. A photo takes 3-4 s through the real API.

| | Top-1 | Top-3 | Recall@5 | Dishes found | Time per photo |
|---|---|---|---|---|---|
| Before: CLIP ViT-B/32, whole photo | 54.5% | 72.7% | 38.5% | 13 of 35 | 0.4 s |
| **Now, Mac with GPU:** SigLIP so400m + tiles | 72.7% | 90.9% | **79.2%** | **26 of 35** | 3.1 s |
| **Now, no GPU (Docker):** SigLIP base + tiles | 63.6% | 90.9% | **64.2%** | **21 of 35** | 0.7 s |

With meal "Any" (the whole day's menu): before 38.5% (13), GPU 79.2% (26), no GPU 59.7% (20).

## How sure is this?
- **Better than before: yes.** On the GPU, 10 of 11 plates improved and none got worse. Resampling the plates gives +28 to +56 points of recall@5. Without a GPU: 7 better, 0 worse, +14 to +38 points.
- **The exact 79%: no.** We compared 768 combinations on 11 plates, so the best ones are partly lucky. Picking a combination on 10 plates and scoring it on the 11th, for each plate in turn, gives **70%**. Expect something nearer that on new photos.
- One dish is about 3 points of the dish count. **Differences of 1-3 dishes between variants are noise.**
- All 11 plates are from one student at one hall. Four carry labels marked uncertain.

## Measurement fixes
- `ml.evaluate` read `docker-data/macros.db`, which lacks 5 of the 7 menu days, and scored 3 of 11 plates without saying so clearly. It now reads `data/macros.db` (read-only) and stops with an error naming every plate it can't score.
- The old answer key was built from the candidate list, so a stricter filter would have removed hard dishes from the answers and raised the score for free. The key is now fixed: a filtered-out dish counts as a miss.
- `--any-meal` scores the whole-day menu, which is what the app uses when no meal is picked.
- The earlier baseline (54.5 / 72.7 / 38.5%) was confirmed on all 11 plates.

## Why the old guesses failed, plate by plate
"Found" is dishes in the top 5, before -> now (GPU, known meal).

| Plate | Found | What went wrong before |
|---|---|---|
| 11-04 lunch (the reported one) | 1 -> 3 of 4 | Four foods in one look: no dish got over 10%, so junk like "Chopped Ginger" and "Cereal Rice Chex" won by tiny margins. Still missed: fried rice, a small area by the edge. |
| 10-14 dinner | 1 -> 2 of 4 | Saw the onion, not the pita or carrots (read as sweet potatoes). Lettuce and onion under sauce are still missed. |
| 10-07 lunch | 1 -> 2 of 3 | Three foods merged into "Southern Fried Chicken ... Sand". The chicken now loses to similar chicken names. |
| 10-14 lunch | 2 -> 4 of 5 | Most of the 9 foods are small piles. Shredded cheese is still missed. |
| 11-04 lunch, pizza | 1 -> 2 of 2 | Fries dominated and the pizza was buried. |
| 11-03 dinner | 1 -> 2 of 2 | Three kinds of tortilla outranked the French fries. |
| 11-03 breakfast | 3 -> 3 of 3 | Worked: three separate foods and only 35 candidates. |
| 11-02 lunch | 1 -> 2 of 4 | Potatoes read as sweet potatoes. Several near-identical chicken names still take slots. |
| 11-01 dinner | 0 -> 2 of 2 | The biggest foods on the plate aren't on the menu, so guesses chased those. |
| 10-31 dinner | 1 -> 2 of 2 | Pasta missed; "Chopped Ginger" and "Special K Berry" took slots. |
| 10-31 brunch | 1 -> 2 of 4 | Four kinds of pizza filled the list. The egg and bread are still missed. |

Three causes repeat: **one look at a plate of several foods**, **junk candidates**, and **near-identical names sharing the votes**. The first is mostly fixed, the second is fixed, and the third remains.

## Each change on its own
Added to the old CLIP setup, except where noted. Dishes found out of 35; the start is 13.

| Change | Dishes | Verdict |
|---|---|---|
| Remove cereals and garnishes | 13 | No measured gain (+1 with the final model). Kept: it costs no labeled dish and removes silly guesses. |
| Also remove lettuce, sliced onion, buns... | 12 | Rejected: 5 labeled dishes are such toppings. |
| Tidy dish names ("w/", "(purple)") | 13 | Rejected: +1 with the final model, which is noise. |
| Other wordings | 10-13 | Rejected: no wording wins on every model. |
| Averaging 5 wordings | 11 | Rejected. |
| Photo + mirror + 2 center crops (TTA) | 17 | Beaten by tiles. |
| **Photo + 3x3 tiles, averaging each view's votes** | **17** | **Kept: helped every model, averaged over all wordings and filters.** |
| CLIP ViT-L/14 | 15 (TTA 16, tiles 20) | Beaten by both SigLIPs with tiles. |
| SigLIP base | 14 (TTA 15, tiles 20) | **Kept for computers without a GPU.** |
| SigLIP so400m | 18 (TTA 18, tiles 25) | **Kept for GPUs.** |

Averaging the tiles' *embeddings* did little; the gain comes from letting each view vote separately.

The final setup is the simplest strong one, not the top scorer: tidied names scored 27.

## Speed, through the real API
Apple M3, 16 GB. Every labeled plate uploaded to a real server on a copy of the database (`ml/benchmark_api.py`).

| Setup | First photo | Later photos (average / slowest) |
|---|---|---|
| Before (CLIP), first photo right after a restart | 4.5 s | 0.4 / 0.5 s |
| GPU, 10-15 s after a restart | 3.0-3.5 s | 3.1-3.5 / 3.6 s |
| **GPU, sent the instant the server starts** | **7.0 s: over the limit** | 3.3 / 3.7 s |
| No GPU, 10 s after a restart | 2.0 s | 0.8 / 0.8 s |

- **Saved dish names are what make the big model usable.** Encoding a name takes ~25 ms, so a 140-dish menu would add ~3.5 s. Names are saved next to the database (`dish_embeddings_*.pt`, 4-8 MB). The first server start encodes ~900 names in the background (about 20 s); photos are slower until that ends.
- A new day usually adds 0-50 unseen dishes, so its first photo should take up to ~1.3 s longer (estimated, not measured).
- The big model on the CPU takes 7.5 s just to read the photo, so it's only used with a GPU.
- **Docker can't use the Mac's GPU, so `scripts/demo.sh` runs the small model.** The Docker image was not rebuilt or tested here (Docker wasn't running).

## Side effects
- **Portion suggestions changed.** On the 35 labeled dishes CLIP suggested 1.5x 18 times, 1x 16 times and 0.75x once. The new model suggests 1x 20 times, 0.75x 13 times and 1.5x twice. We have no measured portions, so neither is known to be right.
- **Memory:** the big model takes about 1.8 GB. `MACROS_PHOTO_DEVICE=cpu` switches to the small one.
- Sideways phone photos are now turned upright first. Turning the test plates by 90 degrees changed the result by at most 1 dish, so this wasn't a cause of the bad guesses.

## Reproduce
```bash
.venv/bin/python -m ml.evaluate                 # the app's score; add --any-meal
.venv/bin/python -m ml.experiment_d             # all 768 combinations, ~6 min
.venv/bin/python -m ml.experiment_d --any-meal  # the same with the whole day's menu
.venv/bin/python -m ml.benchmark_api --wait 15  # timing, ~1 min
```

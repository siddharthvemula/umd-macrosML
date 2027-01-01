# Next steps

## Current status (2026-12-29)

- Done: scraper, API, React frontend, zero-shot CLIP photo guesses (ML v1), deploy prep (device IDs, privacy notice, photo metadata stripping, Docker image) and UI polish.
- 591 tests pass (453 pytest + 138 Vitest).
- Added 2026-12-30: everything needed to host it on Vercel for $0 (Postgres, private photo storage, separate photo model, daily scrape). Not deployed yet; follow `DEPLOY.md`.
- Added 2026-12-29: UMD redesign (week strip for previous days, streak, dark/light, tabs and a + button). README screenshots still show the old look; retake them with real data.
- Added 2026-12-29: tick several dishes on a photo and log them with one button (`POST /meals/batch`). README screenshots still show the old photo screen; retake them.
- Added 2026-10-23: condiment filter for CLIP, portion stepper with CLIP portion suggestions, `scripts/demo.sh`. Menus scraped through 2026-10-30.
- Eval set is 11 labeled plates (2026-11-04): top-1 54.5% / top-3 72.7% / recall@5 38.5%. Menus scraped through 2026-11-04.
- Phase B (2026-11-10): tried ingredients in the prompt, prompt-wording ensembles and meal-only candidates; none beat the baseline, so no code changed (see DECISIONS.md).
- Experiment C (2026-12-29): tried SigLIP, CLIP ViT-L/14, a history prior and test-time augmentation. None met the adoption rule, so the app is unchanged. Best: SigLIP so400m + TTA, top-3 90.9% / recall@5 56.7%, but 10.3 s/photo (see `ml/results/experiment_c.md`).
- Experiment D (2026-12-29): SigLIP looking at the plate in tiles replaced CLIP. Dishes found: 13 -> 26 of 35 on a Mac's GPU, 21 of 35 in Docker (see `ml/results/experiment_d.md`).
- Photo screen has a Day picker (2026-11-10): upload a plate from a past day; its menu is scraped automatically if missing, and the meal and training photo are saved under that day.
- Not hosted yet. To share it, run it in Docker on the Mac and expose it with a temporary Cloudflare tunnel.

## Demo in one command

```bash
chmod +x scripts/demo.sh   # once
scripts/demo.sh
```

- It stops any old `macros` container, rebuilds the image, starts the app, waits for `/api/health`, opens the Cloudflare tunnel, and prints only the public `https://….trycloudflare.com` link. Wait ~10 seconds before opening it; if a device opens it too early, its DNS can cache "not found" for a while.
- It keeps the Mac awake (`caffeinate`) while it runs. Keep the lid open and the charger plugged in.
- Control+C stops the tunnel, caffeinate and the container.
- Scrape menus first (step 2 below). The script doesn't scrape.
- If something fails, it prints one line saying which step and where its log is.

## Run it by hand: Docker + Cloudflare tunnel

```bash
# 1. Build the image (once, and again after code changes)
docker build -t macros .

# 2. Scrape today's menus into docker-data/ (once a day; takes ~10 min)
docker run --rm -v "$PWD/docker-data:/data" macros python -m scraper.daily_scrape

# 3. Start the app in the background at http://localhost:8080
docker run -d --name macros -p 8080:8080 -v "$PWD/docker-data:/data" macros

# 4. Share it: a temporary public https URL that forwards to the app
cloudflared tunnel --url http://127.0.0.1:8080 --protocol http2
```

- The tunnel must point to `http://127.0.0.1:8080` (the Docker port).
- Keep `--protocol http2`. It makes the tunnel use TCP instead of QUIC (UDP), which some networks block.
- Copy the `https://….trycloudflare.com` URL that `cloudflared` prints. The URL is new each time the tunnel restarts, and it only works while the Mac is awake and both commands are running.
- Stop the app with `docker stop macros && docker rm macros`. Ctrl+C stops the tunnel.

## Remaining tasks (optional, in this order)

1. **Log 15–20 plate photos.** Log real dining hall meals through the photo screen, picking the right dishes each time. Each logged photo becomes labeled data.
2. **Run the evaluation** on those photos:
   ```bash
   docker run --rm -v "$PWD/docker-data:/data" macros python -m ml.export_training_data
   docker run --rm -v "$PWD/docker-data:/data" macros python -m ml.evaluate --training
   ```
   Record top-1 / top-3 / recall@5 in `DECISIONS.md`.
3. **Share with the club.** Send them the tunnel URL and collect feedback and usage.
4. ~~**Filter condiments from the CLIP candidates.**~~ Done 2026-10-23 (`ml/candidates.py`). Results are in `DECISIONS.md`: no change for the best wording on 3 photos. Re-check once more photos are labeled.
5. **Real hosting.** Deploy the Docker image (Fly.io is the leading option; see the Deploy section of `DECISIONS.md`), with a mounted volume for `/data` and a scheduled daily scrape.
6. ~~**Cache dish-name embeddings for SigLIP so400m.**~~ Done 2026-12-29 (`ml/plate_scorer.py`).
7. ~~**Fix the hand-labeled eval's default database.**~~ Done 2026-12-29; it now stops if any plate can't be scored.
8. **Rebuild and test the Docker image.** The Dockerfile now downloads SigLIP base, but it hasn't been built since the change.
9. **Check portion suggestions.** The new model suggests smaller portions than CLIP did, and we have no measured portions to say which is right.

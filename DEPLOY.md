# Putting the app online for $0

Everything runs on Vercel's free Hobby plan, with a free Neon database. The reasons are in
`DECISIONS.md` under "Hosting for $0". None of this has run on Vercel yet, so expect to fix a
thing or two the first time.

| Part | Where it runs | Built from |
|---|---|---|
| React pages | Vercel | `frontend/` |
| API | Vercel container | `Dockerfile.api` |
| Photo model | Vercel container, no public address | `Dockerfile.photo` |
| Meals, menus, nutrition | Neon (Postgres) | `db/database.py` |
| Plate photos | Vercel Blob, private | `ml/photo_store.py` |

## 1. Set up the project (Vercel website, ~10 minutes)

1. **Add New > Project**, and import `umd-macrosML`. Stay on the Hobby plan. If it asks for a
   framework, choose **Services**: `vercel.json` describes the rest. The first deploy may fail,
   because the settings below aren't there yet. That's fine.
2. In the project's **Storage** tab, create a **Neon** database on the free plan. Connect it to
   **Production** only, so test deploys can't touch real meals. This adds `DATABASE_URL`.
3. In **Storage**, create a **Blob** store with **private** access, also Production only. The app
   needs `BLOB_READ_WRITE_TOKEN`; check that it's listed under **Settings > Environment Variables**.
4. Under **Settings > Environment Variables**, add `CRON_SECRET` for Production. Make one with
   `openssl rand -hex 32`.
5. Redeploy.

Never paste these values into a file, a commit or a chat.

## 2. Check it works

1. Open `https://<your-app>.vercel.app/api/health`. It should say `{"status":"ok"}`.
2. **Can Vercel reach UMD's site?** Go to **Observability > Schedules > daily-menus > Run Schedule**, then
   read its log. "533 menu entries" is good. "ERROR ... menu failed" for both halls, on a day
   the halls are open, probably means UMD blocks cloud servers: see "If UMD blocks Vercel" below.
3. Upload a plate photo. Then look at the photo model's memory in **Observability**: it has to stay under 2 GB.

## 3. Bring your meals over (on the laptop)

1. In the hosted app, log any one dish. Note the 8-character device code under Privacy.
2. Note the device code in the laptop version too.
3. Copy the database address from Neon, then run:

```bash
read -s DATABASE_URL && export DATABASE_URL   # paste the address, press Enter: nothing is shown or saved
.venv/bin/python -m db.move_to_hosted --from-db docker-data/macros.db --old-device OLDCODE --new-device NEWCODE
unset DATABASE_URL
```

Use whichever file your laptop version uses: `docker-data/macros.db` (Docker) or `data/macros.db`.
You can run it once per file. Running it twice adds nothing, and nothing on the laptop is deleted.

## If UMD blocks Vercel

The laptop can do the daily scrape instead, straight into the hosted database:

```bash
.venv/bin/python -m scraper.daily_scrape   # with DATABASE_URL set as above
```

## The free limits

- **4 hours of computing a month.** Past that, Vercel pauses the whole site. That's why the site
  stops at 30 photos a day (`SITE_PHOTOS_PER_DAY` in `api/deps.py`). Check **Usage** now and then.
- **1 GB of photos and 2,000 uploads a month.** If that runs out, photo guesses still work, but photos aren't saved.
- **1 GB of database.**
- Neither Vercel's Hobby plan nor Neon's free plan charges you for going over. They pause instead.

# Putting the app online for $0

Everything runs on Vercel's free Hobby plan, with a free Neon database. The reasons are in
`DECISIONS.md` under "Hosting for $0". Both containers ran on the laptop with
Vercel's free limits (2 GB, 1 CPU), but nothing has run on Vercel yet, so expect to fix a
thing or two the first time.

| Part | Where it runs | Built from |
|---|---|---|
| React pages | Vercel | `frontend/` |
| API | Vercel container | `Dockerfile.api` |
| Photo model | Vercel container, no public address | `Dockerfile.photo` |
| Meals, menus, nutrition | Neon (Postgres) | `db/database.py` |
| Plate photos | Vercel Blob, private | `ml/photo_store.py` |

## 1. Create the project (browser, vercel.com)

Merge the hosting pull request first: Vercel builds whatever is on `master`.

1. Click **Add New > Project** and import `umd-macrosML`. Stay on the **Hobby** plan.
2. Leave **Root Directory** as the top of the repo. Set the framework preset to **Services**.
3. Click **Deploy**. The pages should build, but the app won't work yet: it has no database.

## 2. Add the database and photo storage (browser, in that project)

1. **Storage > Create**, pick **Neon**, choose the **Free** plan, and a region near Washington, D.C.
   Connect it to your project with only **Production** ticked. This adds `DATABASE_URL`.
2. **Storage > Create Storage > Blob > Continue**. Choose **Private**, and tick **Add a read-write
   token env var to this connection**. Our containers need that token. Click **Create**.
3. Open the new Blob store's **Projects** tab, click **⋯** next to the project, choose **Update
   Project Connection**, and leave only **Production** ticked. Test deploys then can't touch real photos.

## 3. Add the password for the daily scrape (Terminal, then browser)

1. In Terminal, run `openssl rand -hex 32 | pbcopy`. It copies a random password without showing it.
2. In the project, open **Settings > Environment Variables**. Add `CRON_SECRET`, paste, tick only
   **Production**, and save.
3. Check that `DATABASE_URL` and `BLOB_READ_WRITE_TOKEN` are in that list too.
4. Open **Deployments**, click **⋯** on the newest one, then **Redeploy**. Settings only apply to new deploys.

Never paste these values into a file, a commit or a chat, including Claude Code.

## 4. Check it works (browser)

1. Open `https://<your-app>.vercel.app/api/health`. It should say `{"status":"ok"}`.
2. Go to **Observability > Schedules > daily-menus > Run Schedule** and look for the line that starts
   with "Daily job:" in the project's **Logs** (runtime logs, not CDN requests).
   - "533 menu entries": it works.
   - "no menu posted": UMD answered, but the hall is closed that day. Vercel isn't blocked.
   - "ERROR ... menu for ... failed" for both halls, and the run shows as failed: Vercel couldn't
     get the menus. If the message says 403, UMD blocks cloud servers: see "If UMD blocks Vercel" below.
3. Upload a plate photo and check that you get guesses. Then check in **Observability** that the
   photo model stayed under 2 GB of memory.

## 5. Bring your meals over (Terminal on the laptop)

Do this in Terminal, not in Claude Code, because it needs the database address, which holds the password.

1. In the hosted app, log any one dish. Note the 8-character device code under Privacy.
2. Note the device code in the laptop version too.
3. Copy the database address from the Neon page in Vercel's **Storage** tab, then run:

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
  stops at 20 photos a day (`SITE_PHOTOS_PER_DAY` in `api/deps.py`). A paused
  site doesn't come back by itself, so check **Usage** after the first week.
- **1 GB of photos and 2,000 uploads a month.** If that runs out, photo guesses still work, but photos aren't saved.
- **1 GB of database.**
- Neither Vercel's Hobby plan nor Neon's free plan charges you for going over. They pause instead.

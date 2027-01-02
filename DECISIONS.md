# Decisions

One or two lines per real choice: what we picked, what we didn't, and why.

## Setup
- **Database: SQLite now, Postgres at deploy.** SQLite is a single file with no server to run, which suits local development. Postgres handles many users writing at once, which we'll need once the app is hosted.

## Scraper
- **Data source: nutrition.umd.edu HTML, not an API.** The site has no public API. Pages are server-rendered (ASP.NET), so the menu is already in the raw HTML. That means `requests` + BeautifulSoup is enough and we don't need a headless browser like Selenium.
- **Scraping rules:** There's no robots.txt (404), so no crawl rules are declared. We still follow our own: scrape at most 1–2 times a day, wait between requests, and cache everything in our database.
- **Python 3.12 (Homebrew) in a `.venv`, replacing the Mac's built-in 3.9** before starting the backend. We get newer syntax like `str | None`, and the urllib3/LibreSSL warning goes away. Always run things with `.venv/bin/python`.
- **"No menu" vs "broken page" are different outcomes.** The parser returns `[]` only when the page literally says "NO DATA AVAILABLE". Any other empty page raises `MenuPageFormatError`, so a UMD redesign can't be silently mistaken for "no menu posted".
- **Item IDs: UMD's `RecNumAndPort`** (e.g. `080603*4`) rather than item names. Names can repeat or change, but the ID is what the nutrition label URL needs.
- **Tests run on saved real pages** (`tests/fixtures/`): a full menu, a menu with dinner missing, and an empty day. They're fast, work offline, and don't load UMD's servers.

## Nutrition label parser
- **Fixed fields for nutrients, not a dict.** `NutritionLabel` has named fields (`protein_g`, `carbs_g`...) so the database and API know exactly which columns exist. The four macros are required; a label missing one raises `LabelPageFormatError`.
- **Match nutrients by label text, not table position.** If UMD reorders rows, "Protein 15g" is still found.
- **Precise calories (240.8 from the detail table), not the rounded big number (241).** Rounding errors would grow when we multiply by portions like 1.5x.
- **Blank values become `None`, not 0.** UMD leaves some cells empty (`Trans Fat - - - g`); "unknown" is different from "zero". The banana fixture covers this.

## Fetcher
- **Fetching is kept separate from parsing.** `fetcher.py` only downloads HTML and the parsers only read it. Parsers get tested on saved pages, the fetcher on a fake network, and neither test needs the real site.
- **Fake session + fake clock instead of the `responses` library.** We pass fakes into `Fetcher` (dependency injection), so tests need no extra package and don't really sleep.
- **A class, not functions,** because it has to remember the HTTP session and the time of the last request, which the 2s polite delay needs.
- **Errors are wrapped in one `FetchError`.** Timeout, connection failure and 4xx/5xx all become one exception with a readable message, so callers catch one thing.
- **No file cache or retries yet.** The database will act as the cache, and at 1–2 scrapes a day failing loudly beats retrying.

## Database
- **Built-in `sqlite3` with plain SQL, not SQLAlchemy.** No install, and we see the real SQL. Revisit SQLAlchemy when we switch to Postgres at deploy.
- **Two tables: `items` (nutrition per dish) and `menu_entries` (what's served when/where).** A dish served daily stores its nutrition once, and `has_nutrition` lets the scraper skip re-fetching it. The database acts as the cache.
- **No foreign key from `menu_entries` to `items`; the menu keeps the dish name.** If one label download fails, the rest of the menu still saves, and `get_menu` shows that dish with `nutrition=None` (LEFT JOIN).
- **Re-scraping a day replaces it (delete + insert in one transaction), not merges.** Dishes UMD removes disappear, and a failed save leaves the old menu intact.
- **Upsert for nutrition (`ON CONFLICT ... DO UPDATE`).** Re-saving a dish updates it instead of erroring or duplicating.
- **Allergens stored as JSON text; dates as ISO text (`2026-10-12`).** SQLite has no list or date type, and ISO dates sort correctly as text.
- **Tests use `:memory:` databases.** Each test gets a fresh, empty DB with no files to clean up.

## Daily scrape
- **One script (`scraper/daily_scrape.py`) wires fetcher → parsers → database.** Run by hand with `python -m scraper.daily_scrape [--date YYYY-MM-DD]`; scheduling it (cron) waits until deploy.
- **A failed menu page stops that hall *before* `save_menu`.** `save_menu` replaces the whole day, so saving nothing would wipe a good menu from an earlier run. Exit code 1 so a scheduler can notice.
- **A failed label is logged and skipped, not fatal.** The dish still appears with `nutrition=None`, and the next run retries it because `has_nutrition` is still False.
- **Each recipe ID's label is fetched once per run** (same dish at lunch and dinner). The first run is about 300 labels × 2s ≈ 10 min; later runs only fetch new dishes.
- **Summary counts saved rows, not parsed ones.** UMD lists some dishes at several stations in one meal (645 parsed → 533 saved for South Campus), and the DB keeps one per meal.
- **`HALLS` dict, South Campus = 16** (ID taken from the site's hall dropdown). Adding a hall later means adding one line.
- **Added Yahentamitsi = 19** (same dropdown). Hall name kept short ("Yahentamitsi", not "Yahentamitsi Dining Hall") so its API slug is `yahentamitsi`.
- **"No nutrition published" is its own outcome (`NutritionNotAvailableError`), not a failure.** Same idea as "no menu" vs "broken page": UMD shows a "Nutritional Information is not available" box for some dishes (e.g. Maryland Crab Soup), and that's normal. A missing macro *without* that box still counts as a broken page. Detected by the `labelnotavailable` CSS class, not the text, because normal labels say "not available" in a footnote. It's a subclass of `LabelPageFormatError` so older `except` blocks still catch it.
- **No-data dishes aren't saved, so every run checks them again.** UMD may add the data later, and it costs one request per dish per day.

## Backend API
- **FastAPI, not Flask.** Type hints become request validation (a bad `?date=` is an automatic 422) and interactive docs at `/docs` for free.
- **Pydantic response models (`api/schemas.py`) separate from the DB dataclasses.** The database can change shape without breaking the frontend's JSON.
- **One SQLite connection per request via `Depends(get_db)`, with `check_same_thread=False`.** FastAPI may run the dependency and the endpoint on different threads; that's safe because no two requests share a connection.
- **"Today" = Eastern time (`get_today`), not the server clock.** A UTC server would show tomorrow's menu after 8pm on campus. It's also a dependency, so tests pin the date.
- **Tests swap dependencies (`app.dependency_overrides`) and use a temp DB *file*, not `:memory:`.** Every `:memory:` connection is a separate empty database, so the test's seeded data wouldn't be visible to the API's connection.
- **Hall IDs are slugs (`south_campus`) built from the scraper's `HALLS`.** No spaces in URLs, and adding a hall to the scraper adds it to the API.
- **`/menu` returns a flat item list (each with its `meal`), not grouped by meal.** Grouping is display logic for the frontend. Unknown hall → 404; a day with nothing stored → 200 with `items: []`.
- **Kept `httpx` for `TestClient`, didn't switch to `httpx2` yet.** Starlette shows a deprecation warning, but the tests work fine; we'll switch when it actually breaks or during a dependency upgrade.
- **`GET /items/{recipe_id}` returns 404 when we have no label,** whether the ID is wrong or the dish's label just hasn't been scraped. The frontend treats both the same ("no nutrition info").
- **Shared API test fixtures live in `tests/conftest.py`,** which pytest loads automatically, so each API test file gets the same `client` (temp DB + fixed date) without copying it.
- **Meal logs copy the dish's macros at log time (`meal_logs` table), per serving, plus `servings`.** A log is history: re-scraping a dish must not change yesterday's totals. Storing per-serving + servings (not pre-multiplied totals) keeps the raw facts, so "edit servings" can be added later. Only the 4 macros are copied; the full label stays in `items`.
- **Can't log a dish with no stored nutrition (404).** We can't count macros we don't know.
- **Daily totals are summed in SQL (`SUM(calories * servings)`, `COALESCE` → 0 for empty days),** not in Python. The database does the adding, and it's one query however many meals there are.
- **Servings: any number in (0, 5], validated by Pydantic `Field(gt=0, le=5)`.** The 0.5/1/1.5/2 buttons are a frontend choice; ML v2 will estimate portions like 1.3.
- **Round to 1 decimal only in the API's output (`round_macro`).** The DB keeps exact values so rounding errors don't add up; the JSON shows `164.7` instead of `164.70000000000002`.
- **`POST` returns 201 Created, `DELETE` returns 204 No Content,** the standard HTTP codes for "made something" and "done, nothing to send back".
- **`POST /meals` takes an optional `date`** so last night's dinner can be logged after midnight. Left out for now: `user_id` (single user until deploy), a breakfast/lunch/dinner field, and editing a log (delete + re-log).

## Frontend
- **React + Vite in `frontend/`, plain JavaScript (not TypeScript), plain CSS (not Tailwind).** Fewer new things to learn at once; both can be added later.
- **Vite dev proxy (`/api/*` → FastAPI on :8000), not CORS.** The browser sees one origin, so the backend needed no changes. At deploy we'll serve both from one domain or add CORS then.
- **Every backend call lives in `src/api.js`.** Components never build URLs; tests fake one module. All failures become one `ApiError` (message + status), same idea as the scraper's `FetchError`. FastAPI's `detail` string becomes the message; "can't reach the server" has `status: null`.
- **Tests: Vitest + Testing Library + jsdom,** plus `jest-dom` (matchers like `toBeInTheDocument`) and `user-event` (realistic clicks/typing). API tests stub the global `fetch` with `vi.stubGlobal`, so no backend runs.
- **Menu screen split into `MenuView` (fetches, holds state) and `MenuList` (display only), with grouping in a pure `groupByMeal()` (`menu.js`).** The pure function is tested without React; the display component can't get loading logic tangled into it.
- **Meals sorted Breakfast → Brunch → Lunch → Dinner, unknown meal names last.** The API's order isn't guaranteed to be the day's order.
- **Hall switch ignores late answers (a `stale` flag in the effect cleanup).** Otherwise a slow South Campus response arriving after you picked Yahentamitsi would show the wrong menu.
- **State is reset in the dropdown's change handler, not inside the effect** (the linter's `set-state-in-effect` rule): React suggests updating state from the event that caused the change, which avoids an extra render.
- **Component tests mock the whole `api.js` with `vi.mock`,** keeping the real `ApiError`. `vi.resetAllMocks()` before each test so fake answers can't leak between tests.
- **One click logs a dish: tapping a portion button (0.5x/1x/1.5x/2x) logs right away,** no separate "Log" button. Fewer taps in a dining hall line; a mistake is fixed by deleting it (step 4 dashboard).
- **Logging lives in `MenuView` (`handleLog`); `MenuList`/`PortionButtons` just call `onLog`.** One component talks to the API; the rest only display. This is "lifting state up" in React.
- **Buttons are disabled while that dish's request is in flight (`loggingId`),** so a double-click can't log twice. Dishes with no nutrition get no buttons (the API would 404 anyway).
- **The confirmation uses the calories the server sent back,** not ones computed in the browser, so it shows exactly what was saved.
- **Dashboard split like the menu: `DashboardView` (fetches, deletes) + display-only `MacroTotals` and `LoggedMealsList`.** Summary and logs load together with `Promise.all`, one wait instead of two.
- **Screens stay in sync through a counter in `App` (`logCount` → `refreshKey`), not by moving all meal data into `App`.** The menu only needs to say "something changed"; the dashboard reloads itself. `MenuView` calls `onLogged` only after a *successful* log.
- **After a delete, totals are reloaded from the server, not subtracted in the browser.** Same rule as the log banner: show what the server has, no rounding drift.
- **Totals shown as whole numbers** (the API keeps 1 decimal). A tenth of a gram is noise on a daily total.
- **No daily goals/progress bars and no chart library yet.** There's nowhere to store goals in the backend; four number tiles need no install.

## ML v1 (Phase 4, planned)
- **Zero-shot CLIP (`openai/clip-vit-base-patch32` via Hugging Face `transformers`), not training our own model first.** We only rank ~30 of today's dishes by image–text similarity, so a pretrained model needs no labeled training data to start.
- **Evaluation photos from Yahentamitsi, not South Campus.** 15–20 labeled plates (`ml/eval_photos/` + `labels.csv`, photos gitignored) measure top-1/top-3 accuracy before we build on it.
- **The model is passed into the recognizer (dependency injection, like `Fetcher`),** so tests use a fake model and never download 600 MB.
- **Saving confirmed photo + dish (step 6) is part of Phase 4, not Phase 5,** so training data for fine-tuning starts piling up from the first real use.
- **Known v1 limit:** CLIP sees the whole plate as one image, so multi-dish plates are handled by the user picking several of the top 5 guesses.
- **Eval labels in `ml/eval_photos/labels.csv`: one row per photo (`photo,date,hall,meal,dishes,notes`), dishes as exact menu names joined by `;`.** You can't see recipe IDs in a dining hall, but you can see names in our app. The eval script will match names to that day's stored menu. `;` because some dish names contain commas. Photos stay gitignored (big, personal); only the labels file is committed.
- **The candidate list is ~250 dishes per meal at Yahentamitsi, not ~30** (it includes salad bar toppings and condiments like Butter). The eval will tell us whether we need to filter that list down.
- **Steps in plan order: evaluate (Step 3) before the API/UI (Steps 4–6).** Considered moving it last, but measuring CLIP first tells us whether the rest is worth building on.
- **Label rules:** a dish that isn't on that day's menu stays out of `dishes` and goes in `notes` as `not on menu: ...` (we can't score a guess that was never a candidate). A photo whose menu we don't have or can't match gets notes starting `menu unavailable`, and the eval skips it.
- **Lettuce etc. labeled by what's on the plate** ("Shredded Lettuce", not "Chopped"), even when several stations serve a similar item. Near-duplicate names are a known source of "wrong" top-1 guesses.
- **Menus scraped ahead (14 days), but they're UMD's plan, not what was served.** Re-scrape on the day (the daily run replaces the day) so eval photos match the final menu.
- **Step 1: torch, transformers, Pillow, python-multipart pinned in `requirements.txt`.** `ml/spike.py` is a throwaway try-out. First result: on the taco-bar plate, CLIP's #1 guess was right and 5 of its top 10 were on the plate (209 candidates). On the pita plate only the red onion (#1) was right, since the pita/tzatziki details are hard to see.
- **Step 2: `ml/recognizer.py` injects our own `ImageTextScorer` (a `Protocol` with one `score()` method), not the Hugging Face model.** Faking HF's model would mean copying its tensor outputs; a fake `score()` is 3 lines. `ClipScorer` is the real one and loads CLIP once.
- **The recognizer takes plain dish names, not DB rows.** It stays independent of SQLite; the eval script and API fetch the menu and map names back to recipe IDs. Duplicate names are scored once.
- **Softmax in `rank_menu_items`, not in the scorer,** so the fake can return simple numbers and the probability math is still tested. Scores sum to 1 over *all* candidates, not just the top 5.
- **The prompt template is a parameter (`{name}` slot)** so Step 3 can compare wordings without code changes.
- **`load_photo` raises `BadPhotoError` for empty, non-image, or truncated bytes** (it decodes the pixels right away), so Step 4 can return a 400 instead of crashing inside the model.
- **No automated test loads real CLIP** (600 MB). Step 3's eval on real photos is the real check for `ClipScorer`.
- **Step 3 metrics: top-1 hit (is the #1 guess on the plate), top-3 hit (any of the top 3 on the plate), recall@5 (share of the plate's dishes found in the top 5).** A plate has several dishes, so plain "accuracy" doesn't fit; recall@5 matches the UI, where you pick from 5 guesses.
- **Label names not on the stored menu are warned about (with a "did you mean" from `difflib`) and left out of scoring,** not counted as misses. Otherwise a typo in labels.csv would look like a model failure. Photos with no menu, a missing file, or no matching dishes are skipped with a printed reason.
- **Each run appends one row per wording to `ml/eval_history.csv` (committed),** so re-runs with more photos show a trend.
- **First run (n=3, 2026-10-15):** `"a photo of {name}, a dining hall dish"` was best: top-1 67%, top-3 67%, recall@5 33%. `"{name}"`: 33/67/21. `"a photo of {name}"`: 0/67/22. Too few photos to trust; one photo moves a score 33 points. Plate 02 (fried chicken thighs, fries, shrimp pasta) only got 1 hit in the top 5. Long sandwich and pasta names in the top 5 suggest the ~200-dish candidate list needs filtering.
- **Step 4: `POST /recognize` is a multipart upload (`photo` file + `hall` + optional `meal` form fields), not JSON with base64.** That's how browsers send files natively, and base64 makes the upload ~33% bigger. Always uses today's menu (`get_today`).
- **CLIP loads on the first photo (`get_scorer`, cached with `lru_cache`), not at server start.** The server starts instantly and the menu/meal endpoints never pay for a 600 MB model. It's a dependency, so tests swap in a fake scorer like they swap the DB.
- **Only dishes with nutrition are candidates,** since a guess you can't log (`POST /meals` → 404) wastes a top-5 slot. Each guess includes `recipe_id` + nutrition so the UI can log it with no extra request.
- **Errors: 400 not an image, 413 over 10 MB, 404 unknown hall; no menu (or no dishes for that meal) → 200 with `guesses: []`,** same rule as `/menu`. `meal` matches case-insensitively.
- **Plain `def` endpoint, not `async def`.** CLIP is slow CPU work; FastAPI runs plain `def` on a worker thread, so one photo doesn't block other requests.
- **Not yet: filtering the ~200 candidates.** That's an ML decision for when there are more eval photos. Real-CLIP check on plate 03: 4 of the top 5 were on the plate.
- **Step 5a: `recognizePhoto()` in `api.js` sends `FormData` and doesn't set `Content-Type`.** The browser has to write the multipart header itself, because it includes a random "boundary" string. An empty `meal` is left out, so the backend uses the whole day's menu.
- **Step 5b: one hall picker for the whole app (`HallPicker`, state in `App`), not one per screen.** You pick the hall once and both the photo and menu screens follow it. `MenuView` now takes `hallId` as a prop instead of loading halls itself.
- **Switching halls resets screens with `key={hallId}`, not by clearing each state by hand.** A new key makes React start the component fresh, so no old menu, photo or guesses are left over. The old "reset in the change handler" code isn't needed anymore.
- **Logging logic moved into a custom hook (`useMealLogger`) plus a `LogBanner` component,** shared by the menu and photo screens instead of copying ~20 lines.
- **The photo is analyzed as soon as it's picked (no "Analyze" button), and changing the meal re-analyzes it.** Inputs are disabled while a request is in flight, so two answers can't race, which is simpler than a `stale` flag.
- **`<input type="file" accept="image/*" capture="environment">`, no camera library.** Phones open the back camera directly; desktops get a file picker. The preview uses a `blob:` URL that is revoked when replaced, so photos don't pile up in memory.
- **Scores shown as "% match", with "<1%" for tiny ones.** Softmax over ~200 dishes makes even right guesses small, and "0%" would look broken.
- **Not done: resizing photos in the browser before upload** (phone photos fit under the 10 MB limit; 413 covers the rest), and **"none of these are right"** (log from the menu for now; corrections are Step 6).
- **Step 6a: the training label is the log itself.** `/recognize` saves the photo and returns a `photo_id`. A dish logged with that `photo_id` (`meal_logs.photo_id`) means "this dish was on this plate". We didn't add a separate "confirm" request, because the browser would have to upload the photo twice. Deleting a wrong log removes its label too.
- **Image files on disk (`ml/training_photos/`, gitignored), with info in a `photos` table.** Databases are bad at big files. The original bytes are saved unchanged under a random UUID name, and the extension comes from the image's real format, not the uploaded filename. The file is written before the DB row, so a row never points to a missing file.
- **Only photos with guesses are saved.** With no menu there's nothing to label. Bad images are rejected before saving. Photos nobody logs from are kept for now (cleanup later).
- **`photo_id` is checked in the API (404 if unknown), not with a SQLite foreign key.** SQLite ignores foreign keys unless you turn them on per connection, and a clear 404 message is friendlier anyway.
- **Tiny migration (`ADDED_COLUMNS` + `ALTER TABLE`) instead of a migration tool like Alembic.** `CREATE TABLE IF NOT EXISTS` never changes an existing table, so the existing `macros.db` needed the new column added. One list entry per new column is enough until Postgres.
- **The photo folder is a dependency (`get_photo_dir`).** Tests write photos to a temp folder, never into the real training data.
- **Step 6b: `useMealLogger(onLogged, photoId)` passes the photo's id to `logMeal`.** The photo screen keeps `photo_id` from the newest recognize result and clears it when a new analysis starts, so a log can't be linked to an old photo. `logMeal` only adds `photo_id` to the JSON when it's set, so menu logs send the same body as before.
- **Step 6c: `python -m ml.export_training_data` rebuilds `ml/training_photos/labels.csv` from the DB each run** (same columns as the hand-made `labels.csv`). The DB is the source of truth, so a deleted log also disappears from the export. Photos nobody logged from are left out. A dish logged twice from one photo is one label. `notes` holds `photo_id N` so a row can be traced back to the DB.
- **`evaluate.py --training` scores CLIP on photos from real use,** reading the export and the training photo folder. These runs aren't added to `eval_history.csv`, so the history keeps comparing the same hand-labeled set. Meal "Any" photos export with an empty meal, and `load_candidates("")` then uses the whole day, which is what `/recognize` did.
- ~~Known gap: the evaluator's candidates included dishes without nutrition.~~ Fixed below.
- **Step 6d: "Not listed? Search today's menu" on the photo screen.** If CLIP misses a dish, you find it by name and log it. It goes through the same `handleLog`, so it's linked to the photo like any guess. A missed dish is the most useful training example, because it shows exactly where the model went wrong.
- **Search is a pure `searchMenu()` in `menu.js`, shown by a display-only `MenuSearch`;** `PhotoLogView` still makes all the API calls. It matches anywhere in the name, ignoring case. It only lists dishes with nutrition, from the chosen meal, not already in the guesses, each once, at most 8. The search runs in the browser on the menu from `getMenu`, with no new search endpoint, because one hall's day is only a few hundred dishes.
- **The menu loads on the first "Not listed?" click, not with every photo,** and stays loaded for later photos at the same hall (switching halls remounts the screen). There's no button when no photo was saved (no guesses), since a correction needs a photo to attach to.
- **Not done: marking a guess as wrong.** Right now only what you *log* is a label. A guess you skip isn't recorded as "not on the plate". That kind of negative label could come in Phase 5.
- **Fixed: `evaluate.py` now leaves out dishes without nutrition, the same as `/recognize`.** Before, it scored CLIP against a bigger list than the app ever shows. Test written first. Earlier `eval_history.csv` rows used the old, bigger lists, so the next run isn't an exact comparison with them.

## Deploy (Phase 6)
- **Hosting not chosen yet.** Compared Fly.io (~$13/mo for 2 GB, recommended), Render (~$25, and its cron can't reach the web server's disk), Railway (~$12–15, same disk problem), HF Spaces (free but files wiped on restart), Oracle/Hetzner VPS (cheap, but you run the server yourself). Checking GitHub Student Pack credits first.
- **Keep SQLite on the server's disk, not Postgres (yet).** One server and a few students is fine for SQLite. Postgres would mean a second paid service and rewriting all the SQL. Switch when we need several servers or many users.
- **Step 1: paths come from env vars (`config.py`: `MACROS_DB_PATH`, `MACROS_PHOTO_DIR`, `MACROS_FRONTEND_DIR`), defaulting to the project folders.** The old `DEFAULT_*` names now read from `config.py`, so the scraper, export and evaluate scripts all follow the same setting with no changes. Empty value = unset.
- **Production entry point `api/server.py` mounts the API at `/api` and the built React app at `/`,** instead of adding `/api` to every route. The frontend already calls `/api/...` (Vite proxy), so the same code works in both places, one origin, no CORS. Tests and local dev still use `api.main:app` directly.
- **`create_server()` is a factory (`uvicorn --factory`)** so importing it never crashes before `npm run build`; a missing build gives a clear `RuntimeError` instead of a cryptic StaticFiles error.
- **`GET /health` runs `SELECT 1`, never touches CLIP,** so a host can poll it every few seconds cheaply.
- **Step 2: one user per device, no accounts.** The browser makes a random UUID once (`device.js`, saved in localStorage) and `api.js` sends it as `X-Device-Id` on every request. `meal_logs` and `photos` got a `device_id` column. Not chosen: logins/passwords (too much for v1). Known limit: anyone who copies your ID sees your log, and clearing site data starts a fresh log.
- **`get_device_id` dependency checks the header is a real UUID (400 otherwise) and normalizes it to lowercase.** Junk never reaches the DB, and one ID can't be split by spelling. Menus/halls/items need no ID; they're the same for everyone.
- **`device_id` is a required keyword-only argument (`*, device_id`) on every meal/photo DB function.** Python then refuses a call that forgets it, so no query can accidentally return everyone's meals.
- **Another device's log or photo is a 404, not a 403.** Same answer as "doesn't exist", so you can't probe which ids other students have.
- **Logs from before devices existed (`device_id` NULL) are hidden from everyone,** but stay in the DB and in the training-data export.
- **Daily cap: 20 saved photos per device per campus day → 429,** checked before CLIP runs. Stops one device or a script from filling the server's disk. Only *saved* photos count (ones with guesses).
- **`crypto.getRandomValues` fallback for making the UUID,** because `crypto.randomUUID` only exists on https/localhost and a phone testing over home Wi-Fi uses plain http. If localStorage is blocked, the ID lasts until reload instead of failing every request.
- **Step 3: privacy notice gates the camera.** The photo screen shows `PhotoNotice` (what's saved, why, who sees it, how to delete) and the file input appears only after "I understand", remembered in localStorage (`privacy.js`). The full text is also in a footer `<details>` box, which needs no state. Blocked storage = notice shows again next visit (safer side).
- ~~The notice said photos are saved exactly as uploaded, location included.~~ Replaced by EXIF stripping below.
- **Deletion by email with an 8-character device code,** not a "delete my data" button yet. The code finds the rows without showing the full ID, which is what keeps a log private. `CONTACT_EMAIL` in `privacy.js` is a UMD Terpmail address, so it's clearly tied to the student project.
- **"Not affiliated with UMD Dining" + "nutrition may not be exact" disclaimer** in the notice, since other students will rely on it.
- **Photos are re-encoded without metadata before saving (`clean_photo`),** replacing Step 6a's "save the original bytes unchanged". Phone EXIF can hold GPS location and the phone model, which we shouldn't keep for other students. Pillow writes no EXIF/XMP unless asked; the color profile (ICC) is kept. Cost: JPEG/WebP are re-compressed at quality 95 (visually the same), PNG stays lossless, other formats become PNG.
- **The pixels are rotated by the EXIF Orientation tag (`ImageOps.exif_transpose`) before the tag is dropped.** Phones store pixels sideways plus a "turn 90 degrees" tag, so removing the tag alone would save the plate on its side, which would also hurt training. Photos saved before this change still have their EXIF (they're all Sid's own).
- **One-time `python -m db.claim_old_data <device code>` gives pre-device logs/photos (NULL `device_id`) to one device.** It takes the 8-character code from the Privacy footer and looks up the full ID in the DB, so the full ID never has to be shown in the app. The catch: that device must have logged something first. Only NULL rows are updated, in one transaction, so a second run does nothing and other students' rows are never touched. (At the time of writing, the local DB had 0 old logs/photos.)
- **Step 4: one host-agnostic `Dockerfile`, no Fly config yet,** so the same image runs on whichever host the Student Pack check picks. Docker runtime locally: OrbStack (lighter than Docker Desktop on Apple Silicon, same `docker` commands).
- **Two-stage build:** a `node:24-slim` stage runs `npm run build`, and only `frontend/dist` is copied into the `python:3.12-slim` stage. Node and `node_modules` never ship, and FastAPI (`api/server.py`) serves the React files, so the image has one process and one port (8080).
- **CPU-only torch from PyTorch's own index (`download.pytorch.org/whl/cpu`).** The default x86 torch from PyPI includes ~3 GB of NVIDIA libraries a CPU server can't use. Installed before `requirements.txt` so pip doesn't fetch torch twice.
- **CLIP is downloaded during `docker build`, then `HF_HUB_OFFLINE=1`.** The server starts without a ~600 MB download and can't break because Hugging Face is down. Cost: a bigger image (3.6 GB: CLIP 1.2 GB, torch 0.8 GB). transformers saves CLIP twice (`pytorch_model.bin` + a `model.safetensors` copy), which is a possible 600 MB trim later.
- **DB and photos live in a mounted `/data` folder (`MACROS_DB_PATH=/data/macros.db`, `MACROS_PHOTO_DIR=/data/photos`), never in the image.** They survive rebuilds, and anyone holding the image can't read students' meals or photos. `.dockerignore` keeps `.env`, `*.db` and photo folders out, and `tests/test_dockerignore.py` guards those lines.
- **Runs as root for now.** Most hosts' volumes (Fly's included) are root-owned, so a non-root user needs extra permission setup. Revisit once the host is picked.
- **`HEALTHCHECK` calls `/api/health` with Python's urllib,** because the slim image has no curl.
- **Lesson: a full disk corrupted Docker's build cache.** The build ran out of space while saving, and the next "cached" rebuild produced an image whose `.py` files were 0 bytes. Fix: `docker builder prune -af` + `docker build --no-cache`. Docker needs ~10 GB free.
- **Phone layout (checked at 390px): one `@media (max-width: 480px)` block in `index.css`, no CSS framework.** Dish rows stack (name → macros → buttons) instead of side by side, which squeezed names into ~120px; portion buttons become a full-width 4-column grid so they line up row to row. Desktop CSS is unchanged.
- **Every tappable thing is ≥44px tall on phones** (Apple's touch-target guideline). Portion buttons were 25px tall, Delete/"I understand" 21px. The file input's "Choose File" is sized via `::file-selector-button`, since the input itself can't be styled reliably.
- **How it was checked:** the app in a 390px-wide iframe in headless Chrome (headless Chrome has a minimum window width, so a plain 390px window isn't a real 390px viewport), with a script flagging any element past the right edge or under 32px tall. Throwaway, not committed.

## UI polish (frontend only, plain CSS)
- **Step 1: design tokens in `index.css`.** Every color, space, radius and font size is a CSS variable on `:root`; components only use the variables. Dark mode is one `@media (prefers-color-scheme: dark)` block that swaps just the color variables (it follows the phone/computer setting; no toggle). Not chosen: Tailwind or a UI kit (an extra build tool and new syntax to learn for one stylesheet), and a second dark stylesheet (two copies to keep in sync).
- **UMD red (`#e21833`) is the only accent; in dark mode the accent becomes a lighter red (`#ff4d61`)** because the real red is too dark to read as text on near-black. The header bar stays the real red in both themes, since it's the brand.
- **System font stack, not a web font** (San Francisco on iPhone, Segoe on Windows). It looks native and costs no download or extra request.
- **Layout: red header (title + the hall picker), then every screen is a `.card`.** The hall picker moved into the header because it controls the whole page. Meal names in the menu became `<h3>` under the card's `<h2>`, so headings stay in order for screen readers.
- **Screenshots for each step come from a throwaway Chrome DevTools-protocol script** (not committed). It sets a demo device ID, uses a real 390px viewport (`Emulation.setDeviceMetricsOverride`), forces light/dark, and holds `/recognize` answers 2.5s so loading states can be captured. It runs against a copy of the DB, so demo logs never touch real data.
- **Step 2: macro rings drawn with hand-written SVG (`MacroRing.jsx`), no chart library.** A ring is two `<circle>`s: a gray track and a colored one whose outline is one long dash (`stroke-dasharray` = circumference) shifted by the unreached part (`stroke-dashoffset`). Four rings didn't justify a ~50 KB chart package. Each ring is `role="progressbar"` with `aria-valuetext` ("400 of 2000") so screen readers get the numbers.
- **Daily goals in localStorage (`goals.js`), defaults 2000 cal / 150g protein / 225g carbs / 65g fat, editable via "Edit goals".** Keeps the backend untouched (the ask was frontend only). Downside: goals don't follow you to another device, the same limit device IDs already have. `cleanGoals()` rejects junk (empty, ≤0, >20000) per field and keeps the current goal instead, so one typo can't wipe a goal.
- **Ring colors were checked with a palette validator, not by eye** (light: `#e21833 #2563eb #0d9488 #9333ea`; dark: `#f2384f #3b82f6 #0d9488 #a855f7`; color-blind separation, lightness band, contrast). My first dark palette was too bright and failed. Over a goal, the ring turns amber *and* says "⚠ 15g over", so it never relies on color alone. The fill is capped at a full ring.
- **Loading skeletons (`Skeleton.jsx`) instead of "Loading…" text,** shaped like the real content so the page doesn't jump. A visually hidden "Loading…" stays for screen readers. The shine animation turns off under `prefers-reduced-motion`.
- **Step 3: menu stations are `<details>` boxes, closed by default,** with a dish count on each. A Yahentamitsi day is ~490 dishes, so an open list was a very long scroll; closed stations fit a meal on one phone screen. Same no-state, built-in element as the Privacy footer.
- **Search box filters by dish *or* station name (`filterMenu` in `menu.js`) and opens every station with a match.** Opening uses `open={isSearching}` plus a `key` that includes `isSearching`. `<details>` keeps its own open/closed state in the browser, so changing the key is how we tell React to reset it when the search clears. `filterMenu` is separate from the photo screen's `searchMenu`, because that one hides dishes without nutrition and caps at 8.
- **Dish rows: name first, then macros and "1 serving = 4 oz" in smaller gray text.** The station name moved off each row (it's the group now). The serving size was already in the API data, but we weren't showing it.
- **CSS gotcha: `.menu-filter` lost to `input[type='search']`** (a type + attribute selector beats one class), so the search icon was invisible. Fixed with `input.menu-filter`, found in the screenshot, not the tests.
- **Step 4: the upload is a `<label>` styled as a big red "📷 Snap a plate photo" tile, with the real `<input type="file">` visually hidden inside it.** Browsers barely let you style their "Choose File" button. Hidden with `.visually-hidden`, not `display: none`, so it's still keyboard-focusable and read by screen readers, and `:has(input:focus-visible)` draws the focus ring on the label. After a photo it becomes a smaller "Retake plate photo" button. Tests find the input by that visible text.
- **Results layout: photo left (240px) and guesses right on desktop, stacked on phones.** While CLIP runs, the photo gets a dark overlay with a spinner and "Analyzing photo…", and the guess column shows 3 skeleton rows.
- **Guesses are numbered cards: rank, name, "% match" badge, a thin match bar, full macros, portion buttons.** The bar shows the real score, not one scaled so the top guess fills it. A weak best guess (CLIP is often ~20% sure) should *look* weak, so students check it instead of trusting it.
- **Step 5: a success is a floating toast ("✓ Logged 1x Banana (110 cal).") that fades out after 3s; an error stays as an inline red box (`role="alert"`) until the next log.** The old inline green banner pushed the guesses down the page as it appeared. Errors don't auto-hide because they need reading.
- **The 3s timer lives in `useMealLogger` (`TOAST_MS`), not in a CSS animation's end event.** The hook clears the old timer on every log, so a second log within 3s isn't hidden by the first one's timer (there's a test for exactly that). Each result gets a new `id`, used as the toast's `key`, so React redraws it and the fade-in replays. Tests use Vitest fake timers (`shouldAdvanceTime: true`, so `userEvent` still works).
- **390px check, now automated in the screenshot script:** opens the goals form, then flags anything past the right edge and any button/select/input/summary under 44px. The only hit was the footer's "Privacy" toggle (21px), fixed with `min-height: 44px`. Final result: no overflow, no small targets.

## Demo prep (2026-10-23)
- **`scripts/demo.sh` runs the whole demo with one command** and prints only the tunnel link (build/tunnel output goes to log files). A `trap` on INT/TERM/EXIT stops cloudflared, caffeinate and the container, so Control+C or a failed step leaves nothing running. It waits for cloudflared's "Registered tunnel connection" line, not just the URL, because the URL is printed before traffic can flow.
- **The photo screen's privacy notice is now 2 short lines + a "Read more" button** (state + `aria-expanded`) that shows the full `PrivacyDetails`. The full text was a long wall before the camera. The footer still shows the full text. A button, not `<details>`, so the label can switch to "Show less". `.photo-notice button` became `.photo-notice-accept`, because the old selector would also have turned "Read more" into a red primary button.

- **CLIP candidates now skip condiments, sauces, dressings and the whole Salad Bar (`ml/candidates.py`, `is_candidate`).** `/recognize` and `evaluate.py` both call it, so the eval still scores exactly what the app shows. Yahentamitsi meals went from ~210 candidates to ~130. A skipped item can still be logged from the menu or the photo screen's search.
- **Rule: Salad Bar station → out; elsewhere, a name ending in a condiment word (sauce, dressing, syrup, gravy, salsa, butter, mayo, dip…) or a known condiment (Guacamole, Sour Cream, Pico de Gallo) → out.** A name with "with / w/ / in / no / &" or 6+ words is kept, because UMD names dishes after their sauce ("Vegetables in Vodka Sauce", "Tilapia Mushroom Tomato Herb Butter Sauce", "Meatball no sauce"). Words are matched whole, so "Shrimp Boil" isn't "oil". Checked against every non-Salad-Bar name in the DB (62 caught, all condiments). Not chosen: a hand-made list of every condiment (breaks when UMD adds one), or dropping the whole Salad Bar *except* its few real dishes (grilled cheese, smoothies), which would be overfitting the rule to today's menu.
- **Eval after filtering (n=3, 2026-10-23): the best wording is unchanged at top-1 67% / top-3 67% / recall@5 33%.** `{name}` went 21→22% and `a photo of {name}` 21→26% recall@5. But the scored dishes changed: Salsa Roja, Pico de Gallo, Guacamole, Sour Cream and Tzatziki were on the plates and are now left out. Counting only real dishes, the best wording finds the same ones as before. Counting the removed condiments as misses, its recall drops 33%→25%. So the filter cleans up the top 5 (no more "Thousand Island Dressing" guesses) but hasn't made CLIP find more real dishes yet. Three photos is too few to tell.

## Portion suggestions (2026-10-23)
- **Step 1: CLIP zero-shot picks small / medium / large per guess (`suggest_servings`), mapped to 0.75x / 1x / 1.5x, returned as `suggested_servings` on each guess.** Prompt: `"a {size} portion of {name} on a plate"`. It reuses the same `ImageTextScorer`, so no new model and the fake scorer still works in tests. Not chosen: real portion estimation (plate-as-ruler, Phase 5); this is a quick hint the student adjusts.
- **All 15 portion prompts (5 guesses × 3 sizes) go in one `score()` call,** so CLIP encodes the photo once, not 5 more times. Only the top 5 get a size, not all ~130 candidates.
- **A tie suggests 1x** (medium is listed first and `max()` keeps the first of equal scores). No signal should mean a normal serving, not small.
- **Real-photo check: it leans "large"** (8 of 10 dishes on the 3 eval plates). CLIP sees a full plate and can't tell which part is which dish. Treat it as a starting point; logged photos now record suggested vs chosen servings (Step 3), which is the data to measure and fix this.

- **Step 2: the four portion buttons became one `PortionStepper` (− / + from 0.5x to 3x in 0.25 steps, live "cal · protein · carbs · fat" for that amount, and a "Log 1.25x" button) on the menu, the photo guesses and the photo search.** A stepper can't log on tap like the old buttons did, so logging got its own button, which says the amount so you see what you're about to log. 3x stays under the API's 5x limit. On a guess it starts at `suggested_servings` with a "Suggested: 1.5x" tag; elsewhere it starts at 1x with no tag.
- **The math is pure functions in `portions.js` (`stepServings`, `macrosFor`, `formatServings`),** tested without React, same idea as `menu.js`. Quarter steps are exact in binary floating point, so 0.25 + 0.25… never shows as 1.2499999.
- **Menu rows dropped their per-serving macro line;** the stepper's live line shows the same numbers at 1x, and the test caught the duplicate. Guess cards keep "per serving" because they usually start at a suggestion other than 1x.
- **The amount is a `<span aria-live="polite">`, not `<output>`.** `<output>` counts as a "status" region, and the menu would have hundreds of them next to the real status messages (the search's "1 dish matches"). An existing test caught it.
- **Each stepper keeps its own amount in `useState`.** It resets for each new photo because the photo screen clears `guesses` (unmounting the cards) while analyzing.

- **Step 3: a dish logged from a photo guess saves both amounts: `meal_logs.suggested_servings` (CLIP's guess) next to `servings` (what the student chose).** One nullable column added through `ADDED_COLUMNS`, so existing DBs (including `docker-data/macros.db`) pick it up on the next `connect()`. Each (photo, suggested, chosen) row is a labeled example for checking or training the portion guess in Phase 5. Not chosen: a separate "portion feedback" table (a second write per log for the same facts).
- **The API rejects `suggested_servings` without a `photo_id` (422, Pydantic `model_validator`).** Only photo guesses have a suggestion, so one without a photo would be junk in the training data. Dishes found through the photo screen's search are linked to the photo but have no suggestion, so they store NULL. "NULL = CLIP never guessed this one" stays a clean signal.
- **The frontend passes it along without new state:** a guess object already carries `suggested_servings`, so `useMealLogger` sends `item.suggested_servings` (undefined for menu/search items), and `logMeal` only includes it with a `photo_id`. A test fixture caught that copying a guess (`{...TACOS}`) into a menu item also copied its suggestion, so menu fixtures are now built without it.
- **Checked end to end:** in the real app at 390px, a guess suggested at 1.5x, stepped down and logged at 1.25x, saved `suggested_servings=1.5, servings=1.25` with its `photo_id`.

- **Step 4: checked at 390px with a throwaway headless-Chrome script (DevTools protocol over Node's built-in WebSocket, no install), on a copy of the Docker DB with real CLIP.** Menu, photo guesses and photo search: no overflow, nothing tappable under 44px (− / + are 44px circles on phones, Log fills the rest of the row). The stepper changed live from 1x to 1.25x, and guesses started at their suggestion. The README screenshots still show the old buttons; retake them later.
- **Tests: 288 (198 pytest + 90 Vitest), up from 246 before today.**

## README wrap-up (2026-10-19)
- **README written for recruiters:** screenshots first, then a "How the ML works" section, Docker as the main way to run it (local dev moved into a collapsed section), and the exact test count (246: 164 pytest + 82 Vitest).
- **Screenshots are 390px phone shots in `docs/screenshots/`,** made with the same throwaway DevTools script against a copy of the DB, with a fake demo device ID. They're scaled to 520px wide to keep the repo small. The photo shot keeps an honest miss (carrots read as "Baked Sweet Potato") rather than a cherry-picked perfect result.
- **Pre-public check:** nothing secret or personal in the git history. No `.env`, `.db`, or photo files were ever committed, and no keys or tokens. The only email is the Terpmail contact address in `privacy.js`, which is meant to be public. Device IDs in tests are fake.

## Eval set grown to 11 plates (2026-11-04)
- **8 new Cal AI plate photos added (n=3 → n=11).** Cropped the Cal AI text overlay off the bottom (bottom 26%), renamed to our convention, and set file dates to the real meal dates. Labels in `labels.csv` were matched to the exact menu dish names by Claude Code and confirmed by me.
- **Menus for Oct 29–Nov 4 scraped for Yahentamitsi only,** so the eval matches the day's menu. All were still on UMD's site, so nothing is marked "menu unavailable".
- **Photo 09 keeps only the 2 dishes we're sure of** (Parmesan Tomatoes and Button Mushrooms, Fresh Grilled Garlic Bread). The menu has no white pizza, meat-sauce penne or chicken parm, so those go in `notes`. Other plates carry a few best-guess matches, flagged `uncertain` in notes, so the numbers are slightly noisy.
- **Oct 31 "lunch" is Brunch in the DB** (weekend), so photo 11 is labeled Brunch while its filename says lunch.
- **Photo 12 (Oct 29, fries and ketchup) dropped.** No crinkle fries on any Oct 29 meal, so the date is probably wrong.
- **Result, n=11, best wording (`a photo of {name}, a dining hall dish`): top-1 54.5%, top-3 72.7%, recall@5 38.5%.** The other two wordings got top-1 45.5%, top-3 63.6%, recall@5 ~31%. Earlier n=3 run: 66.7 / 66.7 / 32.8, so the old numbers were optimistic. The default wording is still the best.

## Phase B: quick ML wins (2026-11-10)
- **Baseline (n=11, unchanged from 2026-11-04): top-1 54.5% / top-3 72.7% / recall@5 38.5%** with `a photo of {name}, a dining hall dish`. Rule: keep a change only if it raises top-3 or recall@5 without lowering the other. Each change was tried alone, with a throwaway script outside the repo that reuses `ml/evaluate.py`'s scoring, so the numbers are comparable.
- **1. Ingredients from the UMD label in the prompt: rejected.** `"…, made with {first 3 ingredients}"` raised recall@5 (38.5→40.8%) but cut top-1 to 27.3% and top-3 to 54.5%. Fewer ingredients (2) or a different joiner ("with") kept top-3 but gave no recall gain (top-1 36.4%/27.3%). 5 ingredients overflowed CLIP's 77-token limit and, once cut, was worse (top-3 54.5%). Why it likely fails: label ingredient lists are long, generic ("Water, Salt, Oil…") and dilute the dish name, which is the strongest signal.
- **2. Averaging probabilities over several prompt wordings: rejected.** All 3 wordings: top-3 63.6%, recall@5 34.7%. Best two wordings: top-3 up to 81.8% but recall@5 down to 33.6%. Weighting the best wording double: 81.8% / 35.5%. Every ensemble traded recall@5 for top-3, so none passed the rule. (Best wording + ingredients averaged: 63.6% / 40.8%, also a trade.)
- **3. Only use dishes from the photo's meal: already in place, nothing to change.** `/recognize` and the eval already filter by meal when one is given (e.g. Breakfast 35 candidates vs 155 for the whole day on Nov 3). Dropping the filter gives identical numbers on these 11 plates (the top 5 never changed), so there's no measured gain either way, but it's free and shrinks the list, so it stays. The app's "Any" meal still uses the whole day.
- **Result: no code change; the baseline stays.** With n=11, one photo is 9 points of top-1, so differences under ~10 points are noise anyway. Next levers are more labeled photos or fine-tuning, not prompt tweaks.

## Segmentation spike (2026-11-10)
- **Question: does splitting the plate into food regions and running CLIP on each crop raise recall@5?** Throwaway script outside the repo (not committed), nothing added to the app. Success rule: recall@5 +15 points, top-3 not down more than 10, under 10 s per photo.
- **Picked OWLv2 base (`google/owlv2-base-patch16-ensemble`, ~600 MB, text-prompted detector) over MobileSAM.** It returns "food" boxes directly, so there is no plate/table filtering, and it loads through the `transformers` we already have. MobileSAM (~40 MB) would give many fragments to filter. No new packages: `scipy` and `torchvision` were missing, so I wrote the 960px pad/resize/normalize and NMS by hand instead of installing them.
- **Setup:** 6 text queries ("a photo of food", "meat", "vegetables", "rice or pasta", "bread", …), score > 0.1, NMS at IoU 0.3, drop boxes over 85% of the image, keep up to 6 crops. CLIP scores each crop against the same candidate list as `ml/evaluate.py`, and crops are merged into one top 5.
- **Results (n=11, same wording; baseline reproduced exactly):**

| Variant | top-1 | top-3 | recall@5 | Passes? |
|---|---|---|---|---|
| Baseline (whole plate) | 54.5% | 72.7% | 38.5% | - |
| Crops only, max prob per dish | 72.7% | 72.7% | 41.2% | no (+2.7) |
| Crops + whole plate, max | 72.7% | 81.8% | 41.2% | no (+2.7) |
| Crops + whole plate, summed | 72.7% | 72.7% | 43.5% | no (+5.0) |

- **Time: 3.9 s per photo on average (max 6.2 s, first photo includes warm-up), ~5.6 crops per plate.** Speed passes; recall@5 does not.
- **Verdict: don't add it to the app.** Best recall@5 gain is +5 points against a 15-point target. Top-1 rose 54.5→72.7 (2 photos), but that is within noise at n=11 and top-1 wasn't the target.
- **Why it didn't help (from the saved region images):** OWLv2 boxes overlap heavily and mostly cover big chunks of the plate (a box for most of the plate, a box for "the pasta and the chicken"), rather than one box per dish. Sides like mushrooms, potatoes and fries often got no box of their own. A box that mixes two dishes is no easier for CLIP than the whole photo. The real limit is CLIP telling apart near-identical menu names (several chicken, pizza and bread dishes), not region size.
- **Not tried:** MobileSAM (better at tight, separate regions but needs an install and fragment merging), more or different text queries, or fine-tuning CLIP on our own labeled photos, which is the better next lever per the Phase B notes.

## Photos from a past day (2026-11-10)
- **The photo screen has a "Day" picker (default today, no future days); the `date` is optional on both `POST /recognize` and `POST /meals`.** Changing the day re-analyzes the photo against that day's menu, like changing the meal does. The browser leaves `date` out when it's today, so the server's own Eastern "today" still rules and old behavior is unchanged. "Today" in the browser is computed in Eastern time (`dates.js`), not the phone's timezone. A cleared field goes back to today.
- **`/recognize` scrapes that hall's menu if none is stored (`ensure_menu_stored`, reusing `scrape_hall`),** so a student can log a day the daily scrape never ran. It runs after the photo is validated (junk uploads can't make us hit UMD) and only for one hall. A failed scrape isn't an error: 200 with `guesses: []`, same as a day UMD has no menu for, and nothing is saved so the next photo retries. Not chosen: a separate "fetch menu" button (one more step for the student) or a background job (the guesses need the menu now). Cost: a first photo for a new day waits for the scrape (~2s per request, so longer when dishes are new). The downloader is a dependency (`get_fetcher`); `conftest.py` swaps in one that always fails, so no test reaches UMD's site.
- **A future date is a 400, not an empty menu.** UMD posts menus ahead, but "which dishes were on my plate" can't be about a day that hasn't happened.
- **The photo is saved under the plate's day (`photos.date`), and the meal log under the same day,** since that's the menu the label was matched against and the day the food was eaten. The photo-search and the toast use the same day; the toast says "on Nov 3" because a past log won't show in today's dashboard.
- **The daily photo cap now counts the *upload* day (`photos.uploaded_on`, a new column through `ADDED_COLUMNS`), not the plate's day.** With the old rule, photos filed under old dates would never count toward today's 20, and a script could dodge the cap. Old rows with no `uploaded_on` fall back to their menu day (`COALESCE`).
- **Known limit: no cap on how many different past dates trigger a scrape.** Each missing day costs UMD one menu request plus labels for dishes we haven't seen, but only for a valid photo, and the 20-photos-a-day cap applies. Revisit if it's used by many students.
- **Tests: 310 (209 pytest + 101 Vitest), up from 288.** New ones cover the date picking the menu, the auto-scrape (and not scraping when the menu is stored, the photo is bad, or the date is in the future), a failed scrape, the cap, and the picker/logging in the UI.


## Export and eval read docker-data/ by default
- **`ml.export_training_data` and `ml.evaluate` use `TOOLS_DB_PATH` / `TOOLS_PHOTO_DIR` (config.py): env var first, else `docker-data/` if it exists, else `data/` and `ml/training_photos/`.** Real plates are saved by the Dockerized app, so the local `data/macros.db` had 0 photos and the export came out empty.
- **Only these offline tools got the new default, not `DB_PATH`.** The app and scraper keep their old paths so a leftover `docker-data/` folder can never silently redirect them. Tests: 212 pytest (+3 for the path choice).

## Experiment C: stronger models, history prior, TTA (2026-12-29)
- **Decision: keep CLIP ViT-B/32; no app change.** Rule set beforehand: top-3 +10 points or more, recall@5 not lower, at most 5 s/photo on CPU. Full table and method: `ml/results/experiment_c.md`; code: `ml/experiment_c.py`.

| Variant (n=11) | top-1 | top-3 | recall@5 | s/photo |
|---|---|---|---|---|
| Baseline CLIP ViT-B/32 | 54.5% | 72.7% | 38.5% | 0.31 |
| CLIP ViT-L/14 | 72.7% | 72.7% | 47.6% | 0.73 |
| CLIP ViT-L/14 + TTA | 72.7% | 81.8% | 49.8% | 1.27 |
| SigLIP base | 45.5% | 63.6% | 43.0% | 1.57 |
| SigLIP so400m | 63.6% | 81.8% | 56.7% | 7.44 |
| SigLIP so400m + TTA | 72.7% | 90.9% | 56.7% | 10.31 |
| Baseline + history prior | 54.5% | 81.8% | 37.3% | 0.31 |
| Baseline + TTA | 45.5% | 54.5% | 50.2% | 0.39 |

- **Closest miss: SigLIP so400m + TTA passes on accuracy but takes 10.3 s.** Most of that is encoding the menu's dish names, which could be cached per menu. I didn't loosen the time rule after seeing the result; caching needs its own test.
- **History prior ("you eat fries a lot, so guess fries") rejected.** Its one-plate top-3 gain disappears when it may only use earlier plates, as in the real app, and recall@5 drops to 33.2%.
- **TTA (averaging the photo, its mirror image and two center crops) isn't a free win:** it hurt top-3 on the small CLIP and helped on the two large models.
- **n=11 is still the limit.** One plate is 9 points, so "+10" really means two plates.
- **No `sentencepiece` install:** SigLIP's tokenizer is loaded from the `tokenizer.json` in its Hugging Face repo instead.

## Log several dishes from one photo (2026-12-29)
- **Step 1: `POST /meals/batch` saves a whole plate in one database transaction, all or nothing.** Not chosen: the browser calling `POST /meals` once per dish, which needs no server change but can fail halfway and leave a plate half-logged. `date` and `photo_id` are sent once, since the whole plate shares them.
- **`_insert_meal_log` inserts without committing, and `log_meal` / `log_meals` wrap it in `with conn`.** One insert query for both, and the caller decides what counts as one save. A dish without nutrition raises `UnknownDishError`, which is what makes SQLite undo the earlier dishes.
- **Step 2: the photo screen has a checkbox per dish and one "Log 3 dishes · 640 cal" button.** Nothing is ticked at first: the top guess is wrong about half the time, and every logged dish becomes a training label, so a pre-ticked mistake would hurt both the macros and the future model. A dish found through search joins the list already ticked, because searching for it is the confirmation.
- **Ticks and portions live in one `plate` list in `PhotoLogView`** ("lifting state up"), because the shared button needs all of them. The rules are pure functions in `plate.js`. `PortionStepper` was split: `PortionControl` draws − / + and gets its amount from its parent, and the menu's `PortionStepper` keeps its own amount and Log button.
- **After a save, dishes are unticked and marked "✓ Logged"; after an error the ticks stay.** A second tap can't log the plate twice, and a failed one is a single tap to retry. Inputs are locked while the request runs. Known limit: if the connection drops after the server saved but before it answered, a retry logs the plate twice (delete the extras on the dashboard).
- **The log button sticks to the bottom of the screen, with errors inside the same bar.** Five guess cards are longer than a phone screen, so a plain button and its error would be out of sight.
- **`logMeal` (menu, one dish) lost its photo, suggestion and date arguments;** photo logs all go through the new `logPlate`. `POST /meals` still accepts them.
- **Step 3: checked at 390px in light and dark mode** in headless Chromium, with the real server and a fake scorer: no overflow, nothing tappable under 44px, and 3 ticked dishes landed on the dashboard. Tests: 332 (225 pytest + 107 Vitest).

## Experiment D: SigLIP with tiles replaces CLIP (2026-12-29)
- **Result on all 11 plates: dishes found in the top 5 went from 13 to 26 of 35** (recall@5 38.5% -> 79.2%, top-3 72.7% -> 90.9%), at ~3 s per photo. 10 plates improved, none got worse. On new photos expect nearer 70%: we compared 768 setups on 11 plates, so some of the gain is luck. Full tables: `ml/results/experiment_d.md`.
- **Tiles: the model looks at the whole photo plus 9 overlapping zoomed-in squares, and each view votes.** One look at a plate of four foods mostly describes the biggest. Not chosen: averaging the views' embeddings (blurs the foods together again) or finding each food first with a detector (a second model, more time).
- **Two models, picked by hardware:** SigLIP so400m on a Mac's GPU, SigLIP base (21 of 35) without one. The big model takes 7.5 s on a CPU, and Docker can't use the Mac's GPU. Not chosen: only the small model (simpler, but finds 5 fewer dishes).
- **Dish-name embeddings are saved in a file next to the database.** Names repeat daily, so each is encoded once. Not a database table: it's a cache that can be deleted at any time.
- **The model loads in the background when the server starts,** not on the first photo. A photo sent in the first seconds after a restart still waits (~7 s). Not chosen: blocking the server until it's ready, which would hold up the menu too.
- **Cereals and garnishes are no longer guessed; lettuce, onion and sliced cheese still are,** because those are on our labeled plates.
- **Kept the old prompt wording.** Tidied dish names found 1 more dish, which is noise.
- **Eval: a skipped plate is now an error, and the answer key no longer depends on the candidate filter.** Before, it silently scored 3 of 11 plates, and a stricter filter would have raised the score by deleting hard dishes.
- **The 5-second rule is unchanged from Experiment C; what's new is the GPU and the saved names.**

## UMD redesign and previous days (2026-12-29)
- **`GET /summary/range` returns a week of totals in one request** (one SQL query with `GROUP BY date`). Not chosen: calling `/summary` seven times, which needs no server change but is seven requests on every tap. Empty days come back as zeros, so the browser never fills gaps. Capped at 31 days.
- **`GET /streak` is counted on the server,** because the browser only has one week loaded and a streak can be longer. Nothing logged yet today doesn't break it, since the day isn't over.
- **The open day lives in `App` as `pastDay`, with `null` meaning today.** Storing today's date would leave the app stuck on yesterday when a phone keeps the tab open overnight. `useToday` checks the date again when the page is reopened.
- **No separate "which week" state: the arrows move the open day by 7,** so the strip can't show a week that doesn't match the day below it.
- **The calendar is the phone's own `<input type="date">`, invisible on top of the week's name.** Not chosen: a calendar package.
- **Three screens (diary, menu, photo) stay mounted and are hidden with the `hidden` attribute.** Switching tabs keeps a photo in progress. Not chosen: a router, which is only worth it once screens need their own URLs.
- **Dark is the default, with a switch saved in localStorage.** This replaces "follow the phone's setting". A small script in `index.html` sets the theme before the page is drawn, so light mode doesn't flash dark.
- **Red, gold, black and white are the only colors.** Protein, carbs and fat are red, gold and black (white in dark mode), each with its own name and icon, so color is never the only clue. This replaces the blue, teal and purple rings.
- **The celebration is for protein, not calories.** Confetti for eating 2,000 calories sends the wrong message. It shows once a day, only when a new log passes the goal, and extra protein shows "✓" instead of a warning. Confetti is CSS only, and it's off for people who reduce motion.
- **Photos open on the day shown in the diary; the menu still logs to today.** The + sheet says which day each one uses.
- **Favicon: a turtle whose shell is a plate with a fork,** drawn by us. Not UMD's Testudo logo, which is a trademark.
- **Checked in Chromium** at 390px (dark and light), 320px and 1280px with made-up macros and a fake photo scorer: no overflow, nothing tappable under 44px tall.
- **Second pass: calmer.** The first version (striped red calorie card, red and gold glow, gold + button) was too flashy. Now every card is a neutral surface, red marks only the open day, progress and main actions, gold is kept for the open day's ring, carbs, the streak and confetti, and the menu's Log buttons are a soft tint so a long list isn't a column of solid red.
- **The calorie ring holds a fork and knife, not a lightning bolt,** so the ring reads as a plate. Not a flame: that already means the streak in the header.

## Hosting for $0: everything on Vercel (2026-12-30)
- **Vercel for the whole app, not Fly.io (~$14/month).** Sid's rule is to spend nothing. The price of free: 2 GB of memory, 4 hours of computing a month, and no files kept between visits, so the database, photos and photo model each need a change (steps 1 to 3).
- **Step 1: SQLite on the laptop and in Docker, Postgres (Neon, free) on Vercel.** Setting `DATABASE_URL` picks Postgres; without it nothing changes. This replaces "switch to Postgres at deploy" for everyone: running Postgres locally would be one more thing to install and start, and the evaluation tools read SQLite files.
- **One set of queries for both, through a small layer (`db/connection.py`).** Not chosen: SQLAlchemy (a big library that hides the SQL) or a second copy of every query. The layer changes `?` to `%s` and makes `with conn:` mean "all or nothing" on both. New package: `psycopg`, the standard Postgres driver.
- **Every database test runs twice, once per database** (Postgres needs `TEST_DATABASE_URL`, otherwise that half is skipped). It paid off right away: a dish with no nutrition label came back with no recipe ID on Postgres only, because two columns shared a name.
- **`DOUBLE PRECISION`, not `REAL`.** In Postgres `REAL` keeps about 7 digits, so 109.8 calories would come back slightly off.
- **On Postgres, tables are checked once per server start, not on every request,** because each check is a trip over the network. A lock stops two servers starting together from creating the same table at once.
- **If the database is unreachable the API answers 503 with a plain message,** and the error never includes the address, because the address contains the password.
- **Step 2: hosted photos go to Vercel Blob, in a private store,** so no photo has a public link. The laptop and Docker versions still use a folder. `get_photo_saver` picks one, and the rest of the API doesn't know which. New package: `vercel-blob` (only the storage part of Vercel's Python library).
- **Photos are shrunk in the browser to 1600 pixels on the longer side (`shrink.js`).** Vercel refuses uploads over 4.5 MB, and free storage is 1 GB. The model looks at 224-pixel squares, so it loses almost nothing. This applies on the laptop too, so both versions behave the same.
- **If a photo can't be stored, the student still gets the guesses and can log them.** Free storage allows 2,000 uploads a month and shuts off for 30 days past that; losing a training photo is better than losing the feature.
- **Step 3: on Vercel the photo model is its own program (`ml/photo_service.py`), and the API has no torch.** Menus and meals stay fast, and only photo uploads pay for loading a model. The API sends it a photo and gets back 10 lists of numbers (the plate and its 9 tiles). On a laptop the model still runs inside the API.
- **Dish names go through the model once ever, and the result is stored in the database (`dish_vectors`).** So a photo needs only the half of the model that reads images (1.15 GB of memory in my test, against ~2 GB for both halves; the free limit is 2 GB).
- **The vote averaging moved to `ml/votes.py` in numpy, shared by both versions.** A test runs the same photo through both and checks that they rank dishes the same.
- **20 photos a day for the whole site on Vercel** (first set to 30, lowered after timing the real model: a photo takes 3.7 s plus 3 s if the model must load, and Vercel may be half as fast as the laptop, so 30 a day could use 3.4 of the 4 hours). Raise it if the Usage page shows room. Going over the free 4 hours of computing pauses the whole site, so running out of photo scans for a day is the better failure. The other limits stay (20 per device per day).
- **Vercel runs three parts from one repo (`vercel.json`):** the React pages, the API (`Dockerfile.api`) and the model (`Dockerfile.photo`). The model has no public address. Vercel's "services" and containers are both in beta, which is the main risk of this setup.
- **Step 4: Vercel's scheduler calls `/cron/daily` at 5 AM Eastern** to scrape the menus and prepare new dish names. It needs a password (`CRON_SECRET`), or anyone could make our server scrape UMD's site. Vercel stops a request after 5 minutes, so the job saves every hall's menu, then as many nutrition labels as fit, and the next run gets the rest.
- **`db/move_to_hosted.py` copies meals, menus and nutrition from the laptop.** Diaries belong to a browser at one address, so the new site starts empty without it. It also runs all known dish names through the model on the laptop, which would use up Vercel's free computing time. Photos stay on the laptop as training data.
- **The photo container runs torch on one thread (`OMP_NUM_THREADS=1`).** Torch starts a thread per host core, and 8 threads sharing a 1-CPU limit get in each other's way. In Docker on the laptop (1 CPU, 2 GB) a photo went from 11.7 s to 3.6 s with the same guesses, and the first photo on a brand-new menu from 62 s to 20 s. Peak memory was 1.65 GB, including file cache.
- **The daily job fails loudly.** At first it answered "200 OK" even when no menu could be downloaded, and its report never reached Vercel's logs, because Python hides info messages by default. Now it logs the report, calls a closed hall "no menu posted", and answers 502 if every hall failed.
- **Backup for the daily scrape: the Mac does it (`scripts/hosted.sh`).** The first run on Vercel couldn't connect to UMD's site. The Mac writes straight to the hosted database, using macOS's own scheduler (launchd), so it's free. The database address is saved outside the repo in a file only the Mac's user can read. We won't disguise the scraper to get past a block.
- **Connection errors now say why** (refused, address lookup, certificate), because `requests` calls all of them "connection error".
- **Only `master` is deployed, not pull requests.** Each deploy stores its own copy of the containers, and about five in one evening (our best explanation) filled the free 10 GB. Previews weren't useful anyway, because they have no database. Not chosen (yet): storing the model at half precision, which would save ~0.4 GB per copy but needs the guesses checked again.
- Setup steps are in `DEPLOY.md`.

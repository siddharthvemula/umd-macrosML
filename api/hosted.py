# What Vercel runs for the API. It's the same API as everywhere else (api/main.py), answering
# under /api like on the laptop. It doesn't serve the React pages (Vercel does that itself,
# faster) or load the photo model (that's a separate program, ml/photo_service.py).
#   uvicorn api.hosted:app

import logging

from fastapi import FastAPI

from api.main import app as api_app

# Python hides everything below a warning unless told otherwise, so without this the daily job's
# report ("South Campus: 533 menu entries") never reaches Vercel's logs.
logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)  # else it logs a line for every call to the photo model

app = FastAPI(title="UMD Dining Macro Tracker", docs_url=None, redoc_url=None, openapi_url=None)
# Vercel passes on the full path, e.g. /api/menu. Mounting strips the /api, so api/main.py sees /menu.
app.mount("/api", api_app)

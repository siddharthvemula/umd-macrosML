# What Vercel runs for the API. It's the same API as everywhere else (api/main.py), answering
# under /api like on the laptop. It doesn't serve the React pages (Vercel does that itself,
# faster) or load the photo model (that's a separate program, ml/photo_service.py).
#   uvicorn api.hosted:app

from fastapi import FastAPI

from api.main import app as api_app

app = FastAPI(title="UMD Dining Macro Tracker", docs_url=None, redoc_url=None, openapi_url=None)
# Vercel passes on the full path, e.g. /api/menu. Mounting strips the /api, so api/main.py sees /menu.
app.mount("/api", api_app)

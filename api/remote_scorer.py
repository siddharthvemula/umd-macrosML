# The photo scorer the API uses on Vercel, where the model runs in a separate program
# (ml/photo_service.py). It sends the photo there, gets vectors back, and compares them with the
# dish vectors stored in our database. ml/recognizer.py uses it exactly like the laptop's
# PlateScorer: both have a `score` method that takes a photo and texts.

import io

import httpx
import numpy as np
from PIL import Image

from db.connection import Connection
from db.database import get_dish_vectors, save_dish_vectors
from ml.votes import average_votes

# The name stored vectors are filed under. Must match ml/plate_scorer.py's CPU_MODEL (tested);
# written out here because importing that file would load torch.
MODEL_NAME = "google/siglip-base-patch16-224"

# Long, because the first photo after a quiet spell waits for the model to load.
TIMEOUT_SECONDS = 100
TEXTS_PER_REQUEST = 256


class PhotoModelError(Exception):
    """Raised when the photo model can't be reached or fails."""


class RemotePlateScorer:
    """Scores texts against a photo using the photo service and the vectors in our database."""

    def __init__(self, service_url: str, conn: Connection, client: httpx.Client | None = None) -> None:
        """Remember where the service is. Nothing is sent until the first photo.

        Args:
            service_url: The photo service's address (Vercel puts it in PHOTO_MODEL_URL).
            conn: Open database connection, where dish vectors are kept.
            client: HTTP client; tests pass one that talks to a fake service.

        Example:
            RemotePlateScorer("https://photo-model.internal", conn)
        """
        self.service_url = service_url.rstrip("/")
        self.conn = conn
        self.client = client or httpx.Client(timeout=TIMEOUT_SECONDS)
        self._last_photo: tuple[Image.Image, np.ndarray, float] | None = None

    def score(self, image: Image.Image, texts: list[str]) -> list[float]:
        """Return how strongly the photo's views vote for each text (see ml.votes.average_votes).

        Raises:
            PhotoModelError: if the photo service can't be reached or fails.

        Example:
            scorer.score(image, ["a photo of Rice", "a photo of Salad"])  # -> [-0.1, -2.4]
        """
        if not texts:
            return []
        views, scale = self._read_photo(image)
        return average_votes(views, self.read_texts(texts), scale).tolist()

    def read_texts(self, texts: list[str]) -> np.ndarray:
        """Return one vector per text, asking the service only for texts we've never stored.

        Example:
            scorer.read_texts(["a photo of Rice"]).shape  # -> (1, 768)
        """
        known = get_dish_vectors(self.conn, MODEL_NAME, texts)
        new = [text for text in dict.fromkeys(texts) if text not in known]
        for start in range(0, len(new), TEXTS_PER_REQUEST):
            batch = new[start:start + TEXTS_PER_REQUEST]
            answer = self._post("/texts", json={"texts": batch})
            vectors = dict(zip(batch, np.array(answer["vectors"], dtype=np.float32)))
            save_dish_vectors(self.conn, MODEL_NAME, vectors)
            known.update(vectors)
        return np.stack([known[text] for text in texts])

    def _read_photo(self, image: Image.Image) -> tuple[np.ndarray, float]:
        """Get the photo's vectors, reusing them if this is the same photo object.

        /recognize scores each photo twice (dishes, then portion sizes); reading it is the slow part.
        """
        if self._last_photo is None or self._last_photo[0] is not image:
            buffer = io.BytesIO()
            image.save(buffer, format="JPEG", quality=95)
            answer = self._post("/views", content=buffer.getvalue(), headers={"Content-Type": "application/octet-stream"})
            self._last_photo = (image, np.array(answer["vectors"], dtype=np.float32), answer["scale"])
        return self._last_photo[1], self._last_photo[2]

    def _post(self, path: str, **request) -> dict:
        """Call the photo service and return its JSON answer."""
        try:
            response = self.client.post(f"{self.service_url}{path}", **request)
            response.raise_for_status()
            return response.json()
        except (httpx.HTTPError, ValueError) as error:
            raise PhotoModelError(f"The photo model failed on {path} ({type(error).__name__}).") from error

# Saves uploaded plate photos (to a folder, or to Vercel's private file storage when hosted
# there, since Vercel keeps no files between visits) so they can become training data later, with
# their hidden metadata (like GPS location) removed first. The API calls one of the
# save functions after the recognizer has checked the photo is a real image, then
# records the file in the database's `photos` table (db.database.save_photo).

import io
import uuid
from pathlib import Path

from PIL import Image, ImageOps

from config import PHOTO_DIR

# ml/training_photos/ locally; MACROS_PHOTO_DIR overrides it on the server (see config.py).
DEFAULT_PHOTO_DIR = PHOTO_DIR

# Formats we save in, and their file extensions. iPhones' JPEGs can show up as "MPO"
# (a JPEG with extra frames), which is saved as a plain JPEG. Anything else becomes PNG.
SAVE_FORMATS = {"JPEG": ("JPEG", "jpg"), "MPO": ("JPEG", "jpg"), "PNG": ("PNG", "png"),
                "WEBP": ("WEBP", "webp")}
# JPEG/WebP re-encoding loses a tiny bit of quality; 95 is visually identical to the
# original, which matters for training data.
LOSSY_QUALITY = 95
# The folder inside Vercel's storage.
BLOB_FOLDER = "plates"


class PhotoSaveError(Exception):
    """Raised when a photo couldn't be stored (disk full, storage down, monthly free limit used up)."""


def clean_photo(data: bytes) -> tuple[bytes, str]:
    """Re-encode a photo without its hidden metadata (GPS location, phone model, time...).

    Phone cameras write EXIF data into photos, often including where the photo was taken.
    We redraw the image from its pixels and write no metadata at all, so none of it is
    stored on our server. The color profile is kept, since it only describes colors.

    Args:
        data: Bytes of an image that load_photo already accepted.

    Returns:
        (cleaned bytes, file extension), e.g. (b"...", "jpg"). The format comes from the
        image's real contents, never the uploaded filename.

    Example:
        clean_photo(phone_jpeg_with_gps)  # -> (jpeg bytes with no EXIF, "jpg")
    """
    image = Image.open(io.BytesIO(data))
    save_format, extension = SAVE_FORMATS.get(image.format, ("PNG", "png"))
    # Phones often store the pixels sideways plus an EXIF "Orientation" tag saying how to
    # turn them. Dropping the tag alone would save the plate on its side, so rotate the
    # pixels for real first.
    upright = ImageOps.exif_transpose(image)
    if save_format == "JPEG" and upright.mode not in ("RGB", "L"):
        upright = upright.convert("RGB")  # JPEG can't store transparency or palettes

    options = {}
    if save_format in ("JPEG", "WEBP"):
        options["quality"] = LOSSY_QUALITY
    if image.info.get("icc_profile"):
        options["icc_profile"] = image.info["icc_profile"]
    # Pillow only writes EXIF/XMP when they're passed to save(), and we never pass them.
    buffer = io.BytesIO()
    upright.save(buffer, format=save_format, **options)
    return buffer.getvalue(), extension


def save_photo_file(photo_dir: Path, data: bytes) -> str:
    """Write the photo, with its metadata removed, into `photo_dir` under a new random name.

    Args:
        photo_dir: Folder for training photos (created if missing).
        data: The uploaded bytes (cleaned by clean_photo before saving).

    Returns:
        The new file's name (not the full path), e.g. "3f2a9c...e1.jpg".

    Raises:
        PhotoSaveError: if the file can't be written.

    Example:
        save_photo_file(Path("ml/training_photos"), jpeg_bytes)  # -> "3f2a9c...e1.jpg"
    """
    cleaned, extension = clean_photo(data)
    filename = new_filename(extension)
    try:
        photo_dir.mkdir(parents=True, exist_ok=True)
        (photo_dir / filename).write_bytes(cleaned)
    except OSError as error:
        raise PhotoSaveError(f"Couldn't write the photo to {photo_dir}: {error}") from error
    return filename


def save_photo_to_blob(data: bytes) -> str:
    """Upload the photo, with its metadata removed, to Vercel's private file storage.

    "Private" means the file has no public link: only this app's server can read it.

    Args:
        data: The uploaded bytes (cleaned by clean_photo before saving).

    Returns:
        The new file's name, e.g. "3f2a9c...e1.jpg" (stored as "plates/3f2a9c...e1.jpg").

    Raises:
        PhotoSaveError: if the upload fails for any reason.

    Example:
        save_photo_to_blob(jpeg_bytes)  # -> "3f2a9c...e1.jpg"
    """
    # Imported here so the laptop version never loads it.
    from vercel.blob.sync import put_blob

    cleaned, extension = clean_photo(data)
    filename = new_filename(extension)
    content_type = "image/jpeg" if extension == "jpg" else f"image/{extension}"
    try:
        put_blob(f"{BLOB_FOLDER}/{filename}", cleaned, access="private", content_type=content_type)
    except Exception as error:  # network, sign-in and storage errors share no common type
        raise PhotoSaveError(f"Couldn't upload the photo ({type(error).__name__}).") from error
    return filename


def new_filename(extension: str) -> str:
    """Make a random file name, which never clashes and doesn't leak the dish or the student.

    Example:
        new_filename("jpg")  # -> "3f2a9c...e1.jpg"
    """
    return f"{uuid.uuid4().hex}.{extension}"

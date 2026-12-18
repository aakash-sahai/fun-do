"""Bounded, normalized local raster uploads; content-addressed immutable SQLite assets."""
import base64
import hashlib
from io import BytesIO
import warnings

from PIL import Image, UnidentifiedImageError
from fundo.core.contracts import ContractError
from fundo.database.models import ContentAsset

MAX_IMAGE_BYTES = 8 * 1024 * 1024
MAX_PIXELS = 12_000_000


def normalize_image(raw):
    if not isinstance(raw, bytes) or not raw or len(raw) > MAX_IMAGE_BYTES:
        raise ContractError("Image must be a PNG/JPEG of at most 8 MiB.")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(BytesIO(raw)) as img:
                if img.format not in {"PNG", "JPEG"} or getattr(img, "n_frames", 1) != 1:
                    raise ContractError("Use a single-frame PNG or JPEG.")
                if img.width * img.height > MAX_PIXELS or max(img.size) > 4096:
                    raise ContractError("Image exceeds 4096 pixels per side or 12 megapixels.")
                img.load()
                target = img.convert("RGBA" if "A" in img.getbands() or "transparency" in img.info else "RGB")
                target.info.clear()
                out = BytesIO()
                target.save(out, format="PNG")
        data = out.getvalue()
        if len(data) > MAX_IMAGE_BYTES:
            raise ContractError("Normalized image exceeds 8 MiB.")
        return hashlib.sha256(data).hexdigest(), data
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError, Image.DecompressionBombWarning) as exc:
        raise ContractError("Invalid or unsafe raster image.") from exc


def put_asset(tx, raw):
    digest, data = normalize_image(raw)
    if tx.get(ContentAsset, digest) is None:
        tx.add(ContentAsset(id=digest, data=data, media_type="image/png"))
        tx.flush()
    return digest


def attached_image(tx, digest):
    row = tx.get(ContentAsset, digest)
    if row is None:
        raise ContractError("Referenced image asset is unavailable.")
    return row.data


def hydrate_projection(tx, projection):
    # Resolve only image references that the selected audience was permitted to see.
    output = dict(projection)
    for field in ("question_image", "exemplar_image"):
        if output.get(field):
            output[field + "_data"] = base64.b64encode(attached_image(tx, output[field])).decode("ascii")
    return output

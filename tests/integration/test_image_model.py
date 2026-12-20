"""The real image model and translator (Phase 10, ADR-008) on six fixture photos.

The image model's own steps (resizing to 256 x 256, values to [-1, 1], lowercased text padded to
64 tokens, the pooled output) are only right if a text picks its own photo out of a few very
different ones; quality itself is measured by the evaluation (eval/queries/images-*.jsonl).

Slow (a 0.9 GB model, a 365 MB translator) and skipped unless both are downloaded: the first
indexing of photos or ``deepsearch eval`` on the image questions downloads them. CI doesn't.
"""

from pathlib import Path

import numpy as np
import pytest

from deepsearch.ingest.extract.image import load_image
from deepsearch.ingest.photos import PIXELS
from deepsearch.models import image_model, translator
from deepsearch.models.image_model import OnnxImageEmbedder, get_image_model
from deepsearch.models.translator import OnnxTranslator

SPEC = get_image_model(image_model.DEFAULT_IMAGE_MODEL)
PHOTOS = Path(__file__).parents[1] / "fixtures" / "images" / "photos"

pytestmark = [
    pytest.mark.slow,
    pytest.mark.skipif(
        not (image_model.is_downloaded(SPEC) and translator.is_downloaded()),
        reason="the image model and translator aren't downloaded",
    ),
]

SHOWS = {
    "a birthday cake": "Birthday party/IMG_3901.jpg",
    "a plate of hummus": "Camera Roll/2025/IMG_4102.jpg",
    "a camel in the desert": "Trips/2025-04 Dead Sea/IMG_5104.jpg",
    "an airplane flying in the sky": "Camera Roll/2024/IMG_2611.jpg",
    "a kingfisher bird": "Camera Roll/2023/IMG_1188.webp",  # webp
    "a red toy car": "Camera Roll/2024/IMG_2755.jpg",
}


@pytest.fixture(scope="module")
def model() -> OnnxImageEmbedder:
    return OnnxImageEmbedder(SPEC)


def test_each_text_picks_its_own_photo(model: OnnxImageEmbedder) -> None:
    pixels = [
        load_image(PHOTOS / path, max_side=PIXELS, budget_bytes=400 * 2**20).pixels
        for path in SHOWS.values()
    ]
    photos = np.vstack([model.embed_images([image]) for image in pixels])
    texts = model.embed_texts(list(SHOWS))

    similarity = texts @ photos.T

    assert photos.shape == (6, SPEC.dims)
    assert np.allclose(np.linalg.norm(photos, axis=1), 1, atol=1e-3)
    assert list(similarity.argmax(axis=1)) == list(range(6))
    assert (similarity.max(axis=1) > 0.08).all()  # over images.min_similarity's default


def test_a_hebrew_query_is_translated_to_english() -> None:
    hebrew = OnnxTranslator.load()

    english = hebrew.translate("גמל במדבר").casefold()

    assert "camel" in english
    assert "desert" in english

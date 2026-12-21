"""The Crossmodal-3600 photo benchmark (Phase 10, ADR-008): can a caption find its own photo?

Crossmodal-3600 (Google, CC BY 4.0) is 3,600 photos from 36 countries, each with human captions in
36 languages, Hebrew among them. Each photo's first English caption, and its first Hebrew caption,
is a question; all 3,600 photos are the candidates, so one right answer among 3,600. Recall@k: the
right photo is in the top k.

The steps are the product's: a photo is decoded as indexing decodes it (``load_image`` at
:data:`~deepsearch.ingest.photos.PIXELS`), embedded by the image model and kept as int8 like the
photo index; a Hebrew caption goes through the product's translator (cut to 16 words, as a search
is) before the image model reads it. So the score moves when any of those steps changes.

Everything slow is saved as it is made (photo vectors in blocks, translations line by line), so a
run that is stopped goes on from where it was. The photos and captions are downloaded at run time
and never committed; reports hold only scores.
"""

import json
import logging
import re
import tarfile
import time
import urllib.request
import zipfile
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import numpy.typing as npt

from deepsearch.ingest.extract.image import load_image
from deepsearch.ingest.photos import PIXELS
from deepsearch.models.image_model import ImageEmbedder
from deepsearch.store.exact import from_int8, to_int8

log = logging.getLogger(__name__)

CAPTIONS_URL = "https://google.github.io/crossmodal-3600/web-data/captions.zip"
IMAGES_URL = "https://open-images-dataset.s3.amazonaws.com/crossmodal-3600/images.tgz"
KS = (1, 5, 10)
BLOCK = 200
"""Photos embedded between two saves."""
TEXT_BATCH = 64
"""Captions given to the image model at once: all 3,600 at once needed more memory than a GitHub
runner has (the run was killed)."""

Vectors = npt.NDArray[np.float32]


@dataclass(frozen=True, slots=True)
class Photo:
    key: str
    english: str
    hebrew: str

    @property
    def file(self) -> str:
        return f"{self.key}.jpg"


def download(folder: Path) -> None:
    """The captions (``captions.jsonl``) and the photos (``images/``), unless already there."""
    folder.mkdir(parents=True, exist_ok=True)
    if not (folder / "captions.jsonl").exists():
        archive = _fetch(CAPTIONS_URL, folder / "captions.zip")
        with zipfile.ZipFile(archive) as z:
            name = next(n for n in z.namelist() if n.endswith("captions.jsonl"))
            (folder / "captions.jsonl").write_bytes(z.read(name))
        archive.unlink()
    images = folder / "images"
    if not images.is_dir() or not any(images.iterdir()):
        archive = _fetch(IMAGES_URL, folder / "images.tgz")
        images.mkdir(exist_ok=True)
        with tarfile.open(archive) as tar:
            for member in tar.getmembers():
                if member.isfile() and member.name.endswith(".jpg"):
                    member.name = Path(member.name).name  # flat, whatever the archive's folders
                    tar.extract(member, images, filter="data")
        archive.unlink()  # 316 MB, no longer needed


def load_photos(path: Path, limit: int | None = None) -> list[Photo]:
    """Each photo with its first English and first Hebrew caption, in the file's order; only the
    first ``limit`` photos if given (a quick check of the whole path)."""
    photos: list[Photo] = []
    with path.open(encoding="utf-8") as f:
        for line in f:
            if not line.strip():
                continue
            row = json.loads(line)
            photos.append(
                Photo(
                    key=row["image/key"],
                    english=row["en"]["caption"][0],
                    hebrew=row["he"]["caption"][0],
                )
            )
            if limit is not None and len(photos) == limit:
                break
    return photos


def recall(questions: Vectors, photos: Vectors, ks: Sequence[int] = KS) -> dict[str, float]:
    """Question i's right answer is photo i. A tie counts against it: the right photo is placed
    after every other photo with the same score (with a real model ties don't happen; a question
    that matches nothing must not score as found)."""
    sims = questions @ photos.T
    right = sims[np.arange(len(sims)), np.arange(len(sims))]
    rank = (sims >= right[:, None]).sum(axis=1) - 1
    return {f"R@{k}": round(float((rank < k).mean()), 3) for k in ks}


def photo_vectors(
    photos: Sequence[Photo], images: Path, model: ImageEmbedder, cache: Path, *, budget_mb: float
) -> Vectors:
    """The photos' vectors as the photo index keeps them (int8), saved in blocks of
    :data:`BLOCK` under ``cache`` so a stopped run goes on."""
    cache.mkdir(parents=True, exist_ok=True)
    budget = int(budget_mb * 1024 * 1024)
    blocks: list[Vectors] = []
    started, made = time.perf_counter(), 0
    for start in range(0, len(photos), BLOCK):
        block = photos[start : start + BLOCK]
        path = cache / f"{_safe(model.key)}-{start:05d}-{len(block)}.npy"
        if path.exists():
            blocks.append(np.load(path))
            continue
        pixels = [
            load_image(images / p.file, max_side=PIXELS, budget_bytes=budget).pixels for p in block
        ]
        vectors = model.embed_images(pixels)
        np.save(path, vectors)
        blocks.append(vectors)
        made += len(block)
        log.info(
            "photos: %d of %d (%.2f s each)",
            start + len(block),
            len(photos),
            (time.perf_counter() - started) / made,
        )
    return from_int8(*to_int8(np.concatenate(blocks)))


def translations(
    texts: Sequence[str], translate: Callable[[str], str], cache: Path
) -> tuple[list[str], list[float]]:
    """Each text translated, saved line by line in ``cache`` so a stopped run goes on; also the
    seconds each new translation took."""
    done: dict[int, str] = {}
    if cache.exists():
        for line in cache.read_text(encoding="utf-8").splitlines():
            if line.strip():
                row = json.loads(line)
                done[row["i"]] = row["en"]
    seconds: list[float] = []
    cache.parent.mkdir(parents=True, exist_ok=True)
    with cache.open("a", encoding="utf-8") as f:
        for i, text in enumerate(texts):
            if i in done:
                continue
            t = time.perf_counter()
            done[i] = translate(text)
            seconds.append(time.perf_counter() - t)
            f.write(json.dumps({"i": i, "en": done[i]}, ensure_ascii=False) + "\n")
            f.flush()
            if len(seconds) % 200 == 0:
                log.info("translations: %d of %d", len(done), len(texts))
    return [done[i] for i in range(len(texts))], seconds


def prepare(
    photos: Sequence[Photo],
    images: Path,
    model: ImageEmbedder,
    translate: Callable[[str], str],
    cache: Path,
    *,
    budget_mb: float,
) -> tuple[Vectors, list[str], list[float]]:
    """The slow part, all saved under ``cache``: the photo vectors, the Hebrew captions in English,
    and the seconds each new translation took."""
    found = photo_vectors(photos, images, model, cache / "photos", budget_mb=budget_mb)
    english, seconds = translations([p.hebrew for p in photos], translate, cache / "he-en.jsonl")
    return found, english, seconds


def score(
    photos: Sequence[Photo],
    images: Path,
    model: ImageEmbedder,
    translate: Callable[[str], str],
    cache: Path,
    *,
    budget_mb: float,
) -> dict[str, object]:
    """Recall@k for the English captions, the Hebrew ones translated (as shipped), and the Hebrew
    ones as typed (what a search without the translator would get)."""
    found, english, seconds = prepare(photos, images, model, translate, cache, budget_mb=budget_mb)
    result: dict[str, object] = {
        "photos": len(photos),
        "image_model": model.key,
        "english": recall(text_vectors(model, [p.english for p in photos]), found),
        "hebrew_translated": recall(text_vectors(model, english), found),
        "hebrew_as_typed": recall(text_vectors(model, [p.hebrew for p in photos]), found),
    }
    if seconds:
        result["translate_median_s"] = round(float(np.median(seconds)), 3)
    return result


def text_vectors(model: ImageEmbedder, texts: Sequence[str]) -> Vectors:
    """``texts`` through the image model's text half, :data:`TEXT_BATCH` at a time."""
    if not texts:
        return np.zeros((0, model.dims), dtype=np.float32)
    batches = [
        model.embed_texts(texts[i : i + TEXT_BATCH]) for i in range(0, len(texts), TEXT_BATCH)
    ]
    return np.concatenate(batches)


ROWS = (
    ("English captions", "english"),
    ("Hebrew captions, translated (as shipped)", "hebrew_translated"),
    ("Hebrew captions as typed (no translator)", "hebrew_as_typed"),
)


def markdown(result: dict[str, object]) -> str:
    lines = [
        "# Crossmodal-3600",
        "",
        f"- **Image model:** {result['image_model']}",
        f"- **Photos:** {result['photos']} (each caption's right photo among all of them)",
        "",
        "| Questions | " + " | ".join(f"R@{k}" for k in KS) + " |",
        "|---|" + "---|" * len(KS),
    ]
    for label, key in ROWS:
        scores = result[key]
        assert isinstance(scores, dict)
        lines.append(f"| {label} | " + " | ".join(f"{scores[f'R@{k}']:.3f}" for k in KS) + " |")
    return "\n".join(lines) + "\n"


def _safe(name: str) -> str:
    """``name`` usable as a file name everywhere (a model key holds ``/`` and ``:``; on Windows a
    ``:`` would write a hidden stream, not a file)."""
    return re.sub(r"[^A-Za-z0-9._-]+", "-", name)


def _fetch(url: str, path: Path) -> Path:
    if not path.exists():
        log.info("downloading %s", url)
        partial = path.with_suffix(path.suffix + ".part")
        with urllib.request.urlopen(url, timeout=300) as response, partial.open("wb") as f:
            while chunk := response.read(1 << 20):
                f.write(chunk)
        partial.replace(path)
    return path

"""Create gallery thumbnails for already-exported public photographs."""
from pathlib import Path

from photo_assets import make_thumbnail


ROOT = Path(__file__).resolve().parents[1]
PHOTOS = ROOT / "public/photos"
THUMBNAILS = PHOTOS / "thumbs"


def main():
    sources = sorted(path for path in PHOTOS.glob("*.jpg") if path.is_file())
    for source in sources:
        make_thumbnail(source, THUMBNAILS / source.name)
    print(f"Created {len(sources)} thumbnails in {THUMBNAILS}")


if __name__ == "__main__":
    main()

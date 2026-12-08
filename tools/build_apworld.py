"""Packages apworld/clone_hero into dist/clone_hero.apworld."""

import pathlib
import zipfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
SRC = ROOT / "apworld" / "clone_hero"
OUT = ROOT / "dist" / "clone_hero.apworld"


def main() -> None:
    OUT.parent.mkdir(exist_ok=True)

    with zipfile.ZipFile(OUT, "w", zipfile.ZIP_DEFLATED) as z:
        for path in sorted(SRC.rglob("*")):
            if path.is_file() and "__pycache__" not in path.parts and path.suffix != ".pyc":
                z.write(path, pathlib.Path("clone_hero") / path.relative_to(SRC))

    print(f"Wrote {OUT}")


if __name__ == "__main__":
    main()

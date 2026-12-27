"""Download the embedding model (91 MB). It is too big to keep in the repository.

Uses only the standard library, because the hosting service runs it during the build.
"""

import hashlib
from pathlib import Path
from urllib.request import urlopen

FOLDER = Path(__file__).resolve().parent.parent / "models" / "all-MiniLM-L6-v2"

# Pinned to one version, so the vectors in data/index always match the model.
SOURCE = (
    "https://huggingface.co/Qdrant/all-MiniLM-L6-v2-onnx/resolve/"
    "d13954661f83248295ba75c1ed411eef3b7b936e"
)
SHA256 = {
    "model.onnx": "bbd7b466f6d58e646fdc2bd5fd67b2f5e93c0b687011bd4548c420f7bd46f0c5",
    "tokenizer.json": "851ca67100d372ca3ae031a6abd168f53489eebfd7d89523f35c5c9b4d372c3c",
}


def main() -> None:
    FOLDER.mkdir(parents=True, exist_ok=True)
    for name, expected in SHA256.items():
        path = FOLDER / name
        if path.exists() and _sha256(path.read_bytes()) == expected:
            print(f"{name} is already here")
            continue
        print(f"Downloading {name}")
        with urlopen(f"{SOURCE}/{name}", timeout=120) as response:
            data = response.read()
        if _sha256(data) != expected:
            raise SystemExit(f"{name} is damaged or has changed, not saving it")
        path.write_bytes(data)


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


if __name__ == "__main__":
    main()

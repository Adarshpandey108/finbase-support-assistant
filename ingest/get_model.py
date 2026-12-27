"""Download the embedding model (91 MB). It is too big to keep in the repository."""

import hashlib

import httpx

from app.config import MODEL_FOLDER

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
    MODEL_FOLDER.mkdir(parents=True, exist_ok=True)
    for name, expected in SHA256.items():
        path = MODEL_FOLDER / name
        if path.exists() and _sha256(path.read_bytes()) == expected:
            print(f"{name} is already here")
            continue
        print(f"Downloading {name}")
        response = httpx.get(f"{SOURCE}/{name}", follow_redirects=True, timeout=120)
        response.raise_for_status()
        if _sha256(response.content) != expected:
            raise SystemExit(f"{name} is damaged or has changed, not saving it")
        path.write_bytes(response.content)


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


if __name__ == "__main__":
    main()

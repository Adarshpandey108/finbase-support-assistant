"""Text helpers shared by the search, the answer check and the evaluation."""

import re

WORDS = re.compile(r"[a-z]+(?:-[a-z0-9]+)*|₹?\d+(?:\.\d+)?%?")
LAKH = re.compile(r"(\d+(?:\.\d+)?)\s*(?:lakhs?|lacs?|l)\b")
CRORE = re.compile(r"(\d+(?:\.\d+)?)\s*(?:crores?|cr)\b")


def normalise(text: str) -> str:
    """Make "Rs. 5,000", "₹5000" and "5.00%" / "5%" comparable."""
    text = text.lower().replace("–", "-").replace("—", "-").replace("’", "'")
    text = re.sub(r"\b(?:rs\.?|inr)\s*(?=\d)|₹\s+", "₹", text)
    text = re.sub(r"(?<=\d),(?=\d)", "", text)
    text = LAKH.sub(lambda m: f"{float(m[1]) * 100_000:.0f}", text)
    text = CRORE.sub(lambda m: f"{float(m[1]) * 10_000_000:.0f}", text)
    text = re.sub(r"\s*(?:%|per ?cent\b)", "%", text)
    text = re.sub(r"(\d+)\.(\d*?)0+(?=\D|$)", lambda m: f"{m[1]}.{m[2]}".rstrip("."), text)
    text = re.sub(r"\bt \+ (?=\d)", "t+", text)
    return re.sub(r"\s+", " ", text).strip()


def numbers(text: str) -> set[str]:
    """Every number in a text, without its unit: "₹1.2L + 18% GST" gives {"120000", "18"}."""
    return set(re.findall(r"\d+(?:\.\d+)?", normalise(text)))


def contains(text: str, phrase: str) -> bool:
    """True if the phrase is in the text as a whole. "₹1,000" is not found in "₹1,000,00" or "₹21,000"."""
    phrase = re.escape(normalise(phrase))
    return re.search(rf"(?<![\w.₹]){phrase}(?![\w%]|\.\d)", normalise(text)) is not None


HINDI_LETTERS = re.compile(r"[\u0900-\u097F]")
HINGLISH_WORDS = set(
    "hai hain ho hoga hogi hua gaya gayi kya kab kaise kaun kitna kitni kitne kyu kyun nahi nahin mera meri mere "
    "mujhe aap aapka aapki ka ki ke ko se mein karna karne karo kare karu paisa paise wapas agar aur baad liye "
    "chahiye sakta sakte sakti milega milegi lagega aayega aayenge raha rahi jaldi".split()
)


def hindi_or_hinglish(text: str) -> str:
    """The language to answer in, if the customer does not write in English."""
    if HINDI_LETTERS.search(text):
        return "Hindi"
    # One word can be a coincidence, as in "Hai, what is the fee?" or "50 paise".
    if len(HINGLISH_WORDS & set(re.findall(r"[a-z]+", text.lower()))) >= 2:
        return "Hinglish, which is Hindi in English letters"
    return ""

import pytest

from app.text import contains, hindi_or_hinglish, normalise, numbers


@pytest.mark.parametrize(
    "first, second",
    [
        ("Rs. 5,000", "₹5000"),
        ("₹1.2L", "₹1,20,000"),
        ("10 lakh", "10,00,000"),
        ("7.50 per cent", "7.5%"),
        ("T + 2 days", "t+2 days"),
    ],
)
def test_same_amount_in_two_styles(first, second):
    assert normalise(first) == normalise(second)


def test_numbers():
    assert numbers("₹1,20,000 plus 18% GST after 24 months") == {"120000", "18", "24"}


@pytest.mark.parametrize(
    "text, phrase, expected",
    [
        ("The fee is ₹1,000.", "₹1,000", True),
        ("The fee is ₹21,000.", "₹1,000", False),
        ("The charge is 10%.", "0%", False),
        ("Interest is 3.5%", "3%", False),
    ],
)
def test_contains_only_matches_whole_amounts(text, phrase, expected):
    assert contains(text, phrase) is expected


@pytest.mark.parametrize(
    "question, language",
    [
        ("UPI payment fail ho gaya, paisa kab wapas aayega?", "Hinglish"),
        ("fd todne par kya penalty hai", "Hinglish"),
        ("मेरा पैसा कब वापस आएगा?", "Hindi"),
        ("What is the minimum FD deposit?", ""),
        ("Hai, what is the late fee?", ""),
        ("Is there a charge of 50 paise?", ""),
    ],
)
def test_language_of_the_question(question, language):
    assert hindi_or_hinglish(question).split(",")[0] == language

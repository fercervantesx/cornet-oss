from num2words import num2words as w


def test_numbers_are_read_the_way_a_person_would_say_them():
    assert w(0) == "zero" and w(7) == "seven" and w(21) == "twenty-one" and w(100) == "one hundred" and w(123) == "one hundred twenty-three"
    assert w(1500) == "one thousand five hundred" and w(2_000_001) == "two million one" and w(-4) == "minus four"
    assert w(1, to="ordinal") == "first" and w(2, to="ordinal") == "second" and w(12, to="ordinal") == "twelfth"
    assert w(20, to="ordinal") == "twentieth" and w(21, to="ordinal") == "twenty-first" and w(100, to="ordinal") == "one hundredth"
    assert w(1984, to="year") == "nineteen eighty-four" and w(1905, to="year") == "nineteen oh five" and w(1900, to="year") == "nineteen hundred"
    assert w(2003, to="year") == "two thousand three" and w(2026, to="year") == "twenty twenty-six"
    assert w(2.5) == "two point five" and w(12.05) == "twelve point zero five" and w(3.0) == "three"

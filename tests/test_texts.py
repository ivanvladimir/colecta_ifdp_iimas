import pytest

from colecta.utils.texts import check_lengths, parse_csv, parse_pasted, parse_txt


def test_txt_keys_from_file_name_skip_blank_lines():
    assert parse_txt("Mis frases.txt", "hola\n\n  adiós \n") == [
        ("Mis_frases_0001", "hola"),
        ("Mis_frases_0002", "adiós"),
    ]


def test_pasted_counts_on_from_start():
    assert parse_pasted("a\nb", "20261206", 2) == [
        ("20261206_0003", "a"),
        ("20261206_0004", "b"),
    ]


def test_csv_optional_header_and_quoted_commas():
    raw = 'id,text\nx1,"uno, dos"\nx2,tres\n'
    assert parse_csv(raw) == [("x1", "uno, dos"), ("x2", "tres")]
    assert parse_csv("x1,uno\n") == [("x1", "uno")]


@pytest.mark.parametrize("raw", ["x1\n", "x1,\n", "x1,a\nx1,b\n"])
def test_csv_rejects_bad_rows(raw):
    with pytest.raises(ValueError):
        parse_csv(raw)


def test_check_lengths():
    with pytest.raises(ValueError):
        check_lengths([("k", "a" * 5001)])

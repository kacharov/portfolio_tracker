"""Low-level parsing of the movements CSV: text, column names, numbers, dates."""

import math

import pandas as pd
import pytest

import portfolio_tracker as pt


@pytest.mark.parametrize('data, text', [
    ('date,amount\n'.encode('utf-8'), 'date,amount\n'),
    (b'\xef\xbb\xbfdate', 'date'),                      # UTF-8 with BOM (Excel)
    ('café 5 €'.encode('utf-8'), 'café 5 €'),
    ('café 5 €'.encode('cp1252'), 'café 5 €'),          # Windows-1252 fallback
])
def test_read_text(tmp_path, data, text):
    path = tmp_path / 'file.csv'
    path.write_bytes(data)
    assert pt.read_text(path) == text


@pytest.mark.parametrize('header, name', [
    ('date', 'date'),
    (' Amount EUR', 'amount_eur'),
    ('Realized PnL EUR ', 'realized_pnl_eur'),
    ('price-eur', 'price_eur'),
    ('Unnamed: 11', 'unnamed_11'),
    ('', ''),
])
def test_column_name(header, name):
    assert pt.column_name(header) == name


@pytest.mark.parametrize('name, result', [
    ('amount_eur', ('amount', 'EUR')),
    ('price_gbp', ('price', 'GBP')),
    ('realized_pnl_jpy', ('realized_pnl', 'JPY')),
    ('fee', ('fee', None)),
    ('amount', ('amount', None)),
    ('shares', ('shares', None)),            # not a money column
    ('shares_eur', ('shares_eur', None)),
    ('amount_euro', ('amount_euro', None)),  # not a three-letter code
])
def test_money_column(name, result):
    assert pt.money_column(name) == result


def test_shown_uses_the_currency_setting(monkeypatch):
    assert pt.shown('amount') == 'amount_eur'
    assert pt.shown('shares') == 'shares'
    monkeypatch.setattr(pt, 'CURRENCY', 'GBP')
    assert pt.shown('realized_pnl') == 'realized_pnl_gbp'


@pytest.mark.parametrize('text, clean', [
    ('54.08', '54.08'),
    ('1 234,56 €', '1234,56'),
    ('1 234.5', '1234.5'),      # non-breaking space
    ("1'234.50", '1234.50'),         # Swiss thousands separator
    ('1’234.50', '1234.50'),
    ('$12', '12'),
    ('£12', '12'),
    ('¥1200', '1200'),
    ('−3.5', '-3.5'),                # typographic minus
    ('(12.5)', '-12.5'),             # accounting negative
    ('', ''),
])
def test_clean_number(text, clean):
    assert pt.clean_number(text) == clean


@pytest.mark.parametrize('cells, separator, mark', [
    (['1,5', '2,25', ''], ',', ','),
    (['1.5', '2.25'], ';', '.'),
    (['1.234,56', '7'], ',', ','),          # both marks: the last one is decimal
    (['1,234.56'], ';', '.'),
    (['1,234'], ',', '.'),                  # ambiguous: comma file -> point
    (['1,234'], ';', ','),                  # ambiguous: semicolon file -> comma
    (['1.234', '1,5', '2,5'], ',', ','),    # majority of unambiguous numbers
    ([], ',', '.'),
])
def test_decimal_mark(cells, separator, mark):
    assert pt.decimal_mark(cells, separator) == mark


@pytest.mark.parametrize('text, decimal, number', [
    ('54.08', '.', 54.08),
    ('54,08', ',', 54.08),
    ('54.08', ',', 54.08),           # unambiguous despite the file's decimal comma
    ('1,189.85', '.', 1189.85),
    ('1.189,85', ',', 1189.85),
    ('1,234', '.', 1234.),           # thousands separator
    ('1,234', ',', 1.234),           # decimal comma
    ('1.234', '.', 1.234),
    ('1.234', ',', 1234.),
    ('1.234.567', ',', 1234567.),
    ('1,234,567.5', '.', 1234567.5),
    ('-101', '.', -101.),
    ('-12.5', ',', -12.5),
    ('7', ',', 7.),
])
def test_parse_number(text, decimal, number):
    assert pt.parse_number(text, decimal) == pytest.approx(number)


@pytest.mark.parametrize('text', ['', 'ten', '12abc', '--'])
def test_parse_number_invalid_is_nan(text):
    assert math.isnan(pt.parse_number(text, '.'))


def dates(*cells):
    return list(pt.parse_dates(pd.Series(cells, dtype=str)))


def test_parse_dates_iso_and_day_first():
    assert dates('2024-01-31', '31.01.2024', '05/02/24', '5-2-2024', '2024-01-31 10:15') == [
        pd.Timestamp('2024-01-31'), pd.Timestamp('2024-01-31'), pd.Timestamp('2024-02-05'),
        pd.Timestamp('2024-02-05'), pd.Timestamp('2024-01-31')]


def test_parse_dates_month_first_when_a_day_over_12_shows_it():
    assert dates('12/31/2024', '01/02/2024') == [pd.Timestamp('2024-12-31'),
                                                 pd.Timestamp('2024-01-02')]


def test_parse_dates_ambiguous_defaults_to_day_first():
    assert dates('01/02/2024') == [pd.Timestamp('2024-02-01')]


def test_parse_dates_month_names():
    assert dates('3 Jan 2024', 'March 5, 2024') == [pd.Timestamp('2024-01-03'),
                                                    pd.Timestamp('2024-03-05')]


@pytest.mark.parametrize('text', ['', 'yesterday', '2024-13-45', '32.01.2024'])
def test_parse_dates_invalid_is_nat(text):
    assert pd.isna(dates(text)[0])


@pytest.mark.parametrize('text, key', [
    ('S&P 500', 'sp500'),
    ('NVIDIA Corp.', 'nvidiacorp'),
    ('BBB.DE', 'bbbde'),
    (None, 'none'),
])
def test_normalize(text, key):
    assert pt.normalize(text) == key

"""load_movements: reading the movements CSV in the forms spreadsheet apps save it."""

import math

import pandas as pd
import pytest

import portfolio_tracker as pt
from conftest import DATA, write

COLUMNS = {'date', 'type', 'ticker', 'name', 'symbol', 'shares', 'price', 'fee', 'amount',
           'realized_pnl', 'note'}


def test_basic_csv(basic):
    assert set(basic.columns) == COLUMNS
    assert list(basic.index) == list(range(5))
    assert list(basic.type) == ['buy', 'buy', 'dividend', 'sell', 'fee']
    assert list(basic.ticker) == ['AAA', 'BBB', 'AAA', 'BBB', 'AAA']
    assert basic.date.iloc[0] == pd.Timestamp('2024-01-02')
    buy = basic.iloc[0]
    assert (buy.shares, buy.price, buy.fee, buy.amount) == (10, 10, 1, -101)
    assert buy['name'] == 'Alpha Corp' and buy.symbol == 'AAA'
    assert buy.note == 'quoted in USD'
    # empty fee and realized P/L count as 0, an empty price stays unknown
    assert basic.fee.iloc[2] == 0 and basic.realized_pnl.iloc[0] == 0
    assert math.isnan(basic.price.iloc[3])
    assert basic.realized_pnl.iloc[3] == 20


def test_default_path_is_the_movements_csv_setting(monkeypatch):
    monkeypatch.setattr(pt, 'MOVEMENTS_CSV', DATA / 'delisted.csv')
    assert list(pt.load_movements().ticker) == ['GONE', 'GONE']


def test_numbers_export():
    """Semicolons, CRLF, BOM, DD.MM.YYYY, decimal commas with thousands points and
    euro signs, header in another case and order, a blank row, unsorted rows."""
    m = pt.load_movements(DATA / 'numbers_export.csv')
    assert set(m.columns) == COLUMNS
    assert list(m.date) == [pd.Timestamp('2024-01-02'), pd.Timestamp('2024-01-15'),
                            pd.Timestamp('2024-02-15')]
    assert list(m.type) == ['buy', 'buy', 'sell']
    assert list(m.amount) == [-1101.5, -100., 120.]
    assert m.price.iloc[0] == pytest.approx(110.05)
    assert list(m.realized_pnl) == [0., 0., 20.]
    assert m.note.iloc[0] == 'thousands separator'


def test_tab_separated_with_only_the_required_columns():
    m = pt.load_movements(DATA / 'tabs.csv')
    assert set(m.columns) == COLUMNS
    row = m.iloc[0]
    assert row.amount == -101.5 and row['name'] == '' and row.symbol == ''
    assert math.isnan(row.price) and row.fee == 0 and row.realized_pnl == 0


def test_trailing_empty_column_is_ignored(tmp_path):
    path = write(tmp_path / 'm.csv', 'date,type,ticker,shares,amount_eur,\n'
                                     '2024-01-02,buy,AAA,1,-10,\n')
    m = pt.load_movements(path)
    assert '' not in m.columns and m.amount.iloc[0] == -10


def test_rows_keep_their_order_on_the_same_date(tmp_path):
    path = write(tmp_path / 'm.csv', 'date,type,ticker,shares,amount_eur\n'
                                     '2024-01-03,sell,B,1,10\n'
                                     '2024-01-02,buy,A,1,-10\n'
                                     '2024-01-03,buy,C,1,-10\n')
    assert list(pt.load_movements(path).ticker) == ['A', 'B', 'C']


def test_all_bad_rows_are_listed_with_their_spreadsheet_row():
    with pytest.raises(SystemExit) as error:
        pt.load_movements(DATA / 'bad_rows.csv')
    message = str(error.value)
    assert message.startswith('bad_rows.csv: cannot read')
    for problem in ("row 2: date '2024-13-45' is not a date",
                    "row 3: type 'swap' is not one of buy, sell, dividend, fee, tax",
                    'row 4: ticker is empty',
                    'row 5: shares is empty',
                    "row 6: price_eur 'ten' is not a number",
                    'row 7: amount_eur is empty'):
        assert problem in message


def test_wrong_signs_warn_but_load(capsys):
    m = pt.load_movements(DATA / 'wrong_signs.csv')
    assert len(m) == 3
    err = capsys.readouterr().err
    assert 'row 2: buy AAA has amount_eur +101.00' in err
    assert 'row 3: dividend AAA has amount_eur -5.00' in err
    # a sale can lose money net of costs, so a negative amount is allowed
    assert 'row 4' not in err


def test_missing_required_column():
    with pytest.raises(SystemExit, match=r'missing column\(s\) amount_eur; found date, type, '
                                         r'ticker, shares, price_eur'):
        pt.load_movements(DATA / 'missing_amount.csv')


def test_missing_file_names_the_setting(tmp_path):
    with pytest.raises(SystemExit, match='not found. Set movements_csv in'):
        pt.load_movements(tmp_path / 'nope.csv')


def test_columns_in_another_currency_are_refused():
    with pytest.raises(SystemExit) as error:
        pt.load_movements(DATA / 'gbp.csv')
    message = str(error.value)
    assert 'amount_gbp, fee_gbp, price_gbp, realized_pnl_gbp are not in EUR' in message
    assert 'set currency in portfolio_settings.toml' in message


def test_columns_in_the_currency_setting_are_read(monkeypatch):
    monkeypatch.setattr(pt, 'CURRENCY', 'GBP')
    m = pt.load_movements(DATA / 'gbp.csv')
    assert (m.price.iloc[0], m.fee.iloc[0], m.amount.iloc[0]) == (10, 1, -101)


@pytest.mark.parametrize('currency', ['EUR', 'GBP', 'JPY'])
def test_columns_without_suffix_are_in_any_currency(monkeypatch, currency):
    monkeypatch.setattr(pt, 'CURRENCY', currency)
    assert pt.load_movements(DATA / 'no_suffix.csv').amount.iloc[0] == -101


def test_error_messages_use_the_currency_suffix(monkeypatch, tmp_path):
    monkeypatch.setattr(pt, 'CURRENCY', 'GBP')
    path = write(tmp_path / 'm.csv', 'date,type,ticker,shares,amount\n2024-01-02,buy,A,1,\n')
    with pytest.raises(SystemExit, match='row 2: amount_gbp is empty'):
        pt.load_movements(path)


def test_missing_file_points_to_the_example(tmp_path):
    with pytest.raises(SystemExit, match='movements_csv = "example_movements.csv" shows the '
                                         'example portfolio'):
        pt.load_movements(tmp_path / 'nope.csv')


def test_the_shipped_example_portfolio(capsys):
    m = pt.load_movements(pt.EXAMPLE_CSV)
    assert capsys.readouterr().err == ''          # no wrong-sign warnings
    assert set(m.type) == set(pt.MOVEMENT_TYPES)
    assert (m.symbol == '').any()                  # a delisted position
    assert m.date.is_monotonic_increasing

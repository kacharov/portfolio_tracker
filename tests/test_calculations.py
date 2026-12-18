"""Accounting and statistics: positions, deposits, benchmark, binning, returns,
investment and period selection."""

import numpy as np
import pandas as pd
import pytest

import portfolio_tracker as pt
from conftest import CALENDAR, ohlc, step, write


# --- running_total, position_profit -------------------------------------------------

def test_running_total_is_a_step_function():
    dates = pd.to_datetime(['2024-01-02', '2024-01-02', '2024-01-06', '2024-01-09'])
    values = pd.Series([1., 2., 10., 100.])  # 01-06 is a Saturday
    total = pt.running_total(values, dates, pd.bdate_range('2024-01-01', '2024-01-10'))
    assert list(total) == [0., 3., 3., 3., 3., 13., 113., 113.]


def aaa_prices(spread=0.):
    """AAA in EUR: 10, then 12 from 2024-02-01."""
    return ohlc(step(10., 12., '2024-02-01'), spread=spread)


def test_position_profit_with_dividend_and_fee(basic):
    moves = basic[basic.ticker == 'AAA']
    profit, shares, cost, realized = pt.position_profit(moves, aaa_prices(), CALENDAR)
    close = profit.Close
    assert close['2024-01-01'] == 0 and shares['2024-01-01'] == 0
    assert close['2024-01-02'] == -1.            # bought 10 @ 10 + fee 1
    assert close['2024-02-01'] == 19. + 5.       # price 12, dividend 5
    assert close['2024-03-01'] == 19. + 5. - 2.  # fee row
    assert (shares.iloc[-1], cost.iloc[-1], realized.iloc[-1]) == (10., 101., 3.)


def test_position_profit_after_a_sale(basic):
    moves = basic[basic.ticker == 'BBB']
    prices = ohlc(step(20., 24., '2024-02-01'))
    profit, shares, cost, realized = pt.position_profit(moves, prices, CALENDAR)
    assert profit.Close['2024-02-14'] == 20.   # 5 shares @ 24, cost 100
    # sold for 120 with a realized profit of 20: no shares, no cost left
    assert (shares.iloc[-1], cost.iloc[-1], realized.iloc[-1]) == (0., 0., 20.)
    assert profit.Close.iloc[-1] == 20.


def test_position_profit_ohlc_scales_with_the_shares(basic):
    moves = basic[basic.ticker == 'AAA']
    profit, *_ = pt.position_profit(moves, aaa_prices(spread=1.), CALENDAR)
    assert (profit.High - profit.Close)['2024-01-02'] == 10.  # 10 shares * 1
    assert (profit.Close - profit.Low)['2024-01-02'] == 10.
    assert (profit.High - profit.Low)['2024-01-01'] == 0.     # nothing held yet


def test_benchmark_profit_invests_each_deposit():
    index = pd.bdate_range('2024-01-01', periods=5)
    personal = pd.Series([0., 100., 100., 200., 200.], index=index)
    prices = pd.Series([10., 10., 20., 20., 40.], index=index)
    # shares: 10 on day 2, +5 on day 4
    assert list(pt.benchmark_profit(personal, prices)) == [0., 0., 100., 100., 400.]


def test_benchmark_profit_first_day_deposit():
    index = pd.bdate_range('2024-01-01', periods=2)
    personal = pd.Series([100., 100.], index=index)
    prices = pd.Series([10., 11.], index=index)
    assert list(pt.benchmark_profit(personal, prices)) == pytest.approx([0., 10.])


# --- binning -------------------------------------------------------------------------

DAYS = pd.bdate_range('2024-01-01', '2024-02-09')  # Mon 01-01 to Fri 02-09


def daily_frame():
    close = pd.Series(np.arange(len(DAYS), dtype=float), index=DAYS)
    frame = pd.DataFrame({'Open': close - .5, 'High': close + 1, 'Low': close - 1,
                          'Close': close})
    # Yahoo quirk: a high below the close
    frame.loc['2024-01-03', 'High'] = frame.loc['2024-01-03', 'Close'] - .25
    frame.loc['2024-01-05', 'High'] = 100.
    return frame


def test_bin_start():
    index = pd.DatetimeIndex(['2024-01-03', '2024-01-07', '2024-01-08', '2024-02-29'])
    assert list(pt.bin_start(index, 'W')) == list(pd.to_datetime(
        ['2024-01-01', '2024-01-01', '2024-01-08', '2024-02-26']))
    assert list(pt.bin_start(index, 'M')) == list(pd.to_datetime(
        ['2024-01-01', '2024-01-01', '2024-01-01', '2024-02-01']))


def test_bin_candles_weekly():
    candles = pt.bin_candles(daily_frame(), 'W')
    assert list(candles.columns) == pt.OHLC
    assert len(candles) == 6 and (candles.index.dayofweek == 0).all()
    first = candles.iloc[0]   # 01-01 .. 01-05: closes 0 .. 4
    assert (first.Open, first.High, first.Low, first.Close) == (-.5, 100., -1., 4.)


def test_bin_candles_high_low_cover_all_columns():
    frame = pd.DataFrame({'Open': [5.], 'High': [3.], 'Low': [4.], 'Close': [2.]},
                         index=pd.DatetimeIndex(['2024-01-02']))
    candle = pt.bin_candles(frame, 'W').iloc[0]
    assert (candle.High, candle.Low) == (5., 2.)


def test_bin_candles_monthly():
    candles = pt.bin_candles(daily_frame(), 'M')
    assert list(candles.index) == [pd.Timestamp('2024-01-01'), pd.Timestamp('2024-02-01')]
    assert candles.Close.iloc[0] == 22.  # 23 trading days in January


def test_bin_closes():
    series = pd.Series(np.arange(len(DAYS), dtype=float), index=DAYS)
    weekly = pt.bin_closes(series, 'W')
    assert list(weekly[:2]) == [4., 9.]
    assert weekly.index[1] == pd.Timestamp('2024-01-08')


# --- returns -------------------------------------------------------------------------

def test_annualized_return_single_deposit():
    index = pd.date_range('2020-01-01', '2022-12-31', freq='D')
    years = (index - index[0]).days / 365.25
    value = pd.Series(100 * 1.1 ** years, index=index)
    deposits = pd.Series(100., index=index)
    irr = pt.annualized_return(value, deposits)
    # meaningless during the first year
    assert irr[:'2020-12-31'].isna().all()
    assert irr['2021-01-02':].to_numpy() == pytest.approx(10., abs=1e-6)


def test_annualized_return_two_deposits():
    index = pd.DatetimeIndex(['2020-01-01', '2021-01-01', '2022-01-01'])
    deposits = pd.Series([100., 200., 200.], index=index)
    # 100 for two years and 100 for one year at 10 %: 121 + 110
    years = (index[-1] - index[0]).days / 365.25, (index[-1] - index[1]).days / 365.25
    value = pd.Series([100., 210., 100 * 1.1 ** years[0] + 100 * 1.1 ** years[1]], index=index)
    assert pt.annualized_return(value, deposits).iloc[-1] == pytest.approx(10., abs=1e-6)


def test_annualized_return_loss_and_worthless():
    index = pd.DatetimeIndex(['2020-01-01', '2022-01-01', '2022-01-02'])
    years = (index[1] - index[0]).days / 365.25
    value = pd.Series([100., 100 * 0.9 ** years, 0.], index=index)
    irr = pt.annualized_return(value, pd.Series(100., index=index))
    assert irr.iloc[1] == pytest.approx(-10., abs=1e-6)
    assert np.isnan(irr.iloc[2])   # no return for a worthless portfolio


def returns_example():
    """10 % in Q1, a deposit at the start of Q2, 10 % in Q2."""
    index = pd.to_datetime(['2024-01-01', '2024-01-02', '2024-03-28', '2024-04-01',
                            '2024-06-28'])
    deposits = pd.Series([0., 100., 100., 200., 200.], index=index)
    value = pd.Series([0., 100., 110., 210., 231.], index=index)
    return value, deposits


def test_period_returns_are_time_weighted():
    returns = pt.period_returns(*returns_example(), 'Q')
    assert list(returns.index.astype(str)) == ['2024Q1', '2024Q2']
    assert list(returns['return']) == pytest.approx([10., 10.])
    # each bar runs from the previous close (or the first deposit) to its last close
    assert list(returns['first']) == list(pd.to_datetime(['2024-01-02', '2024-03-28']))
    assert list(returns['last']) == list(pd.to_datetime(['2024-03-28', '2024-06-28']))


def test_period_returns_compound():
    returns = pt.period_returns(*returns_example(), 'Y')
    assert returns['return'].iloc[0] == pytest.approx(21.)


def test_period_returns_after():
    returns = pt.period_returns(*returns_example(), 'Q', after=pd.Timestamp('2024-03-28'))
    assert list(returns.index.astype(str)) == ['2024Q2']
    assert returns['return'].iloc[0] == pytest.approx(10.)


# --- investment and period selection -------------------------------------------------

@pytest.mark.parametrize('query, ticker', [
    ('aaa', 'AAA'),          # ticker
    ('BBB.DE', 'BBB'),       # Yahoo symbol
    ('bbbde', 'BBB'),
    ('beta', 'BBB'),         # part of the name
    ('Alpha Corp', 'AAA'),
    ('alpha-corp', 'AAA'),
])
def test_find_ticker(basic, query, ticker):
    assert pt.find_ticker(basic, query) == ticker


def test_find_ticker_exact_match_wins_over_names(basic):
    moves = basic.copy()
    moves.loc[moves.ticker == 'BBB', 'name'] = 'Not AAA'
    assert pt.find_ticker(moves, 'aaa') == 'AAA'


def test_find_ticker_ambiguous(basic):
    with pytest.raises(SystemExit, match="'a' matches several investments: AAA, BBB"):
        pt.find_ticker(basic, 'a')


def test_find_ticker_suggests_close_names(basic):
    with pytest.raises(SystemExit, match="No investment matches 'alpha corb'. Did you mean: AAA?"):
        pt.find_ticker(basic, 'alpha corb')


def test_find_ticker_without_any_match(basic):
    with pytest.raises(SystemExit, match=r"No investment matches 'zzz'\.$"):
        pt.find_ticker(basic, 'zzz')


def test_find_ticker_empty_query(basic):
    with pytest.raises(SystemExit, match='Invalid investment'):
        pt.find_ticker(basic, '!!')


@pytest.mark.parametrize('period, start', [
    ('5d', '2024-03-24'),
    ('2wk', '2024-03-15'),
    ('1mo', '2024-02-29'),
    ('6mo', '2023-09-29'),
    ('1yr', '2023-03-29'),
    ('1y', '2023-03-29'),
    ('5yr', '2019-03-29'),
    ('ytd', '2023-12-31'),
])
def test_period_start(period, start):
    # today is 2024-03-29 (conftest)
    assert pt.period_start(period) == pd.Timestamp(start)


@pytest.mark.parametrize('text, valid', [
    ('5d', True), ('2wk', True), ('12mo', True), ('1yr', True), ('ytd', True),
    ('1w', False), ('yr', False), ('5days', False), ('nvda', False)])
def test_period_pattern(text, valid):
    assert bool(pt.PERIOD.fullmatch(text)) is valid


# --- dividends_and_fees -------------------------------------------------------------
# basic.csv: buy AAA with transaction fee 1 (01-02), buy BBB without fee, dividend 5
# (02-01), sell BBB without fee, fee row -2 (03-01); today is 2024-03-29

BEFORE = pd.Timestamp('2024-01-01')   # the day before the first movement


def dividends(movements, include, after=BEFORE):
    return pt.dividends_and_fees(movements, after, pt.today(), include)


def test_dividends_and_fees_omit_transaction_fees(basic):
    table = dividends(basic, include=False)
    # zero on the day before, then the days with a dividend or a fee, then today
    assert list(table.index.strftime('%m-%d')) == ['01-01', '01-02', '02-01', '03-01',
                                                   '03-29']
    assert table.to_dict('list') == {'dividends': [0., 0., 5., 5., 5.],
                                     'fees': [0., 0., 0., 2., 2.],
                                     'transaction_fees': [0., 1., 1., 1., 1.],
                                     'net': [0., 0., 5., 3., 3.]}


def test_dividends_and_fees_include_transaction_fees(basic):
    table = dividends(basic, include=True)
    assert list(table.fees) == [0., 1., 1., 3., 3.]
    assert list(table.transaction_fees) == [0., 1., 1., 1., 1.]
    assert list(table.net) == [0., -1., 4., 2., 2.]


def test_dividends_and_fees_after(basic):
    # counted from 2024-02-16 on: only the fee row
    table = dividends(basic, include=True, after=pd.Timestamp('2024-02-15'))
    assert list(table.index.strftime('%m-%d')) == ['02-15', '03-01', '03-29']
    assert list(table.dividends) == [0., 0., 0.]
    assert list(table.fees) == [0., 2., 2.]


def test_dividends_and_fees_count_sell_fees_but_not_taxes(tmp_path):
    path = write(tmp_path / 'm.csv',
                 'date,type,ticker,shares,price_eur,fee_eur,amount_eur,realized_pnl_eur\n'
                 '2024-01-02,buy,AAA,1,10,1.5,-11.5,\n'
                 '2024-01-03,sell,AAA,1,12,2.5,9.5,-2\n'
                 '2024-01-04,tax,AAA,,,7,-7,\n'
                 '2024-01-05,dividend,AAA,,,,0.75,\n')
    movements = pt.load_movements(path)
    assert dividends(movements, include=True).iloc[-1].to_dict() == {
        'dividends': .75, 'fees': 4., 'transaction_fees': 4., 'net': -3.25}
    assert dividends(movements, include=False).iloc[-1].to_dict() == {
        'dividends': .75, 'fees': 0., 'transaction_fees': 4., 'net': .75}


def test_dividends_and_fees_several_on_one_day(tmp_path):
    path = write(tmp_path / 'm.csv', 'date,type,ticker,shares,amount_eur\n'
                                     '2024-02-01,dividend,AAA,,3\n'
                                     '2024-02-01,dividend,BBB,,4\n'
                                     '2024-02-01,fee,AAA,,-1\n')
    table = dividends(pt.load_movements(path), include=False)
    assert table.loc['2024-02-01'].to_dict() == {'dividends': 7., 'fees': 1.,
                                                 'transaction_fees': 0., 'net': 6.}


def test_dividends_and_fees_without_any(tmp_path):
    path = write(tmp_path / 'm.csv', 'date,type,ticker,shares,price_eur,amount_eur\n'
                                     '2024-01-02,buy,AAA,1,10,-10\n')
    table = dividends(pt.load_movements(path), include=True)
    assert list(table.index.strftime('%m-%d')) == ['01-01', '03-29']
    assert not table.to_numpy().any()


@pytest.mark.parametrize('include, note', [
    (False, 'Transaction fees of buys and sells (1.00 EUR) are omitted: '
            'include_transaction_fees = false in portfolio_settings.toml'),
    (True, 'Fees include the transaction fees of buys and sells (1.00 EUR): '
           'include_transaction_fees = true in portfolio_settings.toml'),
])
def test_transaction_fees_note(basic, include, note):
    assert pt.transaction_fees_note(dividends(basic, include), include) == note

"""Prices: Yahoo download, exchange rates, conversion to the portfolio currency and
interpolated prices of positions without market data."""

import pandas as pd
import pytest

import portfolio_tracker as pt
from conftest import CALENDAR, DATA, ohlc, step

START, END = pd.Timestamp('2024-01-01'), pd.Timestamp('2024-03-30')


class FakeTicker:
    """Stands in for yfinance.Ticker."""
    history_frame = pd.DataFrame()
    currency = 'USD'

    def __init__(self, symbol):
        self.symbol = symbol
        self.history_metadata = {'currency': self.currency}

    def history(self, **kwargs):
        FakeTicker.kwargs = kwargs
        return self.history_frame


def test_download_returns_tz_naive_daily_ohlc_and_currency(monkeypatch):
    index = pd.DatetimeIndex(['2024-01-02 09:30', '2024-01-03 09:30', '2024-01-03 16:00'],
                             tz='America/New_York')
    frame = pd.DataFrame({'Open': [1., 2., 3.], 'High': [1., 2., 3.], 'Low': [1., 2., 3.],
                          'Close': [1., 2., 3.], 'Volume': 0, 'Dividends': 0.}, index=index)
    monkeypatch.setattr(FakeTicker, 'history_frame', frame)
    monkeypatch.setattr(pt.yf, 'Ticker', FakeTicker)

    prices, currency = pt.download('AAA', START, END)
    assert currency == 'USD'
    assert list(prices.columns) == pt.OHLC
    assert prices.index.tz is None
    # one row per day, the last quote of a day wins
    assert list(prices.index) == [pd.Timestamp('2024-01-02'), pd.Timestamp('2024-01-03')]
    assert list(prices.Close) == [1., 3.]
    # dividends are booked from the CSV, so prices must not be dividend-adjusted
    assert FakeTicker.kwargs['auto_adjust'] is False


def test_download_without_data(monkeypatch):
    monkeypatch.setattr(pt.yf, 'Ticker', FakeTicker)
    assert pt.download('NOPE', START, END) == (None, None)


def test_exchange_rate_direct_pair_is_cached(market):
    rates = {}
    rate = pt.exchange_rate('USD', START, END, rates)
    assert (rate.Close == 2.).all()
    assert pt.exchange_rate('USD', START, END, rates) is rate
    assert market.calls == ['EURUSD=X']


def test_exchange_rate_inverted_pair(market):
    # only CHF -> EUR is quoted: 1 CHF = 1.25 EUR, so 1 EUR = 0.8 CHF
    market.data['CHFEUR=X'] = (ohlc(1.25), 'EUR')
    rates = {}
    rate = pt.exchange_rate('CHF', START, END, rates)
    assert rate.Close.iloc[0] == pytest.approx(0.8)
    assert market.calls == ['EURCHF=X', 'CHFEUR=X']
    assert rates['EURCHF=X'] is None  # the failed pair is not downloaded again
    pt.exchange_rate('CHF', START, END, rates)
    assert len(market.calls) == 2


def test_exchange_rate_unknown(market):
    assert pt.exchange_rate('XXX', START, END, {}) is None


def test_exchange_rate_follows_the_currency_setting(market, monkeypatch):
    monkeypatch.setattr(pt, 'CURRENCY', 'GBP')
    market.data['GBPUSD=X'] = (ohlc(1.25), 'USD')
    assert pt.exchange_rate('USD', START, END, {}).Close.iloc[0] == 1.25


def test_prices_in_the_portfolio_currency_stay(market):
    prices = pt.market_prices('BBB.DE', START, END, {})
    pd.testing.assert_frame_equal(prices, market.data['BBB.DE'][0])
    assert market.calls == ['BBB.DE']  # no exchange rate needed


def test_prices_are_converted(market):
    prices = pt.market_prices('AAA', START, END, {})
    assert prices.Close['2024-01-02'] == 10.   # 20 USD at 2 USD per EUR
    assert prices.Close['2024-02-01'] == 12.


def test_prices_converted_to_another_portfolio_currency(market, monkeypatch):
    monkeypatch.setattr(pt, 'CURRENCY', 'JPY')
    market.data['JPYUSD=X'] = (ohlc(0.008), 'USD')  # 1 JPY = 0.008 USD
    assert pt.market_prices('AAA', START, END, {}).Close.iloc[0] == pytest.approx(2500.)


def test_minor_currency_pence(market, monkeypatch):
    market.data['VOD.L'] = (ohlc(150.), 'GBp')
    market.data['EURGBP=X'] = (ohlc(0.5), 'GBP')
    assert pt.market_prices('VOD.L', START, END, {}).Close.iloc[0] == pytest.approx(3.)
    monkeypatch.setattr(pt, 'CURRENCY', 'GBP')
    assert pt.market_prices('VOD.L', START, END, {}).Close.iloc[0] == pytest.approx(1.5)


def test_units_per_quote(market):
    # gold per troy ounce -> per gram
    market.data['GC=F'] = (ohlc(2 * 3110.35), 'USD')
    assert pt.market_prices('GC=F', START, END, {}).Close.iloc[0] == pytest.approx(100.)


def test_days_without_exchange_rate_use_the_last_one(market):
    days = pd.DatetimeIndex(['2024-01-01', '2024-01-02', '2024-01-03', '2024-01-04'])
    market.data['XYZ'] = (ohlc(20., index=days), 'USD')
    market.data['EURUSD=X'] = (ohlc(pd.Series([2., 4.], index=days[[1, 3]]),
                                    index=days[[1, 3]]), 'USD')
    prices = pt.market_prices('XYZ', START, END, {})
    # the first day takes the first rate, 2024-01-03 the one of the day before
    assert list(prices.Close) == [10., 10., 10., 5.]


def test_missing_exchange_rate_is_an_error(market):
    market.data['ABC'] = (ohlc(1.), 'XXX')
    with pytest.raises(ValueError, match='ABC: no exchange rate from its currency XXX to EUR'):
        pt.market_prices('ABC', START, END, {})


def test_symbol_without_data(market):
    assert pt.market_prices('NOPE', START, END, {}) is None


def test_simulated_prices_interpolate_between_trades():
    moves = pt.load_movements(DATA / 'delisted.csv')
    calendar = pd.bdate_range('2024-01-01', '2024-01-19')
    prices = pt.simulated_prices(moves, calendar)
    assert list(prices.columns) == pt.OHLC
    close = prices.Close
    # bought at 10 on 01-02; sold at 100 / 5 shares = 20 on 01-12 (no price recorded)
    assert close['2024-01-01'] == 10.          # before the first trade
    assert close['2024-01-02'] == 10.
    assert close['2024-01-08'] == pytest.approx(16.)  # linear in calendar days
    assert close['2024-01-12'] == 20.
    assert close['2024-01-19'] == 20.          # after the last trade
    assert (prices.Open == close).all() and (prices.High == close).all()


def test_simulated_prices_ignore_dividends_and_fees(basic):
    moves = basic[basic.ticker == 'AAA']   # one buy, a dividend and a fee
    assert (pt.simulated_prices(moves, CALENDAR).Close == 10.).all()


def test_step_helper():
    series = step(1., 2., '2024-01-03', index=pd.bdate_range('2024-01-01', '2024-01-04'))
    assert list(series) == [1., 1., 2., 2.]

"""main: every graph end to end on tests/data/basic.csv with the synthetic market.

The portfolio (all amounts in EUR, see conftest for the prices):
    2024-01-02  buy AAA 10 @ 10 + fee 1    -101   AAA quoted in USD: 20 USD = 10 EUR
    2024-01-15  buy BBB 5 @ 20             -100
    2024-02-01  AAA and BBB rise 20 % (AAA 12 EUR, BBB 24), dividend AAA +5
    2024-02-15  sell BBB for 120 (realized +20)
    2024-03-01  fee AAA -2
At the end (2024-03-29): AAA worth 120 for a cost of 101 (unrealized +19), realized
5 - 2 + 20 = 23, profit 42. Deposits 201 (101 + 100; the sale proceeds and the
dividend pay for the fee), cash 123, so the value is 120 + 123 = 243 = 201 + 42.
"""

import pandas as pd
import plotly.graph_objects as go
import pytest

import portfolio_tracker as pt
from conftest import DATA, ohlc, step, write

DAY0 = pd.Timestamp('2024-01-02')   # first day shown: the day of the first movement


def test_profit(market, figures):
    result = pt.main('profit')
    profit = result['profit']
    assert profit.index[0] == DAY0
    assert profit.Close['2024-01-02'] == -1.
    assert profit.Close['2024-02-01'] == 19. + 20. + 5.
    assert profit.Close.iloc[-1] == pytest.approx(42.)
    assert result['realized'].iloc[-1] == pytest.approx(23.)
    assert result['unrealized'].Close.iloc[-1] == pytest.approx(19.)

    [fig] = figures
    assert fig.layout.yaxis.title.text == 'Profit [EUR]'
    assert fig.layout.title.text == 'Portfolio Tracker'
    assert [type(trace) for trace in fig.data] == [go.Candlestick, go.Scatter, go.Scatter]
    assert [trace.name for trace in fig.data] == ['Unrealized', 'Realized', 'Total']


def test_downloads(market):
    pt.main('profit')
    # the forex calendar once, each symbol once, USD -> EUR from the calendar pair
    assert market.calls == ['EURUSD=X', 'AAA', 'BBB.DE']


def test_deposits_ledger_and_cash(market, figures):
    result = pt.main('personal')
    assert list(result['personal'][['2024-01-02', '2024-01-15', '2024-03-29']]) == \
        [101., 201., 201.]
    assert result['ledger'].iloc[-1] == pytest.approx(78.)
    assert result['cash'].iloc[-1] == pytest.approx(123.)
    [fig] = figures
    assert [trace.name for trace in fig.data] == ['Net invested', 'Deposits']
    assert fig.layout.yaxis.title.text == 'Personal money [EUR]'


def test_total_is_the_market_value_of_the_positions(market, figures):
    result = pt.main('total')
    assert result['profit'].Close['2024-02-14'] == pytest.approx(120. + 120.)
    assert result['profit'].Close.iloc[-1] == pytest.approx(120.)
    assert figures[0].layout.yaxis.title.text == 'Portfolio standing [EUR]'


def test_percent_with_benchmark(market, figures):
    result = pt.main('percent')
    assert result['profit'].Close.iloc[-1] == pytest.approx(42. / 201. * 100.)
    # the benchmark bought 1.01 + 1.00 shares at 100, now worth 110 each
    assert result['benchmark'].iloc[-1] == pytest.approx(2.01 * 110. / 201. * 100. - 100.)
    assert result['growth'].iloc[-1] == pytest.approx(10.)
    # less than a year of history: no annualized returns
    assert result['irr'].isna().all() and result['bench_irr'].isna().all()
    [fig] = figures
    assert fig.layout.yaxis.title.text == '%'
    assert [trace.name for trace in fig.data] == [
        'Portfolio', 'VUAA.MI (same deposits)', 'VUAA.MI (from 2024-01-02)']


def test_percent_with_another_benchmark(market, figures):
    market.data['^IDX'] = (ohlc(step(50., 75., '2024-02-01')), 'USD')
    result = pt.main('percent', benchmark_symbol='^IDX')
    assert result['growth'].iloc[-1] == pytest.approx(50.)
    assert figures[0].data[1].name == '^IDX (same deposits)'


def test_unknown_benchmark(market):
    with pytest.raises(SystemExit, match="No Yahoo Finance data for the benchmark 'NOPE'"):
        pt.main('percent', benchmark_symbol='NOPE')


def test_late_benchmark_is_noted(market, capsys):
    late = ohlc(100., index=pd.bdate_range('2024-02-01', '2024-03-29'))
    market.data['LATE'] = (late, 'EUR')
    pt.main('percent', benchmark_symbol='LATE')
    assert 'LATE: prices only from 2024-02-01' in capsys.readouterr().out


def test_performance_quarterly_by_default(market, figures):
    result = pt.main('performance')
    returns = result['returns']
    assert list(returns.index.astype(str)) == ['2024Q1']
    # daily growth without the deposits: 100/101 on the first day (fee), then
    # 200 -> 245 on 02-01 and 245 -> 243 on 03-01
    assert returns['return'].iloc[0] == pytest.approx((100 / 101 * 245 / 200 * 243 / 245 - 1) * 100)
    assert figures[0].layout.title.text == 'Portfolio Tracker, quarterly performance'


def test_performance_monthly(market, figures):
    returns = pt.main('performance', frequency='monthly')['returns']
    assert list(returns.index.astype(str)) == ['2024-01', '2024-02', '2024-03']
    assert list(returns['return']) == pytest.approx(
        [(100 / 101 - 1) * 100, (245 / 200 - 1) * 100, (243 / 245 - 1) * 100])


def test_pie(market, figures):
    result = pt.main('pie')
    assert result['pie'] == {'AAA': pytest.approx(120.)}
    [fig] = figures
    assert list(fig.data[0].labels) == ['AAA']


def test_rose(market, figures):
    result = pt.main('rose', order='growth')
    assert result['cost'] == {'AAA': pytest.approx(101.)}
    assert list(figures[0].data[0].text) == ['AAA']


def test_investment(market, figures):
    result = pt.main('profit', investment='alpha')
    assert result['profit'].Close.iloc[-1] == pytest.approx(19. + 3.)
    # its own deposits: the dividend pays for the fee
    assert result['personal'].iloc[-1] == pytest.approx(101.)
    assert figures[0].layout.title.text == 'Portfolio Tracker: AAA (Alpha Corp)'
    assert 'BBB.DE' not in market.calls


def test_period_keeps_profit_values(market):
    result = pt.main('profit', period='1mo')
    assert result['profit'].index[0] == pd.Timestamp('2024-02-29')
    assert result['profit'].Close.iloc[-1] == pytest.approx(42.)


def test_period_rebases_percent(market, figures):
    result = pt.main('percent', period='1mo')
    # value on 2024-02-29 (245) counts as the initial deposit; profit since: -2
    assert result['profit'].index[0] == pd.Timestamp('2024-02-29')
    assert result['profit'].Close.iloc[-1] == pytest.approx(-2. / 245. * 100.)
    assert result['growth'].iloc[0] == 0.
    assert figures[0].layout.title.text == 'Portfolio Tracker, since 2024-02-29'


def test_period_longer_than_the_history_shows_everything(market):
    assert pt.main('profit', period='5yr')['profit'].index[0] == DAY0


def test_performance_with_period(market):
    returns = pt.main('performance', frequency='monthly', period='1mo')['returns']
    assert list(returns.index.astype(str)) == ['2024-03']
    assert returns['return'].iloc[0] == pytest.approx((243 / 245 - 1) * 100)


@pytest.mark.parametrize('frequency, start', [('weekly', 'W'), ('monthly', 'M')])
def test_binning(market, figures, frequency, start):
    result = pt.main('profit', frequency=frequency)
    profit = result['profit']
    assert (profit.index == profit.index.to_period(start).start_time).all()
    assert profit.Close.iloc[-1] == pytest.approx(42.)
    assert result['realized'].index.equals(profit.index)
    assert figures[0].layout.title.text == f'Portfolio Tracker, {frequency}'


def test_position_without_symbol_is_interpolated(market, monkeypatch):
    monkeypatch.setattr(pt, 'MOVEMENTS_CSV', DATA / 'delisted.csv')
    result = pt.main('profit')
    # bought 10 for 100, sold 5 for 100 (realized 50), 5 left worth 20 each
    assert result['profit'].Close.iloc[-1] == pytest.approx(100.)
    assert market.calls == ['EURUSD=X']


def test_symbol_without_yahoo_data_is_interpolated(market, monkeypatch, tmp_path, capsys):
    path = write(tmp_path / 'm.csv', 'date,type,ticker,symbol,shares,price_eur,amount_eur\n'
                                     '2024-01-02,buy,OLD,OLD.X,1,10,-10\n')
    monkeypatch.setattr(pt, 'MOVEMENTS_CSV', path)
    assert pt.main('profit')['profit'].Close.iloc[-1] == 0.
    assert 'OLD: no Yahoo data for OLD.X, interpolating' in capsys.readouterr().out


def test_nothing_held_for_pie(market, monkeypatch, tmp_path):
    path = write(tmp_path / 'm.csv', 'date,type,ticker,symbol,shares,price_eur,amount_eur,'
                                     'realized_pnl_eur\n'
                                     '2024-01-02,buy,BBB,BBB.DE,1,20,-20,\n'
                                     '2024-02-02,sell,BBB,BBB.DE,1,24,24,4\n')
    monkeypatch.setattr(pt, 'MOVEMENTS_CSV', path)
    with pytest.raises(SystemExit, match='no shares held at the moment'):
        pt.main('pie')


def test_portfolio_in_another_currency(market, monkeypatch, tmp_path, figures):
    """GBP portfolio: AAA (20 USD, then 24) at 4 USD per GBP is worth 5, then 6 GBP."""
    monkeypatch.setattr(pt, 'CURRENCY', 'GBP')
    market.data['GBPUSD=X'] = (ohlc(4.), 'USD')
    path = write(tmp_path / 'm.csv', 'date,type,ticker,symbol,shares,price_gbp,amount_gbp\n'
                                     '2024-01-02,buy,AAA,AAA,10,5,-50\n')
    monkeypatch.setattr(pt, 'MOVEMENTS_CSV', path)
    result = pt.main('profit')
    assert result['profit'].Close.iloc[-1] == pytest.approx(10.)
    assert 'GBPUSD=X' in market.calls
    assert figures[0].layout.yaxis.title.text == 'Profit [GBP]'


def test_percent_shows_annualized_returns_after_a_year(market, monkeypatch, tmp_path, figures):
    """Two years of history: BBB doubles in price, the benchmark stays flat."""
    days = pd.bdate_range('2022-01-03', '2024-03-29')
    market.data['EURUSD=X'] = (ohlc(2., index=days), 'USD')
    years = (days - days[0]).days / 365.25
    market.data['BBB.DE'] = (ohlc(pd.Series(20. * 2 ** (years / 2), index=days), index=days),
                             'EUR')
    market.data['VUAA.MI'] = (ohlc(100., index=days), 'EUR')
    path = write(tmp_path / 'm.csv', 'date,type,ticker,symbol,shares,price_eur,amount_eur\n'
                                     '2022-01-03,buy,BBB,BBB.DE,5,20,-100\n')
    monkeypatch.setattr(pt, 'MOVEMENTS_CSV', path)
    result = pt.main('percent')
    irr = result['irr']
    assert irr[:'2022-12-31'].isna().all()
    # doubling in two years: 2 ** 0.5 - 1 = 41.4 % a year
    assert irr.iloc[-1] == pytest.approx((2 ** .5 - 1) * 100, abs=0.01)
    assert result['bench_irr'].iloc[-1] == pytest.approx(0., abs=1e-6)
    assert [trace.name for trace in figures[0].data][-2:] == [
        'Annualized return (IRR)', 'VUAA.MI annualized return (same deposits)']


def test_dividends(market, figures, capsys):
    table = pt.main('dividends')['dividends']
    # from the day before the first movement up to today
    assert (table.index[0], table.index[-1]) == (pd.Timestamp('2024-01-01'), pt.today())
    # transaction fees omitted by default
    assert table.iloc[-1].to_dict() == {'dividends': 5., 'fees': 2., 'transaction_fees': 1.,
                                        'net': 3.}
    # needs no prices
    assert market.calls == []
    [fig] = figures
    assert [trace.name for trace in fig.data] == [
        'Dividends received', 'Fees paid (without transaction fees)', 'Net (dividends - fees)']
    assert fig.layout.title.text.startswith('Portfolio Tracker, dividends and fees (cumulative)')
    # the terminal says what happens to the transaction fees too
    assert 'Transaction fees of buys and sells (1.00 EUR) are omitted' in capsys.readouterr().out


def test_dividends_with_transaction_fees(market, figures, monkeypatch):
    monkeypatch.setattr(pt, 'INCLUDE_TRANSACTION_FEES', True)
    table = pt.main('dividends')['dividends']
    assert table.iloc[-1].to_dict() == {'dividends': 5., 'fees': 3., 'transaction_fees': 1.,
                                        'net': 2.}
    assert figures[0].data[1].name == 'Fees paid (incl. transaction fees)'


def test_dividends_with_period(market, figures):
    table = pt.main('dividends', period='1mo')['dividends']
    # counted after 2024-02-29: only the fee row of March
    assert table.index[0] == pd.Timestamp('2024-02-29')
    assert table.iloc[-1].to_dict() == {'dividends': 0., 'fees': 2., 'transaction_fees': 0.,
                                        'net': -2.}
    assert figures[0].layout.title.text.startswith('Portfolio Tracker, since 2024-03-01, ')


def test_dividends_period_longer_than_the_history(market, figures):
    table = pt.main('dividends', period='5yr')['dividends']
    assert table.index[0] == pd.Timestamp('2024-01-01')
    assert 'since' not in figures[0].layout.title.text


def test_dividends_of_one_investment(market, figures):
    table = pt.main('dividends', investment='alpha')['dividends']
    assert table.iloc[-1]['dividends'] == 5.
    assert figures[0].layout.title.text.startswith('Portfolio Tracker: AAA (Alpha Corp)')


def test_dividends_none_for_the_investment(market):
    # BBB: bought and sold without fees, no dividends
    with pytest.raises(SystemExit, match=r'BBB \(Beta Werke\): no dividends or fees, '):
        pt.main('dividends', investment='beta')


def test_dividends_none_in_the_period(market):
    with pytest.raises(SystemExit, match='no dividends or fees in this period'):
        pt.main('dividends', period='5d')


def test_dividends_only_omitted_transaction_fees(market, monkeypatch, tmp_path):
    path = write(tmp_path / 'm.csv', 'date,type,ticker,symbol,shares,price_eur,fee_eur,'
                                     'amount_eur\n'
                                     '2024-01-02,buy,AAA,AAA,1,10,1,-11\n')
    monkeypatch.setattr(pt, 'MOVEMENTS_CSV', path)
    with pytest.raises(SystemExit, match=r'no dividends or fees \(Transaction fees of buys '
                                         r'and sells \(1.00 EUR\) are omitted'):
        pt.main('dividends')
    monkeypatch.setattr(pt, 'INCLUDE_TRANSACTION_FEES', True)
    assert pt.main('dividends')['dividends'].iloc[-1]['fees'] == 1.


def test_dividends_via_the_command_line(market, figures):
    result = pt.cli(['dividents', 'ytd'])
    assert result['dividends'].iloc[-1]['dividends'] == 5.

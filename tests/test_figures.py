"""Figures: performance bars and the rose chart with its label placement."""

import itertools
import math

import pandas as pd
import pytest

import portfolio_tracker as pt


def returns_frame(values, freq='Q', start='2024-01'):
    periods = pd.period_range(start, periods=len(values), freq=freq)
    first = periods.start_time
    return pd.DataFrame({'return': values, 'first': first, 'last': periods.end_time.normalize()},
                        index=periods)


def test_performance_figure():
    fig = pt.performance_figure(returns_frame([5., -2.5]), 'Q', 'Title')
    bar = fig.data[0]
    assert list(bar.x) == ['Q1 2024', 'Q2 2024']
    assert list(bar.y) == [5., -2.5]
    assert list(bar.marker.color) == [pt.GAIN_COLOR, pt.LOSS_COLOR]
    assert list(bar.text) == ['+5.0%', '-2.5%']
    assert list(bar.customdata[0]) == ['2024-01-01', '2024-03-31']
    assert fig.layout.title.text == 'Title, quarterly performance'


@pytest.mark.parametrize('freq, label, name', [
    ('M', 'Jan 2024', 'monthly'), ('Y', '2024', 'yearly')])
def test_performance_figure_labels(freq, label, name):
    fig = pt.performance_figure(returns_frame([1.], freq), freq, 'T')
    assert fig.data[0].x[0] == label and fig.layout.title.text == f'T, {name} performance'


def test_performance_figure_without_labels_when_crowded():
    fig = pt.performance_figure(returns_frame([1.] * 25, 'M'), 'M', 'T')
    assert fig.data[0].text is None


ROSE = dict(labels=['A', 'B', 'C'], costs=[100., 200., 50.], values=[150., 100., 50.])


@pytest.mark.parametrize('order, sectors', [
    (None, ['B', 'C', 'A']),         # largest, smallest, next largest ...
    ('invested', ['B', 'A', 'C']),
    ('total', ['A', 'B', 'C']),
    ('growth', ['A', 'C', 'B']),
])
def test_rose_order(order, sectors):
    fig = pt.rose_figure(**ROSE, title='T', order=order)
    assert list(fig.data[0].text) == sectors


def test_rose_geometry():
    fig = pt.rose_figure(**ROSE, title='T', order='total')
    bars = fig.data[0]
    # angle proportional to the cost, area to the value: radius = sqrt(value / cost)
    assert list(bars.width) == pytest.approx([360 * 100 / 350, 360 * 200 / 350, 360 * 50 / 350])
    assert sum(bars.width) == pytest.approx(360.)
    assert list(bars.r) == pytest.approx([math.sqrt(1.5), math.sqrt(.5), 1.])
    # sectors follow each other clockwise from the top
    assert list(bars.theta) == pytest.approx(
        list(pd.Series(bars.width).cumsum() - pd.Series(bars.width) / 2))
    circle = fig.data[1]
    assert set(circle.r) == {1.}


def test_rose_hover_uses_the_currency(monkeypatch):
    monkeypatch.setattr(pt, 'CURRENCY', 'JPY')
    template = pt.rose_figure(**ROSE, title='T').data[0].hovertemplate
    assert 'Invested: %{customdata[0]:,.0f} JPY' in template
    assert 'Value: %{customdata[1]:,.0f} JPY' in template


def test_rose_scale_ticks_are_labelled_as_returns():
    fig = pt.rose_figure(**ROSE, title='T')
    scale = fig.data[3]
    # round value/cost multiples up to 1.1 x the largest one (1.5)
    assert list(scale.text) == ['-50%', '+0%']
    assert list(scale.r) == pytest.approx([math.sqrt(.5), 1.])
    assert len(set(scale.theta)) == 1 and scale.theta[0] % 5 == 0


def test_text_box_and_clearance():
    x, y, half_w, half_h = pt.text_box('ABC', 90, 10., 1.)
    assert (x, y) == pytest.approx((10., 0.))
    assert (half_w, half_h) == (16., 8.)
    assert pt.text_box('A', 0, 5., 1.)[:2] == pytest.approx((0., 5.))
    a, b = (0, 0, 1, 1), (3, 0, 1, 1)
    assert pt.clearance(a, b) == 1.
    assert pt.clearance(a, (1, 0, 1, 1)) < 0   # overlapping


def test_rose_labels_do_not_overlap():
    texts = [f'LABEL{i}' for i in range(12)]
    theta = pd.Series([i * 10. for i in range(12)])   # crowded on one side
    radius = pd.Series([1.] * 12)
    radii, boxes, unit, r_max = pt.rose_labels(texts, theta, radius)
    assert all(r > 1. for r in radii)                  # beyond the sector tips
    assert all(pt.clearance(a, b) >= 0 for a, b in itertools.combinations(boxes, 2))
    assert r_max >= max(radii)


def dividends_table(dividends, fees, transaction_fees):
    """Cumulative table as dividends_and_fees returns it, one row per value."""
    days = pd.date_range('2024-01-01', periods=len(dividends))
    table = pd.DataFrame({'dividends': dividends, 'fees': fees,
                          'transaction_fees': transaction_fees}, index=days, dtype=float)
    table['net'] = table.dividends - table.fees
    return table


def test_dividends_figure_without_transaction_fees():
    table = dividends_table([0, 10, 15], [0, 2, 2], [0, 7, 7])
    fig = pt.dividends_figure(table, 'Title', include_transaction_fees=False)
    assert [trace.name for trace in fig.data] == [
        'Dividends received', 'Fees paid (without transaction fees)', 'Net (dividends - fees)']
    dividends, fees, net = fig.data
    # cumulative step lines over time
    assert all(trace.line.shape == 'hv' for trace in fig.data)
    assert list(dividends.x) == list(table.index)
    assert list(dividends.y) == [0., 10., 15.]
    assert list(fees.y) == [0., 2., 2.]
    assert list(net.y) == [0., 8., 13.]
    assert (dividends.line.color, fees.line.color) == (pt.GAIN_COLOR, pt.LOSS_COLOR)
    assert dividends.hovertemplate == 'Dividends received: %{y:,.2f} EUR<extra></extra>'
    title = fig.layout.title.text
    assert title.startswith('Title, dividends and fees (cumulative)')
    assert 'Dividends received: 15.00 EUR, fees paid: 2.00 EUR, net: +13.00 EUR' in title
    assert 'Transaction fees of buys and sells (7.00 EUR) are omitted: ' \
           'include_transaction_fees = false in portfolio_settings.toml' in title
    assert fig.layout.yaxis.title.text == 'Cumulative amount [EUR]'


def test_dividends_figure_with_transaction_fees():
    table = dividends_table([0, 10, 15], [0, 9, 9], [0, 7, 7])
    fig = pt.dividends_figure(table, 'T', include_transaction_fees=True)
    assert [trace.name for trace in fig.data] == [
        'Dividends received', 'Fees paid (incl. transaction fees)',
        'of which transaction fees', 'Net (dividends - fees)']
    assert list(fig.data[2].y) == [0., 7., 7.]
    assert fig.data[2].line.dash == 'dot'
    title = fig.layout.title.text
    assert 'fees paid: 9.00 EUR, net: +6.00 EUR' in title
    assert 'Fees include the transaction fees of buys and sells (7.00 EUR): ' \
           'include_transaction_fees = true in portfolio_settings.toml' in title


def test_dividends_figure_without_fees(monkeypatch):
    monkeypatch.setattr(pt, 'CURRENCY', 'USD')
    fig = pt.dividends_figure(dividends_table([0, 1234.5], [0, 0], [0, 0]), 'T', True)
    assert [trace.name for trace in fig.data] == ['Dividends received']
    title = fig.layout.title.text
    assert 'Dividends received: 1,234.50 USD, fees paid: 0.00 USD, net: +1,234.50 USD' in title
    assert fig.layout.yaxis.title.text == 'Cumulative amount [USD]'

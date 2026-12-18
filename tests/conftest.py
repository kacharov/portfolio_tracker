"""Shared fixtures of the portfolio tracker tests.

Every test runs offline and independently of the user's own settings and data:
- the settings are reset to the defaults (EUR, VUAA.MI, gold per gram, transaction
  fees omitted from the dividends graph) and the
  movements CSV points to tests/data/basic.csv;
- Yahoo Finance is blocked; the `market` fixture serves synthetic prices instead;
- "today" is 2024-03-29, the last day of the synthetic market;
- figures are collected in the `figures` list instead of opening a browser.
"""

from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import plotly.graph_objects as go
import pytest

import portfolio_tracker as pt

DATA = Path(__file__).with_name('data')
# trading days of the synthetic market
CALENDAR = pd.bdate_range('2024-01-01', '2024-03-29')
TODAY = pd.Timestamp('2024-03-29')


def ohlc(close, index=CALENDAR, spread=0.):
    """OHLC frame around the closes: open = close, high/low = close +/- spread.
    close: a number (constant price) or a Series on index."""
    close = pd.Series(close, index=index, dtype=float)
    return pd.DataFrame({'Open': close, 'High': close + spread, 'Low': close - spread,
                         'Close': close})


def step(before, after, on, index=CALENDAR):
    """Series that jumps from before to after on the given date."""
    return pd.Series(before, index=index, dtype=float).mask(index >= pd.Timestamp(on), after)


@pytest.fixture(autouse=True)
def isolate(monkeypatch):
    """Default settings, no network, fixed today."""
    monkeypatch.setattr(pt, 'CURRENCY', 'EUR')
    monkeypatch.setattr(pt, 'BENCHMARK', 'VUAA.MI')
    monkeypatch.setattr(pt, 'UNITS_PER_QUOTE', {'GC=F': 31.1035})
    monkeypatch.setattr(pt, 'INCLUDE_TRANSACTION_FEES', False)
    monkeypatch.setattr(pt, 'MOVEMENTS_CSV', DATA / 'basic.csv')
    monkeypatch.setattr(pt, 'today', lambda: TODAY)

    def no_network(symbol):
        raise RuntimeError(f'tests must not download from Yahoo Finance ({symbol})')
    monkeypatch.setattr(pt.yf, 'Ticker', no_network)


@pytest.fixture(autouse=True)
def figures(monkeypatch):
    """Figures 'shown' during the test, in order."""
    shown = []
    monkeypatch.setattr(go.Figure, 'show', lambda self, *args, **kwargs: shown.append(self))
    return shown


@pytest.fixture
def market(monkeypatch):
    """Synthetic Yahoo Finance: data maps symbol -> (OHLC frame, quote currency);
    calls lists the symbols downloaded. Tests may add or replace symbols.

    EURUSD = 2 (so 1 USD = 0.5 EUR). AAA (USD) and BBB.DE (EUR) jump by 20% on
    2024-02-01, the benchmark VUAA.MI (EUR) by 10%."""
    data = {
        'EURUSD=X': (ohlc(2.), 'USD'),
        'AAA': (ohlc(step(20., 24., '2024-02-01')), 'USD'),
        'BBB.DE': (ohlc(step(20., 24., '2024-02-01')), 'EUR'),
        'VUAA.MI': (ohlc(step(100., 110., '2024-02-01')), 'EUR'),
    }
    calls = []

    def download(symbol, start, end):
        calls.append(symbol)
        return data.get(symbol, (None, None))
    monkeypatch.setattr(pt, 'download', download)
    return SimpleNamespace(data=data, calls=calls)


@pytest.fixture
def basic():
    """Movements of tests/data/basic.csv."""
    return pt.load_movements(DATA / 'basic.csv')


def write(path, text):
    """Write a small test file and return its path."""
    path.write_text(text, encoding='utf-8')
    return path

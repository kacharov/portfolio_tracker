#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Created on Wed Dec 23 13:58:23 2020

@author: kacharov

Portfolio tracker. All portfolio movements (buys, sells, dividends, fees, taxes)
are read from the movements CSV (portfolio_movements.csv); prices come from Yahoo
Finance.

Settings: portfolio_settings.toml next to this script sets the currency, the
movements CSV, the benchmark, the units per quote and whether the dividends graph
counts the transaction fees (see DEFAULT_SETTINGS; a setting left out, or a missing
file, keeps the default).

Currency: all amounts in the CSV must be in the currency setting (default EUR), and
every graph is shown in it; Yahoo prices quoted in another currency are converted
with the daily exchange rate.

Usage: portfolio_tracker.py profit|total|personal [daily|weekly|monthly] [period] [investment]
       portfolio_tracker.py percent [daily|weekly|monthly] [period] [--benchmark SYMBOL] [investment]
       portfolio_tracker.py pie [investment]
       portfolio_tracker.py rose [invested|total|growth] [investment]
       portfolio_tracker.py performance [monthly|quarterly|yearly] [period] [investment]
       portfolio_tracker.py dividends [period] [investment]
       portfolio_tracker.py help [topic]

--benchmark (or -b) SYMBOL compares the percent graph with another Yahoo Finance
symbol instead of the benchmark setting (default VUAA.MI).

The optional period (e.g. 5d, 2wk, 1mo, 3mo, 6mo, 1yr, 5yr, ytd) starts the graph that
long ago. profit, total and personal show the same values, only for a shorter time.
percent shows the growth over the period: the portfolio value on its first day counts
as the initial deposit, deposits made during the period come on top, and the profit
made before the period is ignored. The benchmark lines start on the same day.

daily (default), weekly or monthly bins profit, percent, total and personal: one candle
per week or month (first open, highest high, lowest low, last close), dated on its
first day; the lines show the value at each close.

rose: one sector per current holding; its angle is proportional to the money invested
in the shares held (cost incl. fees) and its area to their current value, so the
radius is sqrt(value / cost) and the dashed circle marks break-even. The sectors run
clockwise from the top, by default alternating between the largest and the smallest
amount invested; invested, total or growth sort them by angle (amount invested),
area (current value) or radius (return) instead, largest first.

performance: bar chart of the percentage gain or loss in each month, quarter (default)
or year, green for gains and red for losses. It is the time-weighted return: the
daily growth of the portfolio value (positions + cash) with the deposits taken out,
compounded over the period, so it does not depend on when or how much money was
deposited. The first and the last bar can cover only part of their period (the
current one runs up to today); with a period keyword the bars start on its first day.

dividends (also spelled dividents): cumulative dividends received (as booked, i.e.
after withholding tax) and fees paid over time, and the net (dividends - fees). The
fees are the fee rows; the transaction fees of buys and sells are added only with
include_transaction_fees = true in the settings (default false). Taxes are left out.
It needs no prices, so nothing is downloaded.

The optional investment (ticker, Yahoo symbol or part of the name, case-insensitive,
e.g. nvda, nvidia, sp500) restricts everything to that one position, as if it were
the only investment of the portfolio.

CSV columns (any order and case; the file may be saved by any spreadsheet app, e.g.
Numbers or Excel: separated by commas, semicolons or tabs, with decimal points or
commas, and the dates as YYYY-MM-DD, DD.MM.YYYY, DD/MM/YY, ...):
    date              YYYY-MM-DD (or another common date format)
    type              buy, sell, dividend, fee or tax
    ticker            short name of the position
    name              full name of the investment (used to select it on the command line)
    symbol            Yahoo Finance symbol; empty if Yahoo has no data (e.g. delisted),
                      then prices are interpolated between the trade prices
    shares            number of shares (buy/sell)
    price_eur         price per share (buy, optional for sell)
    fee_eur           transaction fee (buy) or the amount of a fee/tax row
    amount_eur        cash flow of the portfolio: negative = money out (buy incl. fee,
                      fee, tax), positive = money in (sale proceeds, dividend)
    realized_pnl_eur  realized profit/loss of a sell
    note              free text
The money columns are in the currency setting. Their suffix (_eur) is optional; if
present it must be that currency (e.g. amount_gbp for GBP), so a file in another
currency is refused.
"""

import difflib
import io
import math
import re
import sys
import tomllib
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import plotly.io as pio
import yfinance as yf

# User settings, read from SETTINGS_FILE; these defaults apply to settings left out
# (or all of them without the file). Described in portfolio_settings.toml.
SETTINGS_FILE = Path(__file__).with_name('portfolio_settings.toml')
DEFAULT_SETTINGS = {
    # portfolio currency: the CSV amounts are in it, the graphs are shown in it
    'currency': 'EUR',
    # movements CSV; relative to the folder of the settings file
    'movements_csv': 'portfolio_movements.csv',
    # default benchmark of the percent graph (accumulating ETF, so its price
    # includes dividends); --benchmark SYMBOL replaces it
    'benchmark': 'VUAA.MI',
    # symbols quoted per a different unit than the one held -> held units per quoted
    # unit: gold (GC=F) is quoted per troy ounce, but the position is held in grams
    'units_per_quote': {'GC=F': 31.1035},
    # dividends graph: false = fees paid are only the fee rows of the CSV; true = the
    # transaction fees of buys and sells (fee column) are added to them
    'include_transaction_fees': False,
}


def is_number(value):
    """True for an int or float (TOML numbers), not for a bool."""
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def load_settings(path=SETTINGS_FILE):
    """DEFAULT_SETTINGS updated with the settings file (if it exists). Stops with a
    message naming the line or the setting if the file is not valid TOML, has an
    unknown setting or a value of the wrong kind. The CSV path is returned as an
    absolute Path, currency and benchmark in upper case."""
    settings = dict(DEFAULT_SETTINGS)
    path = Path(path)
    if path.exists():
        try:
            with path.open('rb') as file:
                user = tomllib.load(file)
        except tomllib.TOMLDecodeError as error:
            sys.exit(f'{path.name}: {error}. Text values need quotes, e.g. '
                     f'currency = "{DEFAULT_SETTINGS["currency"]}"; true and false are '
                     f'written in lower case, without quotes.')
        unknown = [key for key in user if key not in settings]
        if unknown:
            hints = [f'{key!r} (did you mean {close[0]!r}?)' if close else repr(key)
                     for key in unknown
                     for close in [difflib.get_close_matches(key, settings, n=1)]]
            sys.exit(f'{path.name}: unknown setting(s) {", ".join(hints)}; '
                     f'known: {", ".join(settings)}')
        settings.update(user)

    def fail(key, expected):
        sys.exit(f'{path.name}: invalid {key} {settings[key]!r}; it must be {expected}')

    for key in ('currency', 'movements_csv', 'benchmark'):
        if not isinstance(settings[key], str) or not settings[key].strip():
            fail(key, 'a text in quotes, e.g. ' + f'{key} = "{DEFAULT_SETTINGS[key]}"')
    settings['currency'] = settings['currency'].strip().upper()
    if not re.fullmatch(r'[A-Z]{3}', settings['currency']):
        fail('currency', 'a three-letter currency code such as "EUR", "USD" or "GBP"')
    settings['benchmark'] = settings['benchmark'].strip().upper()
    csv = Path(settings['movements_csv'].strip()).expanduser()
    settings['movements_csv'] = csv if csv.is_absolute() else path.parent / csv
    units = settings['units_per_quote']
    # in TOML every key below [units_per_quote] belongs to that table
    misplaced = [key for key in units if key in DEFAULT_SETTINGS] \
        if isinstance(units, dict) else []
    if misplaced:
        sys.exit(f'{path.name}: {", ".join(misplaced)} is written below [units_per_quote], '
                 f'so it counts as a symbol of that table. Move it above the '
                 f'[units_per_quote] line.')
    if not isinstance(units, dict) or not all(is_number(v) and v > 0 for v in units.values()):
        fail('units_per_quote', 'a table of symbols and positive numbers, e.g.\n'
             '  [units_per_quote]\n  "GC=F" = 31.1035')
    if not isinstance(settings['include_transaction_fees'], bool):
        fail('include_transaction_fees', 'true or false (lower case, without quotes), '
             'e.g. include_transaction_fees = false')
    return settings


SETTINGS = load_settings()
CURRENCY = SETTINGS['currency']
MOVEMENTS_CSV = SETTINGS['movements_csv']
# example portfolio shipped with the tracker
EXAMPLE_CSV = Path(__file__).with_name('example_movements.csv')
BENCHMARK = SETTINGS['benchmark']
UNITS_PER_QUOTE = SETTINGS['units_per_quote']
INCLUDE_TRANSACTION_FEES = SETTINGS['include_transaction_fees']

# columns of the movements CSV; only the required ones must be present in the file.
# The money columns may carry the currency as suffix in the file, e.g. amount_eur.
MONEY_COLUMNS = ('price', 'fee', 'amount', 'realized_pnl')
REQUIRED_COLUMNS = ('date', 'type', 'ticker', 'shares', 'amount')
TEXT_COLUMNS = ('type', 'ticker', 'name', 'symbol', 'note')
NUMBER_COLUMNS = ('shares',) + MONEY_COLUMNS
MOVEMENT_TYPES = ('buy', 'sell', 'dividend', 'fee', 'tax')
CSV_SEPARATORS = (',', ';', '\t')
# characters a spreadsheet may add to a number: spaces (also non-breaking), currency
# signs, apostrophes as thousands separators
NUMBER_JUNK = re.compile(r"[\s'’€$£¥]")
GRAPHS = ('profit', 'percent', 'total', 'personal', 'pie', 'rose', 'performance',
          'dividends')
# other spellings accepted for a graph (also as a help topic)
GRAPH_ALIASES = {'dividents': 'dividends'}
# sort orders of the rose sectors: keyword -> sort column
ROSE_ORDERS = {'invested': 'cost', 'total': 'value', 'growth': 'ratio'}
# bar intervals of the performance graph: keyword -> pandas period frequency
PERFORMANCE_FREQS = {'monthly': 'M', 'quarterly': 'Q', 'yearly': 'Y'}
PERFORMANCE_LABELS = {'M': '%b %Y', 'Q': 'Q%q %Y', 'Y': '%Y'}
# candle binning of the time-series graphs: keyword -> pandas period frequency
CANDLE_GRAPHS = ('profit', 'percent', 'total', 'personal')
CANDLE_BINS = {'daily': None, 'weekly': 'W', 'monthly': 'M'}
BIN_HOVER = {'W': 'Week of %Y-%m-%d', 'M': '%b %Y'}
GAIN_COLOR, LOSS_COLOR = '#3b8526', '#c73636'
OHLC = ['Open', 'High', 'Low', 'Close']
BENCHMARK_OPTIONS = ('-b', '--benchmark')
# Yahoo quotes some exchanges in the minor unit (pence, cents, agorot)
MINOR_CURRENCIES = {'GBp': 'GBP', 'GBX': 'GBP', 'ZAc': 'ZAR', 'ILA': 'ILS'}
# period keyword: number + unit (days, weeks, months, years), or ytd
PERIOD = re.compile(r'(\d+)(d|wk|mo|y|yr)|ytd')
PERIOD_UNITS = {'d': 'days', 'wk': 'weeks', 'mo': 'months', 'y': 'years', 'yr': 'years'}


def read_text(path):
    """Contents of a text file in UTF-8 (with or without BOM), otherwise Windows-1252."""
    data = Path(path).read_bytes()
    try:
        return data.decode('utf-8-sig')
    except UnicodeDecodeError:
        return data.decode('cp1252')


def column_name(header):
    """Column name in the CSV header -> canonical name, e.g. ' Amount EUR' -> 'amount_eur'."""
    return re.sub(r'\W+', '_', header.strip().lower()).strip('_')


def money_column(name):
    """Canonical column name without a currency suffix ('amount_eur' -> 'amount') and
    the suffix in upper case ('EUR'; None without one). Other names stay as they are."""
    match = re.fullmatch(rf"({'|'.join(MONEY_COLUMNS)})_([a-z]{{3}})", name)
    return (match[1], match[2].upper()) if match else (name, None)


def shown(column):
    """Column name as written in the CSV, e.g. 'amount' -> 'amount_eur'."""
    return f'{column}_{CURRENCY.lower()}' if column in MONEY_COLUMNS else column


def clean_number(text):
    """Number text without spaces, currency signs and apostrophes (thousands
    separators); a typographic minus or accounting parentheses become '-'."""
    text = NUMBER_JUNK.sub('', text).replace('−', '-')
    if text.startswith('(') and text.endswith(')'):
        text = '-' + text[1:-1]
    return text


def decimal_mark(cells, separator):
    """',' or '.', whichever most numbers in the cells use as decimal mark. A single
    mark before exactly three digits may be a thousands separator and does not count;
    without evidence a ';'-separated file (European spreadsheet) uses ','."""
    votes = {',': 0, '.': 0}
    for cell in cells:
        marks = re.findall(r'[.,]', cell)
        if len(set(marks)) == 2 or len(marks) == 1 and not re.search(r'[.,]\d{3}$', cell):
            votes[marks[-1]] += 1
    if votes[','] == votes['.']:
        return ',' if separator == ';' else '.'
    return max(votes, key=votes.get)


def parse_number(text, decimal):
    """Float of a cleaned number with either decimal mark and optional thousands
    separators (54.08, 54,08, 1,189.85, 1.189,85); NaN if empty or not a number.
    decimal decides the ambiguous 1,234 and 1.234."""
    marks = re.findall(r'[.,]', text)
    point = marks[-1] if marks else None
    if point and len(set(marks)) == 1 and (
            len(marks) > 1 or point != decimal and re.search(r'[.,]\d{3}$', text)):
        point = None  # only thousands separators
    whole, _, fraction = text.rpartition(point) if point else (text, '', '')
    try:
        return float(re.sub(r'[.,]', '', whole) + ('.' + fraction if point else ''))
    except ValueError:
        return np.nan


def parse_dates(cells):
    """Dates written as YYYY-MM-DD, as day.month.year (also with / or - and a two-digit
    year), as month/day/year if a day number over 12 shows that order, or with a
    month name; a time of day is ignored. NaT if not a date."""
    ymd = cells.str.extract(r'^(\d{4})\D(\d{1,2})\D(\d{1,2})(?:[ T].*)?$').astype(float)
    ymd.columns = ['year', 'month', 'day']
    other = cells.str.extract(r'^(\d{1,2})\D(\d{1,2})\D(\d{4}|\d{2})(?:[ T].*)?$').astype(float)
    month_first = (other[1] > 12).any() and not (other[0] > 12).any()
    other.columns = ['month', 'day', 'year'] if month_first else ['day', 'month', 'year']
    other['year'] += np.where(other.year < 100, 2000, 0)
    dates = pd.to_datetime(ymd.fillna(other), errors='coerce')
    rest = dates.isna() & (cells != '')
    if rest.any():
        dates[rest] = pd.to_datetime(cells[rest], format='mixed', dayfirst=not month_first,
                                     errors='coerce')
    return dates


def load_movements(path=None):
    """Movements from the CSV file as written by any spreadsheet app: separated by
    commas, semicolons or tabs, with either decimal mark, the dates in any common
    format, column names in any case and order. Stops with a list of the rows it
    cannot read and warns about amounts whose sign looks wrong. path: the CSV file,
    by default MOVEMENTS_CSV (the movements_csv setting)."""
    path = MOVEMENTS_CSV if path is None else path
    if not Path(path).is_file():
        sys.exit(f'Movements CSV {path} not found. Set movements_csv in '
                 f'{SETTINGS_FILE.name} to its path (movements_csv = '
                 f'"{EXAMPLE_CSV.name}" shows the example portfolio).')
    text = read_text(path)
    header = next((line for line in text.splitlines() if line.strip()), '')
    separator = max(CSV_SEPARATORS, key=header.count)
    m = pd.read_csv(io.StringIO(text), sep=separator, dtype=str, keep_default_na=False,
                    skip_blank_lines=False)
    m.columns = [column_name(c) for c in m.columns]
    m = m.loc[:, [c != '' and not c.startswith('unnamed') for c in m.columns]]
    found = ', '.join(m.columns)
    columns = [money_column(c) for c in m.columns]
    wrong = sorted({f'{c}_{suffix.lower()}' for c, suffix in columns
                    if suffix and suffix != CURRENCY})
    if wrong:
        sys.exit(f'{Path(path).name}: column(s) {", ".join(wrong)} are not in {CURRENCY}, '
                 f'the currency set in {SETTINGS_FILE.name}. Either convert the amounts '
                 f'to {CURRENCY} and rename the columns, or set currency in '
                 f'{SETTINGS_FILE.name} to the currency of the file.')
    m.columns = [c for c, _ in columns]
    missing = [shown(c) for c in REQUIRED_COLUMNS if c not in m]
    if missing:
        sys.exit(f'{Path(path).name}: missing column(s) {", ".join(missing)}; '
                 f'found {found}')
    for column in TEXT_COLUMNS + NUMBER_COLUMNS:
        if column not in m:
            m[column] = ''
    m = m.apply(lambda cells: cells.str.strip())
    m.index += 2  # row number in the spreadsheet, the header being row 1
    m = m[(m != '').any(axis=1)]
    m['type'] = m.type.str.lower()

    problems = []
    def check(bad, what):
        problems.extend(f'row {row}: {what(row)}' for row in m.index[bad])

    raw = m.copy()
    m['date'] = parse_dates(raw.date)
    check(m.date.isna(), lambda row: f'date {raw.date[row]!r} is not a date')
    check(~m.type.isin(MOVEMENT_TYPES),
          lambda row: f'type {raw.type[row]!r} is not one of {", ".join(MOVEMENT_TYPES)}')
    check(m.ticker == '', lambda row: 'ticker is empty')
    numbers = raw[list(NUMBER_COLUMNS)].apply(lambda cells: cells.map(clean_number))
    decimal = decimal_mark(numbers.to_numpy().ravel(), separator)
    for column in NUMBER_COLUMNS:
        m[column] = numbers[column].map(lambda cell: parse_number(cell, decimal))
        check(m[column].isna() & (numbers[column] != ''),
              lambda row: f'{shown(column)} {raw[column][row]!r} is not a number')
    check(m.amount.isna() & (numbers.amount == ''), lambda row: f'{shown("amount")} is empty')
    check(m.type.isin(['buy', 'sell']) & m.shares.isna(), lambda row: 'shares is empty')
    if problems:
        sys.exit(f'{Path(path).name}: cannot read\n  ' + '\n  '.join(problems))

    sign = np.sign(m.amount)
    for row in m.index[(m.type.isin(['buy', 'fee', 'tax']) & (sign > 0))
                       | ((m.type == 'dividend') & (sign < 0))]:
        print(f'Warning: {Path(path).name} row {row}: {m.type[row]} {m.ticker[row]} has '
              f'{shown("amount")} {m.amount[row]:+.2f}; money out is negative, money in '
              f'positive', file=sys.stderr)

    m[['fee', 'realized_pnl']] = m[['fee', 'realized_pnl']].fillna(0.)
    return m.sort_values('date', kind='stable').reset_index(drop=True)


def normalize(text):
    """Lowercase letters and digits only, so that 'S&P 500' matches 'sp500'."""
    return re.sub(r'[^a-z0-9]', '', str(text).lower())


def find_ticker(movements, query):
    """Ticker of the investment the query refers to: an exact match of the ticker or
    Yahoo symbol, otherwise the only investment whose name contains the query."""
    key = normalize(query)
    investments = movements.drop_duplicates('ticker')[['ticker', 'symbol', 'name']]
    if not key:
        sys.exit(f'Invalid investment: {query!r}')
    exact = [row.ticker for row in investments.itertuples()
             if key in (normalize(row.ticker), normalize(row.symbol))]
    matches = exact or [row.ticker for row in investments.itertuples()
                        if key in normalize(row.name)]
    if len(matches) == 1:
        return matches[0]
    if matches:
        sys.exit(f'{query!r} matches several investments: {", ".join(matches)}')
    candidates = {normalize(text): row.ticker for row in investments.itertuples()
                  for text in (row.ticker, row.name)}
    close = dict.fromkeys(candidates[c] for c in difflib.get_close_matches(key, candidates, n=5))
    hint = f' Did you mean: {", ".join(close)}?' if close else ''
    sys.exit(f'No investment matches {query!r}.{hint}')


def today():
    """Today's date (midnight)."""
    return pd.Timestamp.today().normalize()


def period_start(period):
    """Date a period keyword (e.g. 6mo, 1yr, ytd) reaches back to from today."""
    now = today()
    if period == 'ytd':
        # last close of the previous year
        return pd.Timestamp(now.year - 1, 12, 31)
    number, unit = PERIOD.fullmatch(period).groups()
    return now - pd.DateOffset(**{PERIOD_UNITS[unit]: int(number)})


def download(symbol, start, end):
    """Daily OHLC prices with a tz-naive date index, plus the quote currency.

    Prices are split-adjusted but not dividend-adjusted (auto_adjust=False):
    dividends are booked separately from the movements CSV."""
    ticker = yf.Ticker(symbol)
    history = ticker.history(interval='1d', start=start, end=end, auto_adjust=False)
    if history.empty:
        return None, None
    history.index = pd.to_datetime(history.index.date)
    history = history[~history.index.duplicated(keep='last')]
    return history[OHLC], ticker.history_metadata.get('currency')


def exchange_rate(currency, start, end, rates):
    """Daily OHLC exchange rate: units of currency per unit of CURRENCY (None if Yahoo
    has no rate). Downloaded pairs are kept in rates (Yahoo symbol -> OHLC)."""
    for pair, invert in ((f'{CURRENCY}{currency}=X', False), (f'{currency}{CURRENCY}=X', True)):
        if pair not in rates:
            rates[pair], _ = download(pair, start, end)
        if rates[pair] is not None:
            return 1 / rates[pair] if invert else rates[pair]
    return None


def market_prices(symbol, start, end, rates):
    """Daily OHLC prices of a symbol in CURRENCY per unit held (None if Yahoo has no
    data). rates: exchange rates downloaded so far, see exchange_rate."""
    prices, currency = download(symbol, start, end)
    if prices is None:
        return None
    if currency in MINOR_CURRENCIES:
        prices, currency = prices / 100, MINOR_CURRENCIES[currency]
    if currency != CURRENCY:
        rate = exchange_rate(currency, start, end, rates)
        if rate is None:
            raise ValueError(f'{symbol}: no exchange rate from its currency {currency} '
                             f'to {CURRENCY}')
        # days without an exchange rate quote use the last one
        rate = rate.reindex(prices.index.union(rate.index)).ffill().bfill()
        prices = prices / rate.reindex(prices.index)
    return prices / UNITS_PER_QUOTE.get(symbol, 1.)


def simulated_prices(trades, calendar):
    """Prices for tickers without market data: linear between the trade prices."""
    trades = trades[trades.type.isin(['buy', 'sell'])]
    # sells without a recorded price: use proceeds per share
    price = trades.price.fillna((trades.amount / trades.shares).clip(lower=0.))
    points = price.groupby(trades.date).last()
    days = pd.date_range(calendar[0], calendar[-1], freq='D')
    close = points.reindex(days.union(points.index)).interpolate().bfill().ffill().reindex(calendar)
    return pd.DataFrame({column: close for column in OHLC})


def running_total(values, dates, calendar):
    """Cumulative sum of values booked on dates, as a step function on calendar."""
    return values.groupby(dates).sum().cumsum().reindex(calendar, method='ffill').fillna(0.)


def position_profit(moves, prices, calendar):
    """Daily profit (OHLC) of one position: unrealized P/L of the shares held
    + realized P/L of sales + dividends - fees and taxes.

    Also returns the shares held, their cost and the realized part of the profit."""
    buy, sell = moves.type == 'buy', moves.type == 'sell'
    d_shares = moves.shares.where(buy, 0.) - moves.shares.where(sell, 0.)
    # cost of the shares held: buys add price + fee; sales remove the cost of
    # the shares sold, i.e. proceeds - realized P/L
    d_cost = (moves.shares*moves.price + moves.fee).where(buy, 0.) \
        - (moves.amount - moves.realized_pnl).where(sell, 0.)
    d_other = moves.realized_pnl.where(sell, 0.) + moves.amount.where(~(buy | sell), 0.)

    shares = running_total(d_shares, moves.date, calendar)
    held = shares.abs() > 1e-9
    cost = running_total(d_cost, moves.date, calendar).where(held, 0.)
    realized = running_total(d_other, moves.date, calendar)

    profit = pd.DataFrame(index=calendar)
    for column in OHLC:
        value = (shares*prices[column]).where(held, 0.)
        profit[column] = value - cost + realized
    return profit, shares, cost, realized


def benchmark_profit(personal, prices):
    """Daily profit of a shadow portfolio that invests every deposit into the
    benchmark on the day it is made (no fees, no sales)."""
    deposits = personal.diff().fillna(personal.iloc[0]).clip(lower=0.)
    shares = (deposits / prices).cumsum()
    return shares * prices - personal


def bin_start(index, freq):
    """First day of the week (Monday) or month each date falls in."""
    return index.to_period(freq).start_time


def bin_candles(frame, freq):
    """Daily OHLC -> one candle per week or month (freq: W or M), dated on its first
    day: the first open, the highest high, the lowest low and the last close. High and
    low are taken over all four columns, because a summed daily high or low can lie
    inside the open-close range."""
    groups = frame.groupby(bin_start(frame.index, freq))
    return pd.DataFrame({'Open': groups['Open'].first(), 'High': groups[OHLC].max().max(axis=1),
                         'Low': groups[OHLC].min().min(axis=1), 'Close': groups['Close'].last()})


def bin_closes(series, freq):
    """Daily values -> the last one of each week or month, dated on its first day
    like the candles, so that a line runs through the candle closes."""
    return series.groupby(bin_start(series.index, freq)).last()


def annualized_return(value, deposits, min_years=1.):
    """Money-weighted annualized return [%] (IRR) for each day: the constant yearly
    rate at which the deposits made so far, each compounded from its own date, grow
    to that day's value. value: portfolio value (positions + cash, so dividends and
    sale proceeds count); deposits: cumulative personal money. NaN during the first
    min_years after the first deposit, where annualizing gives meaningless numbers."""
    flows = deposits.diff().fillna(deposits.iloc[0])
    flows = flows[flows > 0]
    # years each deposit has been invested on each day (rows: days, columns: deposits)
    age = (value.index.values[:, None] - flows.index.values[None, :]) \
        / np.timedelta64(1, 'D') / 365.25
    amount = np.where(age >= 0, flows.to_numpy()[None, :], 0.)
    age = np.clip(age, 0., None)
    # the grown deposits increase with the rate: bisect log(1 + rate) for all days at once
    low, high = np.full(len(value), -10.), np.full(len(value), 10.)
    for _ in range(60):
        mid = (low + high) / 2
        too_high = (amount * np.exp(mid[:, None] * age)).sum(axis=1) > value.to_numpy()
        high, low = np.where(too_high, mid, high), np.where(too_high, low, mid)
    rate = pd.Series(np.expm1((low + high) / 2) * 100, index=value.index)
    started = value.index >= flows.index[0] + pd.DateOffset(years=min_years)
    return rate.where(started & (value > 0))


def period_returns(value, deposits, freq, after=None):
    """Time-weighted return [%] for each month, quarter or year (freq: M, Q or Y).

    Each day's growth factor is the value at its close divided by the value at the
    previous close plus that day's deposit, so deposits don't count as gains; the
    factors are multiplied over each period. value: portfolio value (positions +
    cash); deposits: cumulative personal money; after: only use the days after it.
    Returns the returns plus the close each period's return starts from (the last
    close before it, or the first deposit) and the last close it includes."""
    flows = deposits.diff().fillna(deposits.iloc[0])
    base = value.shift(1).fillna(0.) + flows
    daily = (value / base.where(base > 0)).fillna(1.)
    # start with the first deposit (or after the given day)
    daily = daily[(deposits > 0) & (daily.index > after if after is not None else True)]
    groups = daily.groupby(daily.index.to_period(freq))
    days = pd.Series(daily.index, index=daily.index)
    # a day's growth starts from the previous close (the first day's from the deposit)
    previous = days.shift(1).fillna(days).groupby(daily.index.to_period(freq))
    days = days.groupby(daily.index.to_period(freq))
    return pd.DataFrame({'return': (groups.prod() - 1) * 100,
                         'first': previous.min(), 'last': days.max()})


def performance_figure(returns, freq, title):
    """Bars of the returns per period: green for gains, red for losses."""
    labels = [p.strftime(PERFORMANCE_LABELS[freq]) for p in returns.index]
    gain = returns['return']
    # closes each bar runs between (the first and the last bar may be partial)
    since = returns['first'].dt.strftime('%Y-%m-%d')
    until = returns['last'].dt.strftime('%Y-%m-%d')
    fig = go.Figure(go.Bar(
        x=labels, y=gain, marker=dict(color=np.where(gain >= 0, GAIN_COLOR, LOSS_COLOR)),
        customdata=np.stack([since, until], axis=1),
        # value labels only while they fit next to each other
        text=gain.map('{:+.1f}%'.format) if len(gain) <= 24 else None,
        textposition='outside', cliponaxis=False,
        hovertemplate='<b>%{x}</b>: %{y:+.2f}%<br>'
                      '%{customdata[0]} to %{customdata[1]}<extra></extra>'))
    name = {v: k for k, v in PERFORMANCE_FREQS.items()}[freq]
    fig.update_layout(title=f'{title}, {name} performance', yaxis_title='%',
                      yaxis=dict(ticksuffix=' %', zeroline=True, zerolinecolor='gray',
                                 zerolinewidth=1),
                      xaxis=dict(type='category'), bargap=0.3, showlegend=False)
    return fig


def dividends_and_fees(movements, after, end, include_transaction_fees):
    """Cumulative dividends received and fees paid, as positive amounts, counted from
    the day after `after` up to end. One row on `after` (all zero), on each day with
    a dividend or a fee, and on end. Columns:
    - dividends: the dividend rows, as booked (after withholding tax);
    - fees: the fee rows, plus the transaction fees if include_transaction_fees;
    - transaction_fees: the transaction fees of buys and sells (fee column), counted
      whether they are included in fees or not;
    - net: dividends - fees.
    Taxes are left out."""
    moves = movements[(movements.date > after) & (movements.date <= end)]
    daily = pd.DataFrame({
        'dividends': moves.amount.where(moves.type == 'dividend', 0.),
        'fees': (-moves.amount).where(moves.type == 'fee', 0.),
        'transaction_fees': moves.fee.where(moves.type.isin(['buy', 'sell']), 0.)})
    if include_transaction_fees:
        daily['fees'] += daily['transaction_fees']
    daily = daily[(daily != 0).any(axis=1)]
    daily = daily.groupby(moves.date[daily.index]).sum()
    days = daily.index.union(pd.DatetimeIndex([after, end]))
    table = daily.reindex(days, fill_value=0.).cumsum()
    table['net'] = table['dividends'] - table['fees']
    return table


def transaction_fees_note(table, include_transaction_fees):
    """What happens to the transaction fees, naming the setting that decides it."""
    amount = f'{table["transaction_fees"].iloc[-1]:,.2f} {CURRENCY}'
    setting = (f'include_transaction_fees = {str(include_transaction_fees).lower()} '
               f'in {SETTINGS_FILE.name}')
    if include_transaction_fees:
        return f'Fees include the transaction fees of buys and sells ({amount}): {setting}'
    return f'Transaction fees of buys and sells ({amount}) are omitted: {setting}'


def dividends_figure(table, title, include_transaction_fees):
    """Cumulative dividends and fees over time (step lines), see dividends_and_fees.
    The title gives the totals and says whether the transaction fees are included.
    The fee lines are left out if there are no fees."""
    total = table.iloc[-1]
    included = 'incl.' if include_transaction_fees else 'without'
    lines = [('dividends', 'Dividends received', dict(color=GAIN_COLOR, width=2))]
    if total['fees']:
        lines += [('fees', f'Fees paid ({included} transaction fees)',
                   dict(color=LOSS_COLOR, width=2)),
                  ('net', 'Net (dividends - fees)', dict(color='gray', width=1.5, dash='dash'))]
    if include_transaction_fees and total['transaction_fees']:
        lines.insert(2, ('transaction_fees', 'of which transaction fees',
                         dict(color=LOSS_COLOR, width=1, dash='dot')))
    fig = go.Figure([go.Scatter(x=table.index, y=table[column], name=name, line=line,
                                line_shape='hv',
                                hovertemplate=f'{name}: %{{y:,.2f}} {CURRENCY}<extra></extra>')
                     for column, name, line in lines])
    fig.update_layout(
        title=f'{title}, dividends and fees (cumulative)<br><sup>Dividends received: '
              f'{total["dividends"]:,.2f} {CURRENCY}, fees paid: {total["fees"]:,.2f} '
              f'{CURRENCY}, net: {total["net"]:+,.2f} {CURRENCY}<br>'
              f'{transaction_fees_note(table, include_transaction_fees)}</sup>',
        yaxis_title=f'Cumulative amount [{CURRENCY}]', hovermode='x unified',
        margin=dict(t=120))
    return fig


def text_box(text, angle, d, unit):
    """Estimated box (x, y, half width, half height) of a horizontal text centered at
    distance d from the origin in the direction angle (degrees clockwise from the top)."""
    return (d * math.sin(math.radians(angle)), d * math.cos(math.radians(angle)),
            (4 * len(text) + 4) * unit, 8 * unit)


def clearance(a, b):
    """Gap between two text boxes (negative if they overlap)."""
    return max(abs(a[0] - b[0]) - a[2] - b[2], abs(a[1] - b[1]) - a[3] - b[3])


def rose_labels(texts, theta, radius, plot_px=225):
    """Radii that put each label just beyond the tip of its sector, pushed further out
    along the sector while it overlaps an earlier label. Label sizes are estimated for
    a polar plot of about plot_px pixels radius. Also returns the label boxes, the
    radial units per pixel and the radial axis range."""
    unit = max(radius.max(), 1.) * 1.15 / plot_px
    boxes, radii = [], []
    for text, angle, r in zip(texts, theta, radius):
        _, _, half_w, half_h = text_box(text, angle, 0., unit)
        # clear the tip of the sector
        d = r + abs(math.sin(math.radians(angle))) * half_w \
            + abs(math.cos(math.radians(angle))) * half_h + 3 * unit
        while any(clearance(text_box(text, angle, d, unit), box) < 0 for box in boxes):
            d += half_h
        boxes.append(text_box(text, angle, d, unit))
        radii.append(d)
    r_max = max(math.hypot(abs(x) + w, abs(y) + h) for x, y, w, h in boxes)
    return radii, boxes, unit, max(r_max, radius.max(), 1.) * 1.02


def rose_scale_angle(ticks, boxes, unit, center, width, radius):
    """Direction (degrees clockwise from the top) for the radial scale. Its tick
    labels (ticks maps radius -> text) must not overlap the sector labels or each
    other; then as few as possible should sit on top of a sector, where they are
    hard to read; then they should be as far as possible from the other labels."""
    start = center - width / 2

    def score(angle):
        own = [text_box(text, angle, r, unit) for r, text in ticks.items()]
        gaps = [clearance(a, b) for a in own for b in boxes]
        gaps += [clearance(a, b) for a, b in zip(own, own[1:])]
        gap = min(gaps, default=0.)
        sector = (start <= angle).values.nonzero()[0][-1]
        on_bars = sum(r - box[3] < radius.iloc[sector] for r, box in zip(ticks, own))
        return min(gap, 0.), -on_bars, gap
    return max(range(0, 360, 5), key=score)


def rose_figure(labels, costs, values, title, order=None):
    """Rose chart of the current holdings: sector angle proportional to the cost of
    the shares held, sector area proportional to their current value.

    order: a key of ROSE_ORDERS to sort the sectors by, largest first; by default
    they alternate between the largest and the smallest cost."""
    rose = pd.DataFrame({'cost': costs, 'value': values}, index=labels)
    # area = width * r^2 / 2  ->  r^2 proportional to value / cost
    rose['ratio'] = rose.value / rose.cost
    if order:
        rose = rose.sort_values(ROSE_ORDERS[order], ascending=False)
    else:
        rose = rose.sort_values('cost', ascending=False)
        n = len(rose)
        rose = rose.iloc[[i // 2 if i % 2 == 0 else n - 1 - i // 2 for i in range(n)]]
    width = rose.cost / rose.cost.sum() * 360
    center = width.cumsum() - width / 2
    ratio = rose.ratio
    radius = ratio ** 0.5
    colors = pio.templates[pio.templates.default].layout.colorway or ['#636efa']
    hover = pd.DataFrame({'invested': rose.cost, 'value': rose.value,
                          'invested_share': rose.cost / rose.cost.sum() * 100,
                          'value_share': rose.value / rose.value.sum() * 100,
                          'gain': (ratio - 1) * 100})

    fig = go.Figure(go.Barpolar(
        r=radius, theta=center, width=width, text=rose.index,
        marker=dict(color=[colors[i % len(colors)] for i in range(len(rose))],
                    line=dict(color='white', width=1)),
        customdata=hover, showlegend=False,
        hovertemplate='<b>%{text}</b><br>'
                      f'Invested: %{{customdata[0]:,.0f}} {CURRENCY} (%{{customdata[2]:.1f}}%)<br>'
                      f'Value: %{{customdata[1]:,.0f}} {CURRENCY} (%{{customdata[3]:.1f}}%)<br>'
                      'Return: %{customdata[4]:+.1f}%<extra></extra>'))
    circle = list(range(0, 361, 2))
    fig.add_trace(go.Scatterpolar(r=[1.] * len(circle), theta=circle, mode='lines',
                                  name='Break-even (value = invested)', hoverinfo='skip',
                                  line=dict(color='gray', dash='dash', width=1)))
    label_r, label_boxes, unit, r_max = rose_labels(rose.index, center, radius)
    fig.add_trace(go.Scatterpolar(r=label_r, theta=center, text=rose.index, mode='text',
                                  showlegend=False, hoverinfo='skip'))

    # radial ticks at round value/cost multiples, labelled as returns
    multiples = [m for m in (0.5, 1, 2, 4, 8, 16, 32, 64, 128)
                 if m <= max(ratio.max(), 1.) * 1.1]
    ticks = {m ** 0.5: f'{(m - 1) * 100:+.0f}%' for m in multiples}
    # tick labels drawn as text on the grid circles, where they don't collide
    scale_angle = rose_scale_angle(ticks, label_boxes, unit, center, width, radius)
    fig.add_trace(go.Scatterpolar(r=list(ticks), theta=[scale_angle] * len(ticks),
                                  text=list(ticks.values()), mode='text',
                                  textfont=dict(color='#555'), showlegend=False,
                                  hoverinfo='skip'))
    fig.update_layout(
        title=title, showlegend=True,
        polar=dict(
            angularaxis=dict(direction='clockwise', rotation=90, showticklabels=False,
                             ticks='', showgrid=False),
            radialaxis=dict(range=[0, r_max],
                            tickvals=list(ticks), showticklabels=False, showline=False,
                            ticks='')))
    return fig


def main(graph, investment=None, order=None, period=None, frequency=None,
         benchmark_symbol=None):
    """frequency: bar interval of the performance graph (default quarterly), or the
    candle binning of the profit, percent, total and personal graphs (default daily).
    benchmark_symbol: of the percent graph, by default BENCHMARK (the setting)."""
    benchmark_symbol = benchmark_symbol or BENCHMARK
    if graph == 'performance':
        frequency = frequency or 'quarterly'
    movements = load_movements()
    title = 'Portfolio Tracker'
    if investment:
        # keep only this position's movements: deposits, cash, benchmark and all
        # graphs then describe it as if it were the only investment
        ticker = find_ticker(movements, investment)
        movements = movements[movements.ticker == ticker]
        name = movements.name.iloc[0]
        title = f'{title}: {ticker}' + (f' ({name})' if name and name != ticker else '')
    if graph == 'dividends':
        return show_dividends(movements, title, period)
    start = movements.date.min()
    end = pd.Timestamp((datetime.today() + timedelta(days=1)).strftime('%Y-%m-%d'))

    # trading days: those of a forex pair, which is quoted every weekday
    rates = {'EURUSD=X': download('EURUSD=X', start, end)[0]}
    calendar = rates['EURUSD=X'].index

    if graph == 'percent':
        # checked first, so that a wrong symbol fails before the slow downloads
        bench_prices = market_prices(benchmark_symbol, start, end, rates)
        if bench_prices is None:
            sys.exit(f'No Yahoo Finance data for the benchmark {benchmark_symbol!r}.')
        bench_prices = bench_prices['Close'].dropna()
        if bench_prices.index[0] > start + timedelta(days=7):
            print(f'{benchmark_symbol}: prices only from {bench_prices.index[0]:%Y-%m-%d}; '
                  'earlier deposits are invested in it at its first price')

    profit = pd.DataFrame(0., index=calendar, columns=OHLC)
    realized = pd.Series(0., index=calendar)
    labels, values, costs = [], [], []
    for ticker, moves in movements.groupby('ticker', sort=False):
        symbol = moves.symbol.iloc[0]
        prices = market_prices(symbol, start, end, rates) if symbol else None
        if prices is None:
            if symbol:
                print(f'{ticker}: no Yahoo data for {symbol}, interpolating between trade prices')
            prices = simulated_prices(moves, calendar)
        # holidays and days without quotes carry the last price forward
        prices = prices.reindex(calendar).ffill()

        position, shares, cost, position_realized = position_profit(moves, prices, calendar)
        profit += position
        realized += position_realized
        if shares.iloc[-1] > 1e-9:
            labels.append(ticker)
            values.append(shares.iloc[-1] * prices['Close'].iloc[-1])
            costs.append(cost.iloc[-1])

    # Cash ledger of the portfolio: money spent on buys, fees and taxes minus money
    # received from sales and dividends. Sale proceeds and dividends stay in the
    # portfolio and pay for later buys, so new personal money is only needed when
    # the ledger reaches a new high (assumes no money was ever withdrawn).
    ledger = running_total(-movements.amount, movements.date, calendar)
    personal = ledger.cummax().clip(lower=0.)
    cash = personal - ledger  # uninvested cash sitting in the portfolio

    # first day shown: the day after the first movement, or with a period the last
    # day on or before its start (a period longer than the history shows everything)
    first = 1
    if period:
        first = max(first, calendar.searchsorted(period_start(period), side='right') - 1)
    rebase = first > 1
    day0 = calendar[first]
    if rebase:
        title = f'{title}, since {day0:%Y-%m-%d}'

    benchmark = growth = irr = bench_irr = returns = None
    deposits, gain = personal, profit
    if graph == 'performance':
        returns = period_returns(personal + profit['Close'], personal,
                                 PERFORMANCE_FREQS[frequency], day0 if rebase else None)
    if graph == 'percent':
        # portfolio value = positions + uninvested cash = deposits + profit
        value = personal + profit['Close']
        bench_prices = bench_prices.reindex(calendar).ffill().bfill()
        if rebase:
            # growth over the period: the portfolio value on its first day is the
            # initial deposit, later deposits come on top, earlier profit is ignored
            deposits = (value[day0] + personal - personal[day0])[day0:]
            gain = (profit - profit.loc[day0, 'Close'])[day0:]
            bench_prices = bench_prices[day0:]
        irr = annualized_return(deposits + gain['Close'], deposits)[day0:]
        benchmark = benchmark_profit(deposits, bench_prices)
        bench_irr = annualized_return(deposits + benchmark, deposits)[day0:]
        benchmark = benchmark[day0:]
        # plain price growth since the first portfolio movement or the period start
        growth = (bench_prices / bench_prices.iloc[0] - 1)[day0:] * 100
        deposits, gain = deposits[day0:], gain[day0:]

    profit = profit[day0:]
    realized = realized[day0:]
    unrealized = profit.sub(realized, axis=0)
    ledger = ledger[day0:]
    personal = personal[day0:]
    cash = cash[day0:]

    yaxis_title = f'Profit [{CURRENCY}]'
    if graph == 'percent':
        profit = gain.div(deposits.where(deposits > 0), axis=0) * 100
        benchmark = benchmark / deposits.where(deposits > 0) * 100
        yaxis_title = '%'
    elif graph == 'total':
        # market value of the positions, without the uninvested cash
        profit = profit.add(personal - cash, axis=0)
        yaxis_title = f'Portfolio standing [{CURRENCY}]'

    bins = CANDLE_BINS.get(frequency) if graph in CANDLE_GRAPHS else None
    if bins:
        # one candle per week or month; the lines show the value at each close
        profit, unrealized = bin_candles(profit, bins), bin_candles(unrealized, bins)
        realized, ledger, personal, cash = (bin_closes(s, bins)
                                            for s in (realized, ledger, personal, cash))
        benchmark, growth, irr, bench_irr = (None if s is None else bin_closes(s, bins)
                                             for s in (benchmark, growth, irr, bench_irr))
        title = f'{title}, {frequency}'

    if graph in ('pie', 'rose') and not labels:
        sys.exit(f'{title}: no shares held at the moment, nothing to show in the {graph} chart')
    if graph == 'performance':
        fig = performance_figure(returns, PERFORMANCE_FREQS[frequency], title)
    elif graph == 'rose':
        fig = rose_figure(labels, costs, values, title, order)
    elif graph == 'pie':
        fig = go.Figure(data=[go.Pie(labels=labels, values=values, textinfo='label+percent',
                                     insidetextorientation='radial')])
        fig.update_layout(title=title)
    elif graph == 'personal':
        # Net invested = deposits - uninvested cash: rises with buys, fees and taxes,
        # drops with sale proceeds and dividends. The gap up to the deposits is the cash.
        fig = go.Figure(data=[
            go.Scatter(x=ledger.index, y=ledger, name='Net invested', line_shape='hv'),
            go.Scatter(x=personal.index, y=personal, name='Deposits', line_shape='hv',
                       fill='tonexty', fillcolor='rgba(99, 110, 250, 0.15)'),
        ])
        fig.update_layout(title=title, yaxis_title=f'Personal money [{CURRENCY}]',
                          hovermode='x unified')
    elif graph == 'profit':
        fig = go.Figure(data=[
            go.Candlestick(x=unrealized.index, open=unrealized['Open'], high=unrealized['High'],
                           low=unrealized['Low'], close=unrealized['Close'], name='Unrealized'),
            go.Scatter(x=realized.index, y=realized, name='Realized', line_shape='hv',
                       line=dict(color='rgba(99, 110, 250, 0.9)', width=1.5)),
            go.Scatter(x=profit.index, y=profit['Close'], name='Total',
                       line=dict(color='rgba(255, 161, 90, 0.9)', width=1.5)),
        ])
        fig.update_layout(title=title, yaxis_title=yaxis_title)
    else:
        candlestick = go.Candlestick(x=profit.index, open=profit['Open'], high=profit['High'],
                                     low=profit['Low'], close=profit['Close'],
                                     name=ticker if investment else 'Portfolio')
        fig = go.Figure(data=[candlestick])
        if benchmark is not None:
            fig.add_trace(go.Scatter(x=benchmark.index, y=benchmark,
                                     name=f'{benchmark_symbol} (same deposits)',
                                     line=dict(color='rgba(99, 110, 250, 0.9)', width=1.5)))
        if growth is not None:
            fig.add_trace(go.Scatter(x=growth.index, y=growth,
                                     name=f'{benchmark_symbol} (from {day0 if rebase else start:%Y-%m-%d})',
                                     line=dict(color='rgba(255, 161, 90, 0.9)', width=1.5,
                                               dash='dot')))
        if irr is not None and irr.notna().any():
            fig.add_trace(go.Scatter(x=irr.index, y=irr, name='Annualized return (IRR)',
                                     line=dict(color='rgba(0, 204, 150, 0.9)', width=1.5)))
        if bench_irr is not None and bench_irr.notna().any():
            fig.add_trace(go.Scatter(x=bench_irr.index, y=bench_irr,
                                     name=f'{benchmark_symbol} annualized return (same deposits)',
                                     line=dict(color='rgba(99, 110, 250, 0.9)', width=1.5,
                                               dash='dash')))
        fig.update_layout(title=title, yaxis_title=yaxis_title)
    if bins:
        fig.update_xaxes(hoverformat=BIN_HOVER[bins])
    fig.show()

    return dict(profit=profit, realized=realized, unrealized=unrealized, ledger=ledger,
                personal=personal, cash=cash, benchmark=benchmark, growth=growth,
                irr=irr, bench_irr=bench_irr, returns=returns,
                pie=dict(zip(labels, values)), cost=dict(zip(labels, costs)))


def show_dividends(movements, title, period=None):
    """The dividends graph (no prices needed); returns its table, see dividends_and_fees.
    The transaction fees count as fees only with the include_transaction_fees setting."""
    include = INCLUDE_TRANSACTION_FEES
    # sums start on the first movement, or on the first day of the period
    after = movements.date.min() - pd.Timedelta(days=1)
    if period and period_start(period) > after:
        after = period_start(period)
        title = f'{title}, since {after + pd.Timedelta(days=1):%Y-%m-%d}'
    table = dividends_and_fees(movements, after, today(), include)
    if not table[['dividends', 'fees']].iloc[-1].any():
        omitted = (f' ({transaction_fees_note(table, include)})'
                   if table['transaction_fees'].iloc[-1] else '')
        sys.exit(f'{title}: no dividends or fees{" in this period" if period else ""}'
                 f'{omitted}, nothing to show in the dividends graph')
    print(transaction_fees_note(table, include))
    dividends_figure(table, title, include).show()
    return dict(dividends=table)


USAGE = f"""\
Usage: {{script}} profit|total|personal [{'|'.join(CANDLE_BINS)}] [period] [investment]
       {{script}} percent [{'|'.join(CANDLE_BINS)}] [period] [--benchmark SYMBOL] [investment]
       {{script}} pie [investment]
       {{script}} rose [{'|'.join(ROSE_ORDERS)}] [investment]
       {{script}} performance [{'|'.join(PERFORMANCE_FREQS)}] [period] [investment]
       {{script}} dividends [period] [investment]
       {{script}} help [graph|binning|period|investment|data|settings]"""

HELP_INTRO = f"""\
Portfolio tracker: interactive graphs (opened in the browser) of the portfolio in
{MOVEMENTS_CSV.name}. Prices come from Yahoo Finance.

Currency: {CURRENCY}. All amounts in the CSV must be in this currency, and all graphs
are shown in it; Yahoo prices in other currencies are converted with the daily
exchange rate. The currency, the CSV file and the benchmark are set in
{SETTINGS_FILE.name}: see '{{script}} help settings'.

{{usage}}

Keywords are case-insensitive. Run '{{script}} help <topic>' to see one topic only."""

HELP_TOPICS = {
    'profit': f"""\
profit [daily|weekly|monthly] [period] [investment]
    Profit in {CURRENCY} per day.
    - Unrealized (candlesticks): value of the shares held minus what they cost
      (purchase price + fees).
    - Realized (step line): profit/loss of sales + dividends - fees and taxes.
    - Total (line): unrealized + realized.""",
    'percent': f"""\
percent [daily|weekly|monthly] [period] [--benchmark SYMBOL] [investment]
    Profit in % of your deposits, compared with a benchmark: by default {BENCHMARK},
    the benchmark setting in {SETTINGS_FILE.name}.
    - Portfolio (candlesticks): total profit / deposits.
    - <benchmark> (same deposits): the profit in % had every deposit been invested
      in the benchmark on the same day (no fees, no sales).
    - <benchmark> (from <date>): the plain price growth of the benchmark.
    - Annualized return (IRR): the money-weighted yearly return of the portfolio,
      dividends included (like Yahoo's 'Annualised Gain'), and the same for the
      benchmark with the same deposits. Shown from one year after the first deposit.
    With a period, this shows the growth over that period: the portfolio value on
    its first day counts as the initial deposit, later deposits come on top, and
    the profit made before is ignored. The benchmark lines start on the same day.
    --benchmark SYMBOL (or -b SYMBOL) compares with another Yahoo Finance symbol,
    e.g. -b EUNL.DE (MSCI World), -b CSNDX.SW (Nasdaq 100), -b ^GDAXI (DAX).
    Its prices are converted to {CURRENCY}. Only dividends included in the price count,
    so prefer an accumulating ETF or a total return index: a plain price index
    such as ^GSPC leaves the dividends out and looks worse than it is. If the
    symbol has no prices yet on the first deposit, the earlier deposits are
    invested at its first price (a note is printed).""",
    'total': f"""\
total [daily|weekly|monthly] [period] [investment]
    Market value of the positions held, in {CURRENCY} per day (candlesticks). Uninvested
    cash (sale proceeds and dividends not yet reinvested) is not included.""",
    'personal': """\
personal [daily|weekly|monthly] [period] [investment]
    Your own money over time.
    - Deposits: money you put in. A deposit is counted only when the portfolio
      needs new money, i.e. when buys, fees and taxes exceed all earlier deposits
      plus the sale proceeds and dividends received so far.
    - Net invested: deposits minus the uninvested cash. It rises with buys, fees
      and taxes and drops with sale proceeds and dividends. The shaded gap up to
      the deposits is the cash sitting in the portfolio.""",
    'pie': """\
pie [investment]
    Current holdings, by market value today. Takes no period.""",
    'rose': f"""\
rose [{'|'.join(ROSE_ORDERS)}] [investment]
    Current holdings as a rose chart, one sector per position. Takes no period.
    - Angle: money invested in the shares held (purchase price + fees).
    - Area: their current value. So the radius is sqrt(value / invested): sectors
      reaching beyond the dashed break-even circle gained, shorter ones lost. The
      grid circles are labelled with the return they stand for.
    - Order, clockwise from the top (the keyword comes right after 'rose'):
        (none)    alternate between the largest and the smallest amount invested
        invested  by amount invested (angle), largest first
        total     by current value (area), largest first
        growth    by return (radius), largest first""",
    'performance': f"""\
performance [{'|'.join(PERFORMANCE_FREQS)}] [period] [investment]
    Gain or loss in % per month, quarter (default) or year: green bars for gains,
    red bars for losses. Hovering over a bar shows the closes it runs between.
    - It is the time-weighted return: each day's growth of the portfolio value
      (positions + cash) with that day's deposits taken out, multiplied over the
      period. So it does not depend on when or how much money you deposited.
    - The first bar starts with the first purchase and the last one runs up to
      today, so both can cover only part of their period.
    - With a period, the bars start on its first day.
    - The values are written on the bars when there are at most 24 of them;
      otherwise hover to see them.""",
    'dividends': f"""\
dividends [period] [investment]   (also: dividents)
    Cumulative dividends received and fees paid over time, in {CURRENCY}. Needs
    no prices, so nothing is downloaded from Yahoo Finance.
    - Dividends received (green): the dividend rows as booked, i.e. after
      withholding tax.
    - Fees paid (red): the fee rows. The transaction fees of buys and sells
      (fee_{CURRENCY.lower()} column) are added only with
          include_transaction_fees = true
      in {SETTINGS_FILE.name}; the default false omits them. The legend and the
      title say which applies, and the title gives the amount of the
      transaction fees either way. When they are included, a dotted line shows
      them on their own.
    - Net (dashed): dividends - fees.
    - Taxes are not counted.
    The totals are in the title. The lines start at 0 on the first movement or,
    with a period, on its first day, and run up to today.""",
    'binning': """\
daily|weekly|monthly (profit, percent, total, personal)
    One candle per day (default), week or month. A weekly or monthly candle opens
    at the first open of the week/month, closes at its last close and spans the
    highest high and the lowest low in between; it is dated on the Monday or the
    first of the month. The lines (realized, total, deposits, benchmark, IRR)
    show the value at each close. The current week or month runs up to today.
    It may stand anywhere after the graph, e.g. '{script} profit weekly 2yr'.""",
    'period': """\
period (profit, percent, total, personal, performance, dividends)
    Start the graph that long ago: a number followed by a unit, or ytd.
        d   days      5d
        wk  weeks     2wk
        mo  months    1mo, 3mo, 6mo
        yr  years     1yr, 5yr  (also 1y)
        ytd since the last close of the previous year
    It may stand anywhere after the graph. A period longer than the portfolio's
    history shows everything. profit, total and personal show the same values,
    only for a shorter time; for percent see '{script} help percent'.""",
    'investment': """\
investment (all graphs)
    Restrict everything to one position, as if it were the only investment of the
    portfolio: its own deposits, cash, profit and benchmark comparison.
    It matches, ignoring case, spaces and punctuation:
    1. the ticker or the Yahoo symbol exactly (e.g. nvda, sp500), otherwise
    2. a part of the name in the CSV 'name' column (e.g. nvidia, netflix).
    If it matches several investments or none, the matches or the closest names
    are listed.""",
    'data': f"""\
data
    All movements are read from {MOVEMENTS_CSV.name}, one row per movement.
    New trades go in as new rows. Any spreadsheet app (Numbers, Excel) can
    edit it: the separator, the decimal mark and the date format do not matter.
    All amounts must be in {CURRENCY}, the currency set in {SETTINGS_FILE.name}:
    record what your broker booked in {CURRENCY} (also for shares quoted in another
    currency). The suffix of the money columns (_{CURRENCY.lower()}) is optional; if
    present it must match the currency setting, otherwise the file is refused.
    Columns:
        date              YYYY-MM-DD (or DD.MM.YYYY, DD/MM/YY, ...)
        type              buy, sell, dividend, fee or tax
        ticker            short name of the position
        name              full name (used to select the investment)
        symbol            Yahoo Finance symbol; empty if Yahoo has no data (e.g.
                          delisted), then prices are interpolated between trades
        shares            number of shares (buy/sell), split-adjusted like Yahoo
        price_{CURRENCY.lower()}         price per share (buy; optional for sell)
        fee_{CURRENCY.lower()}           transaction fee (buy) or the amount of a fee/tax row
        amount_{CURRENCY.lower()}        cash flow: negative = money out (buy incl. fee, fee,
                          tax), positive = money in (sale proceeds, dividend)
        realized_pnl_{CURRENCY.lower()}  realized profit/loss of a sell
        note              free text""",
}

HELP_TOPICS['settings'] = f"""\
settings
    User settings are read from {SETTINGS_FILE}
    ({'found' if SETTINGS_FILE.exists() else 'not found, so all defaults apply'}).
    It is a TOML file: one 'key = value' per line, text in quotes, '#' starts a
    comment. A setting left out keeps its default.
        currency         portfolio currency (ISO code, e.g. EUR, USD, GBP, CAD,
                         JPY, CNY). All CSV amounts must be in it; all graphs
                         are shown in it. Default: {DEFAULT_SETTINGS['currency']}
        movements_csv    the movements CSV; a relative path is relative to the
                         settings file, ~ is your home folder.
                         Default: {DEFAULT_SETTINGS['movements_csv']}
        benchmark        Yahoo symbol the percent graph is compared with;
                         -b SYMBOL overrides it for one run.
                         Default: {DEFAULT_SETTINGS['benchmark']}
        units_per_quote  table of Yahoo symbols quoted per a different unit than
                         the one held, e.g. gold per troy ounce held in grams:
                             [units_per_quote]
                             "GC=F" = 31.1035
                         (a table: it must come after all other settings)
        include_transaction_fees
                         dividends graph: true counts the transaction fees of
                         buys and sells (fee_{CURRENCY.lower()} column) as fees paid;
                         false omits them, so only the fee rows count.
                         Default: {str(DEFAULT_SETTINGS['include_transaction_fees']).lower()}
    In use now:
        currency         {CURRENCY}
        movements_csv    {MOVEMENTS_CSV}
        benchmark        {BENCHMARK}
        units_per_quote  {', '.join(f'{k} = {v}' for k, v in UNITS_PER_QUOTE.items()) or '(none)'}
        include_transaction_fees  {str(INCLUDE_TRANSACTION_FEES).lower()}"""

HELP_EXAMPLES = """\
Examples
    {script} profit                   profit since the first purchase
    {script} profit weekly 2yr        weekly candles over the last two years
    {script} percent 1yr              growth over the last year vs. the benchmark
    {script} total monthly            one candle per month since the first purchase
    {script} percent -b EUNL.DE       compared with an MSCI World ETF
    {script} total ytd nvda           value of the NVIDIA position this year
    {script} rose growth              holdings, best return first
    {script} performance              gain/loss per quarter
    {script} performance monthly 2yr  gain/loss per month over the last two years
    {script} performance yearly sp500 gain/loss per year of the S&P 500 position
    {script} dividends                dividends and fees since the first purchase
    {script} dividents ytd            the same, this year only"""


def help_text(topic=None):
    """Full help, or the help of one graph or topic."""
    script = Path(sys.argv[0]).name
    if topic in HELP_TOPICS:
        return HELP_TOPICS[topic].format(script=script)
    sections = [HELP_INTRO.format(usage=USAGE.format(script=script), script=script),
                'Graphs', *(HELP_TOPICS[g] for g in GRAPHS),
                'Options', *(HELP_TOPICS[t] for t in ('binning', 'period', 'investment')),
                HELP_TOPICS['data'], HELP_TOPICS['settings'], HELP_EXAMPLES]
    return '\n\n'.join(sections).format(script=script)


def parse_args(args):
    """Command line arguments (without the script name) -> keyword arguments of main.
    Prints the help and exits for 'help [topic]'; exits with the usage if the
    arguments are invalid."""
    args = list(args)
    if args and args[0].lower() in ('help', '-h', '--help'):
        topic = args[1].lower() if len(args) > 1 else None
        topic = GRAPH_ALIASES.get(topic, topic)
        if topic and topic not in HELP_TOPICS or len(args) > 2:
            sys.exit(f'Unknown help topic {" ".join(args[1:])!r}. '
                     f'Topics: {", ".join(HELP_TOPICS)}')
        print(help_text(topic))
        sys.exit()
    graph = args.pop(0).lower() if args else None
    graph = GRAPH_ALIASES.get(graph, graph)
    benchmark, invalid = BENCHMARK, False
    for i, arg in enumerate(args):
        # --benchmark SYMBOL or --benchmark=SYMBOL (same for -b)
        option, equals, value = arg.partition('=')
        if option.lower() in BENCHMARK_OPTIONS:
            if not equals:
                value = args[i + 1] if i + 1 < len(args) else ''
            del args[i:i + (1 if equals else 2)]
            benchmark = value.upper()
            invalid = graph != 'percent' or not value
            break
    period = next((a.lower() for a in args if PERIOD.fullmatch(a.lower())), None)
    if period:
        args = [a for a in args if a.lower() != period]
    # performance bar interval or candle binning
    keywords = PERFORMANCE_FREQS if graph == 'performance' \
        else CANDLE_BINS if graph in CANDLE_GRAPHS else {}
    frequency = next((a.lower() for a in args if a.lower() in keywords), None)
    if frequency:
        args = [a for a in args if a.lower() != frequency]
    order = args.pop(0).lower() if graph == 'rose' and args and args[0].lower() in ROSE_ORDERS \
        else None
    investment = args.pop(0) if args else None
    if graph not in GRAPHS or args or invalid or (period and graph in ('pie', 'rose')):
        script = Path(sys.argv[0]).name
        sys.exit(USAGE.format(script=script)
                 + '\nperiod: e.g. 5d, 2wk, 1mo, 3mo, 6mo, 1yr, 5yr, ytd'
                 + f'\n{"|".join(CANDLE_BINS)}: candle binning (profit, percent, total, '
                   f'personal; default daily)'
                 + f'\n--benchmark/-b SYMBOL: Yahoo Finance symbol (percent only, '
                   f'default {BENCHMARK})'
                 + f"\nRun '{script} help' for a description of the graphs and options.")
    return dict(graph=graph, investment=investment, order=order, period=period,
                frequency=frequency, benchmark_symbol=benchmark)


def cli(argv=None):
    """Run the tracker with command line arguments (default: sys.argv[1:])."""
    return main(**parse_args(sys.argv[1:] if argv is None else argv))


if __name__ == '__main__':
    cli()

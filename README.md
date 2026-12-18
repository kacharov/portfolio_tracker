# Portfolio Tracker

[![tests](https://github.com/kacharov/portfolio_tracker/actions/workflows/tests.yml/badge.svg)](https://github.com/kacharov/portfolio_tracker/actions/workflows/tests.yml)

Interactive graphs of a stock portfolio, built from a plain CSV file of your buys,
sells, dividends, fees and taxes. Daily prices come from Yahoo Finance; the graphs
open in the browser (Plotly), so you can zoom, pan and hover.

- **Profit** per day as candlesticks, split into unrealized and realized profit
- **Return in %** compared with a benchmark that gets the same deposits on the same
  days, plus the annualized money-weighted return (IRR) of both
- **Performance** bars per month, quarter or year (time-weighted return)
- **Dividends and fees** received and paid over time (cumulative)
- **Portfolio value**, **deposits and cash**, a **pie** and a **rose chart** of the
  current holdings
- Any time span (`1yr`, `6mo`, `ytd`, ...), daily/weekly/monthly candles, and a
  single position on its own (`nvda`, `gold`, ...)
- **One portfolio currency** of your choice (EUR, USD, GBP, CAD, JPY, CNY, ...); prices
  quoted in other currencies (also in pence) are converted with the daily exchange rate
- Positions without Yahoo data (e.g. delisted stocks) are interpolated between
  your trade prices
- The CSV may be edited in any spreadsheet app (Numbers, Excel, LibreOffice): commas
  or semicolons, decimal points or commas, any common date format

## Installation

Requires Python 3.11 or newer.

```bash
git clone https://github.com/kacharov/portfolio_tracker.git
cd portfolio_tracker
pip install -r requirements.txt
```

## Quick start with the example portfolio

The repository contains an example portfolio, [example_movements.csv](example_movements.csv):
about five years of trades in US, European, Japanese and British stocks, an ETF, gold
held in grams, a delisted stock (Twitter), dividends, a fee and a tax. To see it, set
in [portfolio_settings.toml](portfolio_settings.toml)

```toml
movements_csv = "example_movements.csv"
```

and run, for example:

```bash
python portfolio_tracker.py profit
python portfolio_tracker.py percent 2yr
python portfolio_tracker.py performance yearly
python portfolio_tracker.py rose growth
python portfolio_tracker.py help
```

## Your own portfolio

Create `portfolio_movements.csv` next to the script (the default of
`movements_csv`), e.g. by copying the example and replacing its rows. This file is
listed in [.gitignore](.gitignore), so your data stays out of git.

One row per movement:

| column | meaning |
|---|---|
| `date` | `YYYY-MM-DD`, or `DD.MM.YYYY`, `DD/MM/YY`, ... |
| `type` | `buy`, `sell`, `dividend`, `fee` or `tax` |
| `ticker` | short name of the position |
| `name` | full name, used to select a position on the command line |
| `symbol` | Yahoo Finance symbol; empty if Yahoo has no data (prices are then interpolated between your trades) |
| `shares` | number of shares (buy/sell), split-adjusted like Yahoo |
| `price_eur` | price per share (buy; optional for a sell) |
| `fee_eur` | transaction fee of a buy (a sell's fee is already in its amount), or the amount of a fee/tax row |
| `amount_eur` | cash flow: negative = money out (buy incl. fee, fee, tax), positive = money in (sale proceeds, dividend) |
| `realized_pnl_eur` | realized profit/loss of a sell: proceeds minus the cost of the shares sold |
| `note` | free text |

Only `date`, `type`, `ticker`, `shares` and `amount` are required. All amounts are in
the portfolio currency: enter what your broker booked, also for shares quoted in
another currency. The suffix of the money columns (`_eur`) is optional; if present it
must match the currency setting (e.g. `amount_gbp` for GBP), so a file in another
currency is not read by mistake.

## Settings

[portfolio_settings.toml](portfolio_settings.toml), next to the script:

| setting | default | meaning |
|---|---|---|
| `currency` | `"EUR"` | portfolio currency: the CSV amounts are in it, all graphs are shown in it |
| `movements_csv` | `"portfolio_movements.csv"` | the movements CSV; relative to the settings file, `~` for the home folder |
| `benchmark` | `"VUAA.MI"` | Yahoo symbol the `percent` graph is compared with (an accumulating S&P 500 ETF) |
| `include_transaction_fees` | `false` | `dividends` graph: `true` adds the transaction fees of buys and sells to the fees paid; `false` omits them, so only the `fee` rows count |
| `[units_per_quote]` | `"GC=F" = 31.1035` | symbols quoted per a different unit than the one held, e.g. gold quoted per troy ounce but held in grams; a table, so it must stay at the end of the file |

A setting left out keeps its default. `python portfolio_tracker.py help settings` shows
the values in use.

## Usage

```
portfolio_tracker.py profit|total|personal [daily|weekly|monthly] [period] [investment]
portfolio_tracker.py percent [daily|weekly|monthly] [period] [--benchmark SYMBOL] [investment]
portfolio_tracker.py pie [investment]
portfolio_tracker.py rose [invested|total|growth] [investment]
portfolio_tracker.py performance [monthly|quarterly|yearly] [period] [investment]
portfolio_tracker.py dividends [period] [investment]
portfolio_tracker.py help [topic]
```

| graph | shows |
|---|---|
| `profit` | unrealized profit (candlesticks), realized profit (sales, dividends, fees, taxes) and their total |
| `percent` | profit in % of your deposits, the benchmark with the same deposits, its plain price growth, and the annualized returns (IRR) |
| `total` | market value of the positions held |
| `personal` | your deposits and the net invested money; the gap is uninvested cash |
| `pie` | current holdings by value |
| `rose` | current holdings: angle = money invested, area = current value, so sectors beyond the dashed circle gained |
| `performance` | time-weighted gain or loss per month, quarter or year |
| `dividends` | cumulative dividends received, fees paid and the net; transaction fees of buys and sells count only with `include_transaction_fees = true`, taxes never; needs no Yahoo data |

Examples:

```bash
python portfolio_tracker.py profit weekly 2yr        # weekly candles over the last two years
python portfolio_tracker.py percent 1yr              # growth over the last year vs. the benchmark
python portfolio_tracker.py percent -b EUNL.DE       # compared with an MSCI World ETF
python portfolio_tracker.py total ytd nvda           # value of the NVIDIA position this year
python portfolio_tracker.py performance monthly 2yr  # gain/loss per month over two years
python portfolio_tracker.py dividends ytd            # dividends and fees this year
```

`python portfolio_tracker.py help <topic>` explains each graph and option in detail.

### How the numbers are computed

- **Deposits**: sale proceeds and dividends stay in the portfolio as cash and pay
  for later buys, so new money counts as a deposit only when the purchases exceed
  everything deposited and received so far (withdrawals are not modelled).
- **Profit** = value of the shares held − their cost (purchase price + fees) +
  realized profit of sales + dividends − fees and taxes.
- **Percent** = profit / deposits. With a period, the portfolio value on its first
  day counts as the initial deposit.
- **Annualized return**: money-weighted (IRR), like Yahoo's "Annualised Gain";
  shown from one year after the first deposit.
- **Performance**: time-weighted, so the timing and size of deposits do not matter.

## Tests

```bash
pip install -r requirements-dev.txt
python -m pytest                                                  # all tests, offline
python -m pytest --cov=portfolio_tracker --cov-report=term-missing  # with coverage
```

The tests use small CSV files in [tests/data](tests/data) and synthetic prices
instead of Yahoo Finance, so they run offline in about a second.

## License

[MIT](LICENSE)

"""Command line: argument parsing, help and running the script."""

import re
import subprocess
import sys
from pathlib import Path

import pytest

import portfolio_tracker as pt

SCRIPT = Path(pt.__file__)


def parsed(*args, **expected):
    defaults = dict(investment=None, order=None, period=None, frequency=None,
                    benchmark_symbol='VUAA.MI')
    return {**defaults, **expected}


@pytest.mark.parametrize('args, expected', [
    (['profit'], parsed(graph='profit')),
    (['PROFIT', 'Weekly', '2YR', 'NVDA'],
     parsed(graph='profit', frequency='weekly', period='2yr', investment='NVDA')),
    (['total', 'nvda', 'ytd'], parsed(graph='total', period='ytd', investment='nvda')),
    (['personal', 'monthly'], parsed(graph='personal', frequency='monthly')),
    (['percent', '-b', 'eunl.de'], parsed(graph='percent', benchmark_symbol='EUNL.DE')),
    (['percent', '1yr', '--benchmark=^gdaxi', 'sp500'],
     parsed(graph='percent', period='1yr', benchmark_symbol='^GDAXI', investment='sp500')),
    (['percent', '--Benchmark', 'X', 'daily'],
     parsed(graph='percent', frequency='daily', benchmark_symbol='X')),
    (['pie'], parsed(graph='pie')),
    (['pie', 'nvda'], parsed(graph='pie', investment='nvda')),
    (['rose'], parsed(graph='rose')),
    (['rose', 'Growth', 'nvda'], parsed(graph='rose', order='growth', investment='nvda')),
    (['rose', 'nvda'], parsed(graph='rose', investment='nvda')),
    (['performance'], parsed(graph='performance')),
    (['performance', 'yearly', '5yr', 'sp500'],
     parsed(graph='performance', frequency='yearly', period='5yr', investment='sp500')),
    (['dividends'], parsed(graph='dividends')),
    (['Dividends', 'ytd', 'nvda'], parsed(graph='dividends', period='ytd', investment='nvda')),
    (['dividents'], parsed(graph='dividends')),            # other spelling
    (['DIVIDENTS', '1yr'], parsed(graph='dividends', period='1yr')),
])
def test_parse_args(args, expected):
    assert pt.parse_args(args) == expected


def test_parse_args_does_not_change_its_input():
    args = ['percent', '-b', 'X']
    pt.parse_args(args)
    assert args == ['percent', '-b', 'X']


def test_default_benchmark_is_the_setting(monkeypatch):
    monkeypatch.setattr(pt, 'BENCHMARK', 'EUNL.DE')
    assert pt.parse_args(['percent'])['benchmark_symbol'] == 'EUNL.DE'


@pytest.mark.parametrize('args', [
    [],
    ['bogus'],
    ['profit', 'nvda', 'extra'],
    ['profit', '-b', 'X'],            # benchmark only for percent
    ['percent', '-b'],                # benchmark without a symbol
    ['percent', '--benchmark='],
    ['pie', '1yr'],                   # no period for pie and rose
    ['rose', '1yr'],
    ['pie', 'weekly', 'nvda'],        # no binning for pie
    ['performance', 'weekly', 'nvda'],
    ['dividends', 'monthly', 'nvda'], # no binning: a cumulative graph
    ['dividends', '-b', 'X'],
])
def test_invalid_arguments_print_the_usage(args):
    with pytest.raises(SystemExit) as error:
        pt.parse_args(args)
    message = str(error.value)
    assert message.startswith('Usage: ') and 'help' in message


@pytest.mark.parametrize('args', [['help'], ['-h'], ['--help'], ['HELP']])
def test_help(args, capsys):
    with pytest.raises(SystemExit) as error:
        pt.parse_args(args)
    assert error.value.code is None
    out = capsys.readouterr().out
    assert 'Usage:' in out and 'Examples' in out


@pytest.mark.parametrize('topic', list(pt.HELP_TOPICS))
def test_help_topic(topic, capsys):
    with pytest.raises(SystemExit):
        pt.parse_args(['help', topic.upper()])
    assert capsys.readouterr().out.strip() == pt.help_text(topic).strip()


def test_help_topic_in_the_other_spelling(capsys):
    with pytest.raises(SystemExit):
        pt.parse_args(['help', 'dividents'])
    assert capsys.readouterr().out.strip() == pt.help_text('dividends').strip()


def test_help_lists_every_graph():
    full = pt.help_text()
    usage = pt.USAGE.format(script='x')
    for graph in pt.GRAPHS:
        assert graph in pt.HELP_TOPICS and graph in usage
    assert 'dividends [period] [investment]' in full


@pytest.mark.parametrize('args', [['help', 'nope'], ['help', 'profit', 'percent']])
def test_unknown_help_topic(args):
    with pytest.raises(SystemExit, match='Unknown help topic'):
        pt.parse_args(args)


def test_help_texts_are_complete():
    full = pt.help_text()
    for topic in pt.HELP_TOPICS:
        assert pt.help_text(topic) in full
    # no unfilled placeholders, the script name is filled in
    assert not re.search(r'\{\w*\}', full)
    assert f'{Path(sys.argv[0]).name} profit' in full


def test_help_names_the_currency_and_the_settings():
    # the help is written when the module is imported, from the user's settings
    full = pt.help_text()
    assert f'Currency: {pt.SETTINGS["currency"]}.' in full
    assert pt.SETTINGS_FILE.name in full
    settings = pt.help_text('settings')
    assert str(pt.SETTINGS_FILE) in settings and 'In use now:' in settings


def test_cli_runs_main_with_the_arguments(monkeypatch):
    calls = []
    monkeypatch.setattr(pt, 'main', lambda **kwargs: calls.append(kwargs))
    pt.cli(['rose', 'total'])
    assert calls == [parsed(graph='rose', order='total')]


def run_script(*args):
    return subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True,
                          text=True, cwd=SCRIPT.parent, timeout=60)


def test_script_help():
    result = run_script('help', 'period')
    assert result.returncode == 0
    assert result.stdout.startswith(
        'period (profit, percent, total, personal, performance, dividends)')


def test_script_invalid_arguments():
    result = run_script('bogus')
    assert result.returncode == 1
    assert result.stderr.startswith('Usage: portfolio_tracker.py')

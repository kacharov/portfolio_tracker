"""load_settings: the user settings in portfolio_settings.toml."""

from pathlib import Path

import pytest

import portfolio_tracker as pt
from conftest import write

DEFAULT_UNITS = {'GC=F': 31.1035}


def load(tmp_path, text):
    return pt.load_settings(write(tmp_path / 'settings.toml', text))


def test_missing_file_gives_the_defaults(tmp_path):
    settings = pt.load_settings(tmp_path / 'missing.toml')
    assert settings == {'currency': 'EUR',
                        'movements_csv': tmp_path / 'portfolio_movements.csv',
                        'benchmark': 'VUAA.MI', 'units_per_quote': DEFAULT_UNITS,
                        'include_transaction_fees': False}


def test_empty_file_gives_the_defaults(tmp_path):
    assert load(tmp_path, '# nothing set\n') == pt.load_settings(tmp_path / 'missing.toml')


def test_all_settings(tmp_path):
    settings = load(tmp_path, 'currency = "GBP"\n'
                              'movements_csv = "trades.csv"\n'
                              'benchmark = "EUNL.DE"\n'
                              'include_transaction_fees = true\n'
                              '[units_per_quote]\n"SI=F" = 31.1035\n"X" = 2\n')
    assert settings == {'currency': 'GBP', 'movements_csv': tmp_path / 'trades.csv',
                        'benchmark': 'EUNL.DE',
                        'units_per_quote': {'SI=F': 31.1035, 'X': 2},
                        'include_transaction_fees': True}


def test_settings_left_out_keep_their_default(tmp_path):
    settings = load(tmp_path, 'currency = "USD"\n')
    assert settings['currency'] == 'USD'
    assert settings['benchmark'] == 'VUAA.MI'
    assert settings['units_per_quote'] == DEFAULT_UNITS
    assert settings['include_transaction_fees'] is False


def test_codes_are_case_insensitive(tmp_path):
    settings = load(tmp_path, 'currency = " gbp "\nbenchmark = "eunl.de"\n')
    assert (settings['currency'], settings['benchmark']) == ('GBP', 'EUNL.DE')


def test_csv_path_relative_to_the_settings_file(tmp_path):
    settings = load(tmp_path, 'movements_csv = "data/m.csv"\n')
    assert settings['movements_csv'] == tmp_path / 'data' / 'm.csv'


def test_csv_path_absolute(tmp_path):
    other = tmp_path / 'elsewhere' / 'm.csv'
    settings = load(tmp_path, f'movements_csv = "{other.as_posix()}"\n')
    assert settings['movements_csv'] == other


def test_csv_path_in_home_folder(tmp_path):
    settings = load(tmp_path, 'movements_csv = "~/m.csv"\n')
    assert settings['movements_csv'] == Path.home() / 'm.csv'


def test_defaults_are_not_changed(tmp_path):
    load(tmp_path, '[units_per_quote]\n"X" = 2\n')
    assert pt.DEFAULT_SETTINGS['units_per_quote'] == DEFAULT_UNITS


def test_unknown_setting_suggests_the_closest(tmp_path):
    with pytest.raises(SystemExit) as error:
        load(tmp_path, 'curency = "GBP"\ncolour = "red"\n')
    message = str(error.value)
    assert "unknown setting(s) 'curency' (did you mean 'currency'?), 'colour'" in message
    assert ('known: currency, movements_csv, benchmark, units_per_quote, '
            'include_transaction_fees') in message


def test_invalid_toml_names_the_line(tmp_path):
    with pytest.raises(SystemExit, match=r'settings.toml: .*line 2.*Text values need quotes'):
        load(tmp_path, '# currency\ncurrency = GBP\n')


@pytest.mark.parametrize('text, message', [
    ('currency = 5', 'invalid currency 5; it must be a text in quotes'),
    ('currency = ""', "invalid currency ''; it must be a text in quotes"),
    ('currency = "EURO"', "invalid currency 'EURO'; it must be a three-letter currency code"),
    ('currency = "E1R"', 'three-letter currency code'),
    ('benchmark = 1', 'invalid benchmark 1; it must be a text in quotes'),
    ('movements_csv = ["a.csv"]', 'invalid movements_csv'),
    ('units_per_quote = 3', 'invalid units_per_quote 3; it must be a table'),
    ('[units_per_quote]\n"X" = "2"', 'invalid units_per_quote'),
    ('[units_per_quote]\n"X" = 0', 'invalid units_per_quote'),
    ('[units_per_quote]\n"X" = -1.5', 'invalid units_per_quote'),
    ('[units_per_quote]\n"X" = true', 'invalid units_per_quote'),
    ('include_transaction_fees = "true"', "invalid include_transaction_fees 'true'; it must "
                                          'be true or false (lower case, without quotes)'),
    ('include_transaction_fees = 1', 'invalid include_transaction_fees 1'),
])
def test_invalid_values(tmp_path, text, message):
    with pytest.raises(SystemExit) as error:
        load(tmp_path, text + '\n')
    assert message in str(error.value)


@pytest.mark.parametrize('value, result', [('true', True), ('false', False)])
def test_include_transaction_fees(tmp_path, value, result):
    settings = load(tmp_path, f'include_transaction_fees = {value}\n')
    assert settings['include_transaction_fees'] is result


def test_python_style_booleans_get_a_hint(tmp_path):
    with pytest.raises(SystemExit, match='true and false are written in lower case'):
        load(tmp_path, 'include_transaction_fees = False\n')


def test_setting_below_the_units_table_is_named(tmp_path):
    with pytest.raises(SystemExit) as error:
        load(tmp_path, '[units_per_quote]\n"GC=F" = 31.1035\ninclude_transaction_fees = true\n')
    message = str(error.value)
    assert 'include_transaction_fees is written below [units_per_quote]' in message
    assert 'Move it above the [units_per_quote] line' in message


def test_the_shipped_settings_file_is_valid():
    settings = pt.load_settings(pt.SETTINGS_FILE)
    assert set(settings) == set(pt.DEFAULT_SETTINGS)
    # shipped with the default: transaction fees omitted
    assert settings['include_transaction_fees'] is False


@pytest.mark.parametrize('value, result', [
    (1, True), (1.5, True), (True, False), ('1', False), (None, False)])
def test_is_number(value, result):
    assert pt.is_number(value) is result

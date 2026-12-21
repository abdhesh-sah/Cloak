import re

import pytest

import cloak
from cloak import cli


def test_version_looks_like_a_version():
    assert re.fullmatch(r"\d+\.\d+\.\d+", cloak.__version__)


def test_cli_prints_the_version(capsys):
    with pytest.raises(SystemExit) as stop:
        cli.main(["--version"])
    assert stop.value.code == 0
    assert capsys.readouterr().out.strip() == f"cloak {cloak.__version__}"

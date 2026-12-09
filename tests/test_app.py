import pytest

from grifo import __version__
from grifo.app import main


def test_version(capsys):
    with pytest.raises(SystemExit) as exc:
        main(["--version"])
    assert exc.value.code == 0
    assert capsys.readouterr().out.strip() == f"grifo {__version__}"


def test_main_without_args_returns_zero():
    assert main([]) == 0

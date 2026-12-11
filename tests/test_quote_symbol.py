"""Quote lookups use the stored Yahoo identifier, as the price job does.

Example: BBD.B is looked up as BBD-B.TO.
"""

from types import SimpleNamespace

from app.api.routers.instruments import quote_symbol


class _Result:
    def __init__(self, value):
        self._value = value

    def scalar(self):
        return self._value


class _Session:
    def __init__(self, value):
        self.value = value
        self.params = None

    def execute(self, stmt, params):
        self.params = params
        return _Result(self.value)


def test_uses_stored_yahoo_identifier():
    inst = SimpleNamespace(id=3, display_symbol="BBD.B")
    session = _Session("BBD-B.TO")
    assert quote_symbol(session, inst) == "BBD-B.TO"
    assert session.params == {"i": 3}


def test_falls_back_to_display_symbol_without_identifier():
    inst = SimpleNamespace(id=7, display_symbol="AAPL")
    assert quote_symbol(_Session(None), inst) == "AAPL"

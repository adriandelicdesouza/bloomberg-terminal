import importlib


def test_package_imports():
    module = importlib.import_module("nd_geometry")
    assert module.__version__ == "0.0.0"

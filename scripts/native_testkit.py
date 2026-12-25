"""First-party offline test kit built only on Python's standard library."""
from __future__ import annotations

import contextlib
import io
import os
import re
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable


class SkipTest(Exception):
    """Raised when a native test is explicitly not applicable."""


class Raises:
    def __init__(self, expected: type[BaseException], match: str | None = None):
        self.expected = expected
        self.match = re.compile(match) if match else None
        self.value: BaseException | None = None

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        if exc is None:
            raise AssertionError(f"{self.expected.__name__} was not raised")
        if not issubclass(exc_type, self.expected):
            return False
        self.value = exc
        if self.match and not self.match.search(str(exc)):
            raise AssertionError(f"exception text did not match {self.match.pattern!r}: {exc}")
        return True


class MonkeyPatch:
    def __init__(self):
        self._undo: list[Callable[[], None]] = []

    def setattr(self, target, name, value, raising=True):
        exists = hasattr(target, name)
        if raising and not exists:
            raise AttributeError(name)
        old = getattr(target, name, None)
        setattr(target, name, value)
        self._undo.append(lambda: setattr(target, name, old) if exists else delattr(target, name))

    def setitem(self, mapping, name, value):
        existed = name in mapping
        old = mapping.get(name)
        mapping[name] = value
        self._undo.append(lambda: mapping.__setitem__(name, old) if existed else mapping.pop(name, None))

    def delitem(self, mapping, name, raising=True):
        if name not in mapping:
            if raising:
                raise KeyError(name)
            return
        old = mapping.pop(name)
        self._undo.append(lambda: mapping.__setitem__(name, old))

    def setenv(self, name, value):
        self.setitem(os.environ, name, str(value))

    def delenv(self, name, raising=True):
        self.delitem(os.environ, name, raising=raising)

    def syspath_prepend(self, value):
        sys.path.insert(0, str(value))
        self._undo.append(lambda: sys.path.remove(str(value)) if str(value) in sys.path else None)

    def chdir(self, value):
        old = Path.cwd()
        os.chdir(value)
        self._undo.append(lambda: os.chdir(old))

    def undo(self):
        for callback in reversed(self._undo):
            callback()
        self._undo.clear()


class TempPathFactory:
    def __init__(self):
        self._temps: list[tempfile.TemporaryDirectory] = []

    def mktemp(self, basename: str, numbered=True) -> Path:
        prefix = basename + "-"
        temp = tempfile.TemporaryDirectory(prefix=prefix)
        self._temps.append(temp)
        return Path(temp.name)

    def getbasetemp(self) -> Path:
        return self.mktemp("native-test")

    def cleanup(self):
        for temp in reversed(self._temps):
            temp.cleanup()
        self._temps.clear()


class Capture:
    def __init__(self):
        self.stdout = io.StringIO()
        self.stderr = io.StringIO()

    def readouterr(self):
        result = SimpleNamespace(out=self.stdout.getvalue(), err=self.stderr.getvalue())
        self.stdout.seek(0); self.stdout.truncate(0)
        self.stderr.seek(0); self.stderr.truncate(0)
        return result


class Request:
    def __init__(self, param=None):
        self.param = param


class Mark:
    def asyncio(self, function):
        function.__native_async__ = True
        return function

    def parametrize(self, argnames, argvalues, **kwargs):
        names = tuple(part.strip() for part in argnames.split(",")) if isinstance(argnames, str) else tuple(argnames)
        def decorate(function):
            existing = list(getattr(function, "__native_parametrize__", []))
            existing.append((names, list(argvalues)))
            function.__native_parametrize__ = existing
            return function
        return decorate

    def skipif(self, condition, reason="condition not satisfied"):
        def decorate(function):
            function.__native_skipif__ = (bool(condition), reason)
            return function
        return decorate

    def __getattr__(self, name):
        # Marker labels such as slow/integration are metadata only.
        def marker(*args, **kwargs):
            if args and callable(args[0]) and len(args) == 1:
                return args[0]
            return lambda function: function
        return marker


class TestKit:
    mark = Mark()
    MonkeyPatch = MonkeyPatch
    Request = Request
    SkipTest = SkipTest

    @staticmethod
    def raises(expected, match=None):
        return Raises(expected, match)

    @staticmethod
    def fixture(function=None, *, scope="function", params=None, autouse=False, **kwargs):
        def decorate(target):
            target.__native_fixture__ = True
            target.__native_fixture_params__ = list(params) if params is not None else None
            target.__native_fixture_scope__ = scope
            target.__native_fixture_autouse__ = autouse
            return target
        return decorate(function) if function is not None else decorate

    @staticmethod
    def skip(reason="skipped"):
        raise SkipTest(reason)

    @staticmethod
    def fail(reason="explicit failure"):
        raise AssertionError(reason)

    @staticmethod
    def param(*values, id=None, marks=None):
        return SimpleNamespace(values=values, id=id, marks=marks)


testkit = TestKit()

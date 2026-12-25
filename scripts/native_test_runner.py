#!/usr/bin/env python3
"""First-party offline Python test runner.

Supports standard-library unittest plus repository-native test functions/classes,
async tests, parameterization, fixtures, tmp_path, monkeypatch, and capsys.
It installs nothing, imports no third-party test framework, and fails closed on
unknown fixtures or remaining third-party test APIs.
"""
from __future__ import annotations

import argparse
import asyncio
import contextlib
import importlib.util
import inspect
import itertools
import json
import os
import sys
import tempfile
import traceback
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
for item in (ROOT, ROOT / "src", ROOT / "backend", ROOT / "prototypes"):
    if str(item) not in sys.path:
        sys.path.insert(0, str(item))

from scripts.native_testkit import Request, SkipTest, TempPathFactory, testkit


FORBIDDEN = ("import pytest", "from pytest", "pytest.", "@pytest")


class TestContext:
    def __init__(self, request_param=None):
        self.cleanups = []
        self.tmp_factory = TempPathFactory()
        self.request = Request(request_param)
        self.monkeypatch = testkit.MonkeyPatch()
        self.capsys = __import__("scripts.native_testkit", fromlist=["Capture"]).Capture()
        self.cleanups.extend([self.monkeypatch.undo, self.tmp_factory.cleanup])

    def builtin(self, name):
        if name == "tmp_path":
            temp = tempfile.TemporaryDirectory(prefix="sovereignty-test-")
            self.cleanups.append(temp.cleanup)
            return Path(temp.name)
        if name == "tmp_path_factory":
            return self.tmp_factory
        if name == "monkeypatch":
            return self.monkeypatch
        if name == "capsys":
            return self.capsys
        if name == "request":
            return self.request
        raise KeyError(name)

    def cleanup(self):
        for callback in reversed(self.cleanups):
            try:
                callback()
            except Exception:
                pass


def load_module(path: Path):
    relative = path.relative_to(ROOT).with_suffix("")
    name = "native_test_" + "_".join(relative.parts)
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError("cannot load test module")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def fixture_table(module, cls=None):
    table = {}
    for name, value in vars(module).items():
        if inspect.isfunction(value) and getattr(value, "__native_fixture__", False):
            table[name] = (value, None)
    if cls is not None:
        for name, value in vars(cls).items():
            if inspect.isfunction(value) and getattr(value, "__native_fixture__", False):
                table[name] = (value, cls)
    return table


def param_cases(function):
    decorators = list(getattr(function, "__native_parametrize__", []))
    if not decorators:
        return [{}]
    cases = [{}]
    for names, values in decorators:
        next_cases = []
        for value in values:
            if hasattr(value, "values"):
                values_tuple = tuple(value.values)
            elif len(names) == 1:
                values_tuple = (value,)
            else:
                values_tuple = tuple(value)
            if len(values_tuple) != len(names):
                raise ValueError(f"parameter count mismatch for {function.__name__}")
            mapping = dict(zip(names, values_tuple))
            for prior in cases:
                next_cases.append({**prior, **mapping})
        cases = next_cases
    return cases


def fixture_param_cases(function, fixtures):
    names = list(inspect.signature(function).parameters)
    expanded = [{}]
    for name in names:
        if name in fixtures:
            fixture, _owner = fixtures[name]
            params = getattr(fixture, "__native_fixture_params__", None)
            if params:
                expanded = [{**prior, name: value} for prior in expanded for value in params]
    return expanded


def resolve_arguments(function, context, fixtures, instance=None, selected=None, stack=None):
    selected = selected or {}
    stack = stack or set()
    signature = inspect.signature(function)
    parameters = list(signature.parameters.values())
    if instance is not None and parameters and parameters[0].name in {"self", "cls"}:
        parameters = parameters[1:]
    kwargs = {}
    for parameter in parameters:
        name = parameter.name
        if name in selected:
            kwargs[name] = selected[name]
            continue
        try:
            kwargs[name] = context.builtin(name)
            continue
        except KeyError:
            pass
        if name in fixtures:
            if name in stack:
                raise RuntimeError(f"fixture dependency cycle: {name}")
            fixture, owner = fixtures[name]
            fixture_stack = set(stack)
            fixture_stack.add(name)
            fixture_instance = instance if owner is not None else None
            fixture_params = getattr(fixture, "__native_fixture_params__", None)
            param_value = selected.get(name, fixture_params[0] if fixture_params else None)
            fixture_context = context
            if param_value is not None:
                old_request = context.request
                context.request = Request(param_value)
            try:
                fixture_kwargs = resolve_arguments(
                    fixture, fixture_context, fixtures, fixture_instance, selected, fixture_stack
                )
                produced = fixture(**fixture_kwargs)
                if inspect.isgenerator(produced):
                    value = next(produced)
                    context.cleanups.append(lambda g=produced: next(g, None))
                elif inspect.isasyncgen(produced):
                    value = asyncio.run(produced.__anext__())
                    context.cleanups.append(lambda g=produced: asyncio.run(g.__anext__()))
                elif inspect.isawaitable(produced):
                    value = asyncio.run(produced)
                else:
                    value = produced
                kwargs[name] = value
            finally:
                if param_value is not None:
                    context.request = old_request
            continue
        if parameter.default is not inspect.Parameter.empty:
            continue
        raise KeyError(f"unsupported fixture or parameter: {name}")
    return kwargs


def invoke(function, kwargs):
    if inspect.iscoroutinefunction(function):
        return asyncio.run(function(**kwargs))
    return function(**kwargs)


def run_test_case(function, label, module, fixtures, instance=None, selected=None):
    selected = selected or {}
    skip = getattr(function, "__native_skipif__", None)
    if skip and skip[0]:
        return {"status": "SKIP", "name": label, "reason": skip[1]}
    context = TestContext()
    setup_done = False
    try:
        if instance is not None:
            setup = getattr(instance, "setup_method", None)
            if setup:
                parameters = list(inspect.signature(setup).parameters.values())
                setup(function) if parameters else setup()
            set_up = getattr(instance, "setUp", None)
            if set_up:
                set_up()
            setup_done = True
        kwargs = resolve_arguments(function, context, fixtures, instance, selected)
        with contextlib.redirect_stdout(context.capsys.stdout), contextlib.redirect_stderr(context.capsys.stderr):
            invoke(function, kwargs)
        return {"status": "PASS", "name": label}
    except SkipTest as exc:
        return {"status": "SKIP", "name": label, "reason": str(exc)}
    except KeyError as exc:
        return {"status": "BLOCKED", "name": label, "reason": str(exc)}
    except Exception:
        return {"status": "FAIL", "name": label, "error": traceback.format_exc()}
    finally:
        context.cleanup()
        if instance is not None and setup_done:
            try:
                tear = getattr(instance, "tearDown", None)
                if tear:
                    tear()
                teardown = getattr(instance, "teardown_method", None)
                if teardown:
                    parameters = list(inspect.signature(teardown).parameters.values())
                    teardown(function) if parameters else teardown()
            except Exception:
                pass


def run_module(module, path, report):
    suite = unittest.defaultTestLoader.loadTestsFromModule(module)
    if suite.countTestCases():
        result = unittest.TextTestRunner(verbosity=1).run(suite)
        report["executed"] += result.testsRun
        if not result.wasSuccessful():
            report["failures"].append({"file": str(path), "kind": "unittest", "failures": len(result.failures), "errors": len(result.errors)})

    fixtures = fixture_table(module)
    module_functions = [
        value for name, value in sorted(vars(module).items())
        if name.startswith("test_") and inspect.isfunction(value) and not getattr(value, "__native_fixture__", False)
    ]
    for function in module_functions:
        try:
            cases = param_cases(function)
            fixture_cases = fixture_param_cases(function, fixtures)
            for params in cases:
                for fixture_params in fixture_cases:
                    selected = {**params, **fixture_params}
                    label = f"{path.relative_to(ROOT)}::{function.__name__}[{selected}]" if selected else f"{path.relative_to(ROOT)}::{function.__name__}"
                    outcome = run_test_case(function, label, module, fixtures, selected=selected)
                    record_outcome(report, outcome)
        except Exception:
            report["failures"].append({"file": str(path), "test": function.__name__, "error": traceback.format_exc()})

    for name, cls in sorted(vars(module).items()):
        if not inspect.isclass(cls) or not name.startswith("Test") or issubclass(cls, unittest.TestCase):
            continue
        class_fixtures = fixture_table(module, cls)
        setup_class = getattr(cls, "setup_class", None)
        if setup_class:
            setup_class()
        try:
            methods = [
                value for method_name, value in sorted(vars(cls).items())
                if method_name.startswith("test_") and inspect.isfunction(value)
            ]
            for method in methods:
                try:
                    cases = param_cases(method)
                    fixture_cases = fixture_param_cases(method, class_fixtures)
                    for params in cases:
                        for fixture_params in fixture_cases:
                            selected = {**params, **fixture_params}
                            instance = cls()
                            label = f"{path.relative_to(ROOT)}::{name}.{method.__name__}[{selected}]" if selected else f"{path.relative_to(ROOT)}::{name}.{method.__name__}"
                            outcome = run_test_case(method, label, module, class_fixtures, instance, selected)
                            record_outcome(report, outcome)
                except Exception:
                    report["failures"].append({"file": str(path), "class": name, "test": method.__name__, "error": traceback.format_exc()})
        finally:
            teardown_class = getattr(cls, "teardown_class", None)
            if teardown_class:
                teardown_class()


def record_outcome(report, outcome):
    if outcome["status"] == "PASS":
        report["executed"] += 1
    elif outcome["status"] == "SKIP":
        report["skipped"].append(outcome)
    elif outcome["status"] == "BLOCKED":
        report["blocked"].append(outcome)
    else:
        report["failures"].append(outcome)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("roots", nargs="*", default=["tests"])
    args = parser.parse_args()
    roots = [Path(value).resolve() for value in args.roots]
    report = {
        "status": "PASS",
        "runner": "sovereignty-native-python",
        "executed": 0,
        "skipped": [],
        "blocked": [],
        "failures": [],
    }
    files = []
    for root in roots:
        if not root.is_dir():
            report["blocked"].append({"root": str(root), "reason": "test root missing"})
            continue
        files.extend(sorted(root.rglob("test_*.py")))
    for path in sorted(set(files)):
        if any(part in {".git", ".venv", "venv", "__pycache__", "external", "node_modules"} for part in path.parts):
            continue
        source = path.read_text(encoding="utf-8", errors="replace")
        if any(token in source for token in FORBIDDEN):
            report["blocked"].append({"file": str(path.relative_to(ROOT)), "reason": "third-party test API remains; migrate to scripts.native_testkit"})
            continue
        try:
            module = load_module(path)
            run_module(module, path, report)
        except Exception:
            report["failures"].append({"file": str(path.relative_to(ROOT)), "error": traceback.format_exc()})

    if report["blocked"] or report["failures"] or report["executed"] == 0:
        report["status"] = "FAIL" if report["failures"] else "BLOCKED"
    print(json.dumps(report, indent=2))
    return 0 if report["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())

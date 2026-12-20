"""Parallel operators (@&& @|| ;&& ;||), the task runner and the thread-safe session."""

import sys
import threading
import time

import pytest

from pyconfix import pyconfix, ConfigOption
from pyconfix import __main__ as cli
from pyconfix.parser import tokenize, shunting_yard, BooleanExpressionParser
from pyconfix.tasks import TaskRunner, _label


def calling(expr, jobs=1, **functions):
    return BooleanExpressionParser().evaluate_postfix(
        shunting_yard(tokenize(expr)), getter=lambda k: functions[k], allow_calls=True,
        run=TaskRunner(jobs).run)


def within(seconds, function):
    """Run ``function``, failing instead of hanging if it never returns."""
    outcome = {}
    def run():
        try:
            outcome["value"] = function()
        except BaseException as error:
            outcome["error"] = error
    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    thread.join(seconds)
    assert not thread.is_alive(), "never finished"
    if "error" in outcome:
        raise outcome["error"]
    return outcome.get("value")


def leaves(error):
    """Every exception inside ``error``, groups opened up."""
    if isinstance(error, BaseExceptionGroup):
        return [leaf for inner in error.exceptions for leaf in leaves(inner)]
    return [error]


# --------------------------------------------------------------------------- #
# Parsing
# --------------------------------------------------------------------------- #

@pytest.mark.parametrize("expr, tokens", [
    ("A()@&&B()", ["A", "(", ")", "@&&", "B", "(", ")"]),
    ("A() @|| B()", ["A", "(", ")", "@||", "B", "(", ")"]),
    ("A() ;&& B()", ["A", "(", ")", ";&&", "B", "(", ")"]),
    ("A() ;|| B()", ["A", "(", ")", ";||", "B", "(", ")"]),
])
def test_tokenize(expr, tokens):
    assert tokenize(expr) == tokens


@pytest.mark.parametrize("expr", ["A @ B", "A ; B", "A @& B"])
def test_lone_markers_are_rejected(expr):
    with pytest.raises(ValueError):
        tokenize(expr)


@pytest.mark.parametrize("expr, postfix", [
    ("A @&& B @&& C", ["A", "B", "@&&", "C", "@&&"]),
    ("A && B @&& C", ["A", "B", "&&", "C", "@&&"]),
    ("A @&& B && C", ["A", "B", "@&&", "C", "&&"]),
    ("A @&& B ;&& C", ["A", "B", "@&&", "C", ";&&"]),
    ("A ;&& B @&& C", ["A", "B", ";&&", "C", "@&&"]),
    ("A @&& B @|| C", ["A", "B", "@&&", "C", "@||"]),
    ("A @|| B && C", ["A", "B", "C", "&&", "@||"]),
    ("A || B ;&& C", ["A", "B", "C", ";&&", "||"]),
    ("A == 1 @&& B", ["A", "1", "==", "B", "@&&"]),
])
def test_precedence(expr, postfix):
    assert shunting_yard(tokenize(expr)) == postfix


# --------------------------------------------------------------------------- #
# Running
# --------------------------------------------------------------------------- #

def meeting(count):
    """A task that returns only once ``count`` of them run at the same time."""
    barrier = threading.Barrier(count, timeout=5)
    return lambda: barrier.wait() is not None


def test_a_chain_runs_every_call_at_once():
    task = meeting(4)
    assert within(10, lambda: calling("A() @&& B() @&& C() @&& D()", jobs=4, A=task, B=task, C=task, D=task))


@pytest.mark.parametrize("op, left, right, expected", [
    ("@&&", True, True, True),
    ("@&&", True, False, False),
    ("@&&", False, True, False),
    ("@||", False, False, False),
    ("@||", True, False, True),
    ("@||", False, True, True),
    (";&&", False, True, False),
    (";||", True, False, True),
])
def test_results_and_both_sides_always_run(op, left, right, expected):
    ran = []
    a = lambda: ran.append("a") or left
    b = lambda: ran.append("b") or right
    assert calling(f"A() {op} B()", A=a, B=b) is expected
    assert sorted(ran) == ["a", "b"]


def test_in_order_runs_left_first():
    order = []
    a = lambda: time.sleep(0.05) or order.append("a")
    b = lambda: order.append("b")
    calling("A() ;&& B()", A=a, B=b)
    assert order == ["a", "b"]


def test_in_order_runs_the_right_side_after_the_left_raises():
    cleaned = []
    def build():
        raise RuntimeError("build broke")
    with pytest.raises(RuntimeError, match="build broke"):
        calling("BUILD() ;&& CLEAN()", BUILD=build, CLEAN=lambda: cleaned.append(1))
    assert cleaned == [1]


def test_at_once_waits_for_the_other_side_when_one_raises():
    finished = []
    def fail():
        raise RuntimeError("left")
    slow = lambda: time.sleep(0.1) or finished.append(1)
    with pytest.raises(RuntimeError, match="left"):
        calling("A() @&& B()", A=fail, B=slow)
    assert finished == [1]


@pytest.mark.parametrize("op", ["@&&", ";&&"])
def test_both_sides_raising_raise_a_group(op):
    def fail(message):
        def run():
            raise RuntimeError(message)
        return run
    with pytest.raises(ExceptionGroup) as group:
        calling(f"A() {op} B()", A=fail("a"), B=fail("b"))
    assert sorted(str(error) for error in group.value.exceptions) == ["a", "b"]


def test_a_skipped_side_never_starts():
    ran = []
    record = lambda name: (lambda: ran.append(name) or True)
    assert calling("A() && (B() @&& C())", A=lambda: False, B=record("b"), C=record("c")) is False
    assert ran == []


def test_sides_run_on_workers():
    threads = []
    a = lambda: threads.append(threading.current_thread()) or True
    assert calling("A() @&& A()", A=a) is True
    assert len(threads) == 2 and threading.current_thread() not in threads


def test_actions_run_on_workers():
    config = pyconfix()
    threads = []
    config.add_options(
        ConfigOption("INNER", lambda x: threads.append(threading.current_thread()) or True),
        ConfigOption("OUTER", lambda x: threads.append(threading.current_thread()) or x.INNER()),
    )
    assert config.OUTER() == (True, ["OUTER", "INNER"])
    assert len(set(threads)) == 2 and threading.current_thread() not in threads


# --------------------------------------------------------------------------- #
# Session
# --------------------------------------------------------------------------- #

def test_a_shared_need_runs_once():
    config = pyconfix()
    runs = []
    config.add_options(
        ConfigOption("BUILD", lambda x: time.sleep(0.1) or runs.append(1) or True),
        ConfigOption("TEST", lambda x: True, needs="BUILD()"),
        ConfigOption("LINT", lambda x: True, needs="BUILD()"),
        ConfigOption("ALL", lambda x: True, needs="TEST() @&& LINT()"),
    )
    value, trace = within(10, config.ALL)
    assert value is True
    assert runs == [1]
    assert sorted(trace) == ["ALL", "BUILD", "BUILD", "LINT", "TEST"]


def tracked_tasks(count, needs, jobs):
    """Run ``count`` tasks from one needs and return how many ran at once."""
    config = pyconfix()
    lock = threading.Lock()
    running = [0, 0]
    def body(x):
        with lock:
            running[0] += 1
            running[1] = max(running)
        time.sleep(0.1)
        with lock:
            running[0] -= 1
        return True
    names = [f"T{i}" for i in range(count)]
    config.add_options(*(ConfigOption(name, body) for name in names))
    config.add_options(ConfigOption("ALL", lambda x: True, needs=needs(names)))
    session = config.create_evaluation_session(jobs=jobs)
    assert within(10, session.ALL) is True
    return running[1]


@pytest.mark.parametrize("jobs, most", [(4, 4), (2, 2), (1, 1)])
def test_jobs_limits_bodies_running_at_once(jobs, most):
    chain = lambda names: " @&& ".join(f"{name}()" for name in names)
    assert tracked_tasks(4, chain, jobs) == most


def test_a_body_running_a_task_keeps_one_slot():
    config = pyconfix()
    config.add_options(
        ConfigOption("INNER", lambda x: True),
        ConfigOption("OUTER", lambda x: x.INNER()),
    )
    session = config.create_evaluation_session(jobs=1)
    assert within(10, session.OUTER) is True


def test_a_body_waiting_on_another_thread_gives_back_its_slot():
    config = pyconfix()
    config.add_options(
        ConfigOption("SLOW", lambda x: time.sleep(0.2) or True),
        ConfigOption("CALLER", lambda x: x.SLOW()),
        ConfigOption("ALL", lambda x: True, needs="SLOW() @&& CALLER()"),
    )
    session = config.create_evaluation_session(jobs=1)
    assert within(10, session.ALL) is True


def test_a_cycle_across_threads_is_reported():
    config = pyconfix()
    meet = meeting(2)
    config.add_options(
        ConfigOption("SYNC_A", lambda x: meet(), do_not_cache=True),
        ConfigOption("SYNC_B", lambda x: meet(), do_not_cache=True),
        ConfigOption("A", lambda x: True, needs="SYNC_A() && B()"),
        ConfigOption("B", lambda x: True, needs="SYNC_B() && A()"),
        ConfigOption("ALL", lambda x: True, needs="A() @&& B()"),
    )
    with pytest.raises(BaseException) as raised:
        within(10, config.create_evaluation_session(jobs=2).ALL)
    errors = leaves(raised.value)
    assert errors and all(isinstance(e, ValueError) and "cycle" in str(e) for e in errors)


def test_a_failure_is_remembered():
    config = pyconfix()
    runs = []
    def broken(x):
        runs.append(1)
        raise RuntimeError("broken")
    config.add_options(ConfigOption("BROKEN", broken))
    session = config.create_evaluation_session()
    for _ in range(2):
        with pytest.raises(RuntimeError):
            session.BROKEN()
    assert runs == [1]


def test_cancel_starts_no_more_tasks():
    from concurrent.futures import CancelledError
    runner = TaskRunner()
    ran = []
    def first():
        runner.cancel()
        return ran.append("first") or 1
    with pytest.raises(CancelledError):
        within(10, lambda: runner.run([first, lambda: ran.append("second")], in_order=True))
    assert ran == ["first"]


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX shell")
def test_cancel_kills_running_processes(tmp_path):
    runner = TaskRunner()
    marker = tmp_path / "survived"
    task = lambda: runner.run_process(f"sleep 0.5; touch '{marker}'", shell=True)
    future = runner.submit(task)
    time.sleep(0.2)
    runner.cancel()
    assert within(10, future.result) != 0
    time.sleep(0.6)
    assert not marker.exists()


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX shell")
def test_output_lines_start_with_the_task_name(tmp_path, monkeypatch, capfd):
    (tmp_path / "pyconfixfile.json").write_text("""{"Main": {
        "A": {"type": "action", "default": "echo one; echo two >&2"},
        "B": {"type": "action", "needs": "A()", "default": "printf last"}
    }}""")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys, "argv", ["pyconfix", "--run", "B", "-j", "2"])
    cli.main()
    out, err = capfd.readouterr()
    assert out.splitlines() == ["A: one", "B: last"]
    assert err.splitlines() == ["A: two"]


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX shell")
def test_one_job_prints_the_name_too(tmp_path, monkeypatch, capfd):
    (tmp_path / "pyconfixfile.json").write_text("""{"Main": {
        "A": {"type": "action", "default": "echo one"}
    }}""")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys, "argv", ["pyconfix", "--run", "A"])
    cli.main()
    assert capfd.readouterr().out == "A: one\n"


class Terminal:
    def isatty(self):
        return True


@pytest.mark.skipif(sys.platform == "win32", reason="colors are POSIX only")
def test_names_are_colored_on_a_terminal(monkeypatch):
    monkeypatch.delenv("NO_COLOR", raising=False)
    assert _label("A", Terminal()) == "\033[36mA:\033[0m "


def test_no_color_turns_colors_off(monkeypatch):
    monkeypatch.setenv("NO_COLOR", "1")
    assert _label("A", Terminal()) == "A: "


def test_jobs_must_be_positive():
    with pytest.raises(ValueError, match="at least 1"):
        pyconfix().create_evaluation_session(jobs=0)


def test_cli_jobs(tmp_path, monkeypatch):
    (tmp_path / "pyconfixfile.json").write_text("""{"Main": {
        "A": {"type": "action", "default": "true"},
        "B": {"type": "action", "default": "true"},
        "ALL": {"type": "action", "needs": "A() @&& B()", "default": "true"}
    }}""")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys, "argv", ["pyconfix", "--run", "ALL", "-j", "1"])
    cli.main()
    monkeypatch.setattr(sys, "argv", ["pyconfix", "--run", "ALL", "-j", "0"])
    with pytest.raises(SystemExit):
        cli.main()

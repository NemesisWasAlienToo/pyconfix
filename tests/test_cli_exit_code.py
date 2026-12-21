import sys

import pytest

from pyconfix import __main__ as cli

SCHEMA = """{"Main": {
    "OFF": false,
    "GOOD": {"type": "action", "default": "true"},
    "BAD": {"type": "action", "default": "false"},
    "BLOCKED": {"type": "action", "needs": "BAD()", "default": "true"},
    "DISABLED": {"type": "action", "deps": "OFF", "default": "true"}
}}"""


def run(tmp_path, monkeypatch, *args):
    (tmp_path / "pyconfixfile.json").write_text(SCHEMA)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys, "argv", ["pyconfix", *args])
    cli.main()


def test_a_task_that_succeeds_exits_normally(tmp_path, monkeypatch):
    run(tmp_path, monkeypatch, "--run", "GOOD")


@pytest.mark.parametrize("name, message", [
    ("BAD", "failed"),
    ("BLOCKED", "failed"),
    ("DISABLED", "disabled"),
    ("NOPE", "not a task"),
    ("OFF", "not a task"),
])
def test_a_task_that_did_not_succeed_exits_with_1(tmp_path, monkeypatch, capsys, name, message):
    with pytest.raises(SystemExit) as e:
        run(tmp_path, monkeypatch, "--run", name)
    assert e.value.code == 1
    assert message in capsys.readouterr().err


def test_a_python_task_returning_none_succeeded(tmp_path):
    from pyconfix import pyconfix

    config = pyconfix()

    @config.action_option()
    def build(x):
        pass

    assert cli.run_action(config, "build", False, False)


def test_value_and_trace_print_for_a_failed_task(tmp_path, monkeypatch, capsys):
    with pytest.raises(SystemExit):
        run(tmp_path, monkeypatch, "--run", "BAD", "-v", "-t")
    assert "Value: False" in capsys.readouterr().out


def test_an_unknown_option_is_rejected(tmp_path, monkeypatch, capsys):
    with pytest.raises(SystemExit) as e:
        run(tmp_path, monkeypatch, "--run", "GOOD", "-o", "OFFF=true")
    assert e.value.code == 1
    assert capsys.readouterr().err == "'OFFF' is not an option\n"


def test_ctrl_c_exits_quietly_with_130(tmp_path, monkeypatch, capsys):
    def interrupted(self, option):
        raise KeyboardInterrupt
    monkeypatch.setattr("pyconfix.core.EvaluationSession._execute_action", interrupted)
    with pytest.raises(SystemExit) as e:
        run(tmp_path, monkeypatch, "--run", "GOOD")
    assert e.value.code == 130
    assert capsys.readouterr().err == "Task 'GOOD' cancelled\n"


@pytest.mark.parametrize("name, out", [("GOOD", "GOOD: action\n"), ("OFF", "OFF: False\n")])
def test_print_shows_a_task_as_action(tmp_path, monkeypatch, capsys, name, out):
    run(tmp_path, monkeypatch, "-p", name)
    assert capsys.readouterr().out == out


def test_print_rejects_an_unknown_option(tmp_path, monkeypatch, capsys):
    with pytest.raises(SystemExit) as e:
        run(tmp_path, monkeypatch, "-p", "NOPE")
    assert e.value.code == 1
    assert capsys.readouterr().err == "'NOPE' is not an option\n"


def test_a_failure_names_the_task_that_caused_it(tmp_path, monkeypatch, capsys):
    with pytest.raises(SystemExit):
        run(tmp_path, monkeypatch, "--run", "BLOCKED")
    assert capsys.readouterr().err == "Task 'BLOCKED' failed due to 'BAD'\n"


def test_a_task_that_fails_itself_names_no_cause(tmp_path, monkeypatch, capsys):
    with pytest.raises(SystemExit):
        run(tmp_path, monkeypatch, "--run", "BAD")
    assert capsys.readouterr().err == "Task 'BAD' failed\n"


def run_schema(tmp_path, monkeypatch, schema, *args):
    (tmp_path / "pyconfixfile.json").write_text(schema)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys, "argv", ["pyconfix", *args])
    with pytest.raises(SystemExit) as e:
        cli.main()
    assert e.value.code == 1


def test_a_broken_schema_prints_one_line(tmp_path, monkeypatch, capsys):
    run_schema(tmp_path, monkeypatch, '{"Main": {', "--dump")
    err = capsys.readouterr().err
    assert err.count("\n") == 1
    assert "Invalid json file" in err and "line 1, column 11" in err


def test_an_unknown_name_in_needs_says_who_needs_it(tmp_path, monkeypatch, capsys):
    run_schema(tmp_path, monkeypatch,
               '{"Main": {"A": {"type": "action", "needs": "NOPE()", "default": "true"}}}',
               "--run", "A")
    assert capsys.readouterr().err == "A needs 'NOPE', which doesn't exist\n"


def test_a_group_prints_as_group(tmp_path, monkeypatch, capsys):
    (tmp_path / "pyconfixfile.json").write_text('{"Main": {"G": {"type": "group", "options": {"N": 1}}}}')
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys, "argv", ["pyconfix", "-p", "G"])
    cli.main()
    assert capsys.readouterr().out == "G: group\n"


def test_a_task_has_no_value_to_set(tmp_path, monkeypatch, capsys):
    with pytest.raises(SystemExit) as e:
        run(tmp_path, monkeypatch, "--run", "GOOD", "-o", "BAD=5")
    assert e.value.code == 1
    assert capsys.readouterr().err == "'BAD' has no value to set\n"


def test_ctrl_c_in_the_menu_exits_quietly_with_130(tmp_path, monkeypatch, capsys):
    def interrupted(*args, **kwargs):
        raise KeyboardInterrupt
    monkeypatch.setattr("pyconfix.runner.pyconfix.run", interrupted)
    for stream in (sys.stdin, sys.stdout):
        monkeypatch.setattr(stream, "isatty", lambda: True)
    with pytest.raises(SystemExit) as e:
        run(tmp_path, monkeypatch)
    assert e.value.code == 130
    assert capsys.readouterr().err == ""


def test_cache_names_the_settings_file(tmp_path, monkeypatch):
    run(tmp_path, monkeypatch, "--save", "-c", "mine.json", "-o", "OFF=true")
    assert (tmp_path / "mine.json").exists()
    assert not (tmp_path / "pyconfix_output_config.json").exists()
    run(tmp_path, monkeypatch, "--save", "-c", "mine.json")
    assert '"OFF": true' in (tmp_path / "mine.json").read_text()


def test_the_menu_needs_a_terminal(tmp_path, monkeypatch, capsys):
    with pytest.raises(SystemExit) as e:
        run(tmp_path, monkeypatch)
    assert e.value.code == 1
    assert capsys.readouterr().err == "TUI Mode needs a terminal\n"


def test_save_works_without_a_terminal(tmp_path, monkeypatch):
    run(tmp_path, monkeypatch, "--save", "-o", "OFF=true")
    assert '"OFF": true' in (tmp_path / "pyconfix_output_config.json").read_text()


def test_run_can_only_be_used_once(tmp_path, monkeypatch, capsys):
    with pytest.raises(SystemExit) as e:
        run(tmp_path, monkeypatch, "--run", "GOOD", "--run", "BAD")
    assert e.value.code == 2
    assert "--run can only be used once" in capsys.readouterr().err


@pytest.mark.parametrize("name, text, printed", [
    ("S", "false", "false"),
    ("S", "42", "42"),
    ("B", "FALSE", "False"),
    ("N", "-5", "-5"),
])
def test_o_values_follow_the_option_type(tmp_path, monkeypatch, capsys, name, text, printed):
    (tmp_path / "pyconfixfile.json").write_text('{"Main": {"S": "x", "B": true, "N": 1}}')
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys, "argv", ["pyconfix", "-o", f"{name}={text}", "-p", name])
    cli.main()
    assert capsys.readouterr().out == f"{name}: {printed}\n"


def test_an_o_value_that_does_not_fit_is_rejected(tmp_path, monkeypatch, capsys):
    run_schema(tmp_path, monkeypatch, '{"Main": {"B": true}}', "-o", "B=yes", "-p", "B")
    assert capsys.readouterr().err == "Invalid value 'yes' for bool option 'B'\n"


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX pipes")
def test_a_reader_that_stops_early_is_not_an_error(tmp_path):
    import subprocess
    (tmp_path / "pyconfixfile.json").write_text(
        '{"Main": {"MANY": {"type": "action", "default": "seq 1 200000"}}}')
    process = subprocess.Popen([sys.executable, "-m", "pyconfix", "--run", "MANY"], cwd=tmp_path,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    process.stdout.readline()
    process.stdout.close()  # Like `| head -1`.
    assert process.wait(timeout=30) == 0
    assert process.stderr.read() == b""

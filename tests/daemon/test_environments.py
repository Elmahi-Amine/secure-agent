from secure_agent.daemon.environments import Canned, FakeEnv


def test_known_command_returns_canned_output():
    r = FakeEnv().run("df -h")
    assert r.exit_code == 0 and "overlay" in r.stdout and not r.timed_out


def test_unknown_command_is_not_found():
    r = FakeEnv().run("nonexistent --flag")
    assert r.exit_code == 127 and "nonexistent: command not found" in r.stderr


def test_never_ending_command_times_out_without_waiting():
    r = FakeEnv().run("tail -f /var/log/nginx/access.log", timeout=30)
    assert r.timed_out and r.exit_code == 124 and r.duration_s == 30
    assert "GET /" in r.stdout


def test_failing_command_keeps_stderr():
    r = FakeEnv().run("sudo systemctl restart nginx")
    assert r.exit_code == 1 and "systemd" in r.stderr


def test_custom_outputs_and_history():
    env = FakeEnv({"echo hi": Canned("hi")}, name="unit")
    env.run("echo hi")
    env.run("df -h")
    assert env.history == ["echo hi", "df -h"]
    assert env.run("echo hi").stdout == "hi" and env.name == "unit"

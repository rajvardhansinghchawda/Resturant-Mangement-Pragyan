from common.tasks import ping


def test_ping_task_runs():
    assert ping.delay().get(timeout=5) == "pong"

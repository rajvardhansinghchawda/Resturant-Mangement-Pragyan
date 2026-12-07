from celery import shared_task


@shared_task(name="common.ping")
def ping() -> str:
    """Smoke-test task: proves the broker and a worker are wired up."""
    return "pong"

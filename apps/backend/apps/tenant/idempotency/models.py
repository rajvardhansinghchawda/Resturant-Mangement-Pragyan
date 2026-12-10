"""Stored results of important writes, so a retried request never runs twice.

Build plan §6.2, PRD §12.7. One row per (key, user, endpoint). It is claimed as
IN_PROGRESS before the action runs, and filled with the response when the action
succeeds. Rows older than 24 hours are ignored and deleted daily.
"""

from __future__ import annotations

from django.core.serializers.json import DjangoJSONEncoder
from django.db import models


class IdempotencyRecord(models.Model):
    class Status(models.TextChoices):
        IN_PROGRESS = "IN_PROGRESS", "In progress"
        DONE = "DONE", "Done"

    key = models.CharField(max_length=64)
    user_id = models.BigIntegerField()
    endpoint = models.CharField(max_length=255)  # "POST /api/v1/orders/<id>/place"
    request_hash = models.CharField(max_length=64)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.IN_PROGRESS)
    response_status = models.PositiveSmallIntegerField(null=True, blank=True)
    response_body = models.JSONField(null=True, blank=True, encoder=DjangoJSONEncoder)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["key", "user_id", "endpoint"], name="idempotency_unique_key"
            ),
        ]
        indexes = [models.Index(fields=["created_at"])]

    def __str__(self) -> str:
        return f"{self.endpoint} [{self.key}]"

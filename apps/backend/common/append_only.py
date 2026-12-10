"""Append-only tables (audit logs). Build plan §5 rules, §6.10; PRD §8.5.

Two layers, so a bug in one doesn't open a hole:

1. Django: ``AppendOnlyModel.save()`` refuses to update an existing row and ``delete()``
   refuses outright; ``AppendOnlyQuerySet.update()/delete()`` refuse too.
2. PostgreSQL: a ``BEFORE UPDATE OR DELETE`` trigger raises an error, which also stops
   raw SQL and anything that bypasses the ORM. Add it in the model's migration with
   ``append_only_trigger(table)``.

There is no API to edit or delete these rows. (TRUNCATE is not blocked: it is only used
by test teardown and by dropping a whole tenant schema.)
"""

from __future__ import annotations

from typing import Any

from django.db import migrations, models


class AppendOnlyError(Exception):
    """Raised when code tries to change or delete an append-only row."""


class AppendOnlyQuerySet(models.QuerySet):
    def update(self, **kwargs: Any) -> int:
        raise AppendOnlyError(f"{self.model.__name__} rows can't be updated.")

    def delete(self) -> tuple[int, dict[str, int]]:
        raise AppendOnlyError(f"{self.model.__name__} rows can't be deleted.")


class AppendOnlyModel(models.Model):
    objects = AppendOnlyQuerySet.as_manager()

    class Meta:
        abstract = True

    def save(self, *args: Any, **kwargs: Any) -> None:
        if not self._state.adding:
            raise AppendOnlyError(f"{type(self).__name__} rows can't be updated.")
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, int]]:
        raise AppendOnlyError(f"{type(self).__name__} rows can't be deleted.")


_FUNCTION_SQL = """
CREATE OR REPLACE FUNCTION ros_forbid_change() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'append-only table %: % is not allowed', TG_TABLE_NAME, TG_OP;
END;
$$ LANGUAGE plpgsql;
"""


def append_only_trigger(table: str) -> migrations.RunSQL:
    """Migration operation: forbid UPDATE and DELETE on ``table`` in the current schema.

    Unqualified names resolve through the search_path, so in a tenant migration the
    function and trigger are created in that tenant's schema.
    """
    trigger = f"{table}_append_only"
    return migrations.RunSQL(
        sql=_FUNCTION_SQL + f"CREATE TRIGGER {trigger} BEFORE UPDATE OR DELETE ON {table} "
        "FOR EACH ROW EXECUTE FUNCTION ros_forbid_change();",
        reverse_sql=f"DROP TRIGGER IF EXISTS {trigger} ON {table};",
    )


SENSITIVE_KEY_PARTS = ("password", "pin", "token", "secret", "otp")
REDACTED = "[redacted]"


def redact(value: Any) -> Any:
    """Replace values under sensitive keys (password, pin, token, ...) with a marker."""
    if isinstance(value, dict):
        return {
            k: REDACTED
            if any(part in str(k).lower() for part in SENSITIVE_KEY_PARTS)
            else redact(v)
            for k, v in value.items()
        }
    if isinstance(value, list | tuple):
        return [redact(v) for v in value]
    return value

"""Session engine (``SESSION_ENGINE``): database sessions in the public schema, bound to a
tenant. ADR 0003; build plan §5; PRD AUTH-05/06/08/10.

Django's "extending database-backed session engines" pattern: the stock DB store, with
a model that also records ``user_id`` and ``tenant_schema`` so revocation is one query.
"""

from __future__ import annotations

from typing import Any

from django.contrib.auth import SESSION_KEY
from django.contrib.sessions.backends.db import SessionStore as DBStore

# Keys this project stores in the session data.
TENANT_SESSION_KEY = "_tenant_schema"  # schema the session was created on (AUTH-06)
AUTH_AT_KEY = "_auth_at"  # unix time of login, for the absolute timeout (AUTH-10)
SEEN_AT_KEY = "_seen_at"  # unix time of last refresh, for the idle timeout (AUTH-10)


class SessionStore(DBStore):
    @classmethod
    def get_model_class(cls) -> Any:
        from apps.shared.identity.models import UserSession

        return UserSession

    def create_model_instance(self, data: dict[str, Any]) -> Any:
        obj: Any = super().create_model_instance(data)  # a UserSession (see get_model_class)
        raw_user_id = data.get(SESSION_KEY)
        obj.user_id = int(raw_user_id) if raw_user_id else None
        obj.tenant_schema = str(data.get(TENANT_SESSION_KEY, ""))
        return obj

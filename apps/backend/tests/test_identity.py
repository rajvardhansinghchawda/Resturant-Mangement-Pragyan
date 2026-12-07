"""Global user basics (ADR 0002, edge case T12)."""

import pytest
from django.db import IntegrityError, transaction

from apps.shared.identity.models import User


@pytest.mark.django_db
def test_email_is_trimmed_and_lowercased():
    user = User.objects.create_user("  Owner@DesiRasoi.IN ", "a-long-password-1")
    assert user.email == "owner@desirasoi.in"


@pytest.mark.django_db
def test_login_lookup_ignores_case_and_spaces():
    User.objects.create_user("owner@desirasoi.in", "a-long-password-1")
    assert User.objects.get_by_natural_key(" OWNER@desirasoi.in ").email == "owner@desirasoi.in"


@pytest.mark.django_db
def test_email_unique_regardless_of_case():
    User.objects.create_user("owner@desirasoi.in", "a-long-password-1")
    with pytest.raises(IntegrityError), transaction.atomic():
        User.objects.create_user("OWNER@desirasoi.in", "a-long-password-1")


@pytest.mark.django_db
def test_case_insensitive_constraint_holds_for_bulk_writes():
    User.objects.create_user("owner@desirasoi.in", "a-long-password-1")
    other = User.objects.create_user("cashier@desirasoi.in", "a-long-password-1")
    with pytest.raises(IntegrityError), transaction.atomic():
        User.objects.filter(pk=other.pk).update(email="Owner@desirasoi.in")


@pytest.mark.django_db
def test_superuser_is_platform_superadmin_and_staff():
    admin = User.objects.create_superuser("root@platform.test", "a-long-password-1")
    assert admin.is_platform_superadmin
    assert admin.is_staff
    assert not User.objects.create_user("x@y.test", "a-long-password-1").is_staff

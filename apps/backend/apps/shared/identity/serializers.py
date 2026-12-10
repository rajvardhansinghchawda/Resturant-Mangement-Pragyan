from __future__ import annotations

from rest_framework import serializers


class LoginSerializer(serializers.Serializer):
    email = serializers.CharField(max_length=254)
    password = serializers.CharField(max_length=256, trim_whitespace=False)


class PasswordResetRequestSerializer(serializers.Serializer):
    email = serializers.CharField(max_length=254)


class PasswordResetConfirmSerializer(serializers.Serializer):
    uid = serializers.CharField(max_length=64)
    token = serializers.CharField(max_length=128)
    new_password = serializers.CharField(max_length=256, trim_whitespace=False)


class PasswordChangeSerializer(serializers.Serializer):
    current_password = serializers.CharField(max_length=256, trim_whitespace=False)
    new_password = serializers.CharField(max_length=256, trim_whitespace=False)


class PinSetSerializer(serializers.Serializer):
    current_password = serializers.CharField(max_length=256, trim_whitespace=False)
    pin = serializers.CharField(max_length=6, min_length=4)


class CsrfSerializer(serializers.Serializer):
    csrf_token = serializers.CharField()


class UserSerializer(serializers.Serializer):
    public_id = serializers.UUIDField()
    email = serializers.EmailField()
    full_name = serializers.CharField()


class OutletRefSerializer(serializers.Serializer):
    public_id = serializers.UUIDField()
    code = serializers.CharField()
    name = serializers.CharField()


class MeSerializer(serializers.Serializer):
    """Who is logged in, and what they may do here. The frontend uses ``permissions`` to
    hide what the user can't do; the API checks again on every request regardless."""

    user = UserSerializer()
    role = serializers.CharField(help_text="OWNER, ADMIN, ..., or PLATFORM_SUPERADMIN")
    role_name = serializers.CharField()
    permissions = serializers.ListField(child=serializers.CharField())
    all_outlets = serializers.BooleanField()
    outlets = OutletRefSerializer(many=True)
    has_pin = serializers.BooleanField()


class BrandingSerializer(serializers.Serializer):
    name = serializers.CharField()
    initial = serializers.CharField()
    subtitle = serializers.CharField(allow_blank=True)
    accent_color = serializers.CharField(allow_null=True)
    time_zone = serializers.CharField()


class TenantSerializer(serializers.Serializer):
    name = serializers.CharField()
    slug = serializers.CharField()


class TenantContextSerializer(serializers.Serializer):
    tenant = TenantSerializer()
    branding = BrandingSerializer()

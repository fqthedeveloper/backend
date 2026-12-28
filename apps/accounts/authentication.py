from django.utils import timezone
from rest_framework import exceptions
from rest_framework_simplejwt.authentication import JWTAuthentication

from .models import User, UserSession


class RealmJWTAuthentication(JWTAuthentication):
    """Enforces separate 'staff' vs 'patient' token realms and checks session revocation."""

    def get_user(self, validated_token):
        realm = validated_token.get("realm")
        if realm == "patient":
            raise exceptions.AuthenticationFailed("Patient tokens cannot access staff endpoints.")
        if realm not in (None, "staff"):
            raise exceptions.AuthenticationFailed("Invalid token realm.")
        try:
            user = User.objects.get(id=validated_token["user_id"], is_active=True)
        except (KeyError, User.DoesNotExist):
            raise exceptions.AuthenticationFailed("User not found or inactive.")

        session_jti = validated_token.get("session_jti")
        if session_jti:
            session = UserSession.objects.filter(
                user=user,
                refresh_jti=str(session_jti),
                revoked_at__isnull=True,
                expires_at__gt=timezone.now(),
            ).first()
            if not session:
                raise exceptions.AuthenticationFailed("Session has been revoked or expired.")
        return user

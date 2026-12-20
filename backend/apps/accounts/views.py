"""Authentication, CSRF bootstrap, password, and email verification API views."""
from django.contrib.auth import authenticate, login, logout, update_session_auth_hash
from django.core.exceptions import ValidationError as DjangoValidationError
from django.middleware.csrf import get_token
from django.utils.decorators import method_decorator
from django.views.decorators.csrf import ensure_csrf_cookie
from drf_spectacular.utils import OpenApiTypes, extend_schema
from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.email_recovery import (
    EmailRecoveryAuthError,
    EmailRecoveryRateLimitError,
    EmailRecoveryTokenError,
    EmailRecoveryValidationError,
    confirm_alternate_email_change,
    request_alternate_email_change,
)
from apps.accounts.models import UserRole
from apps.accounts.permissions import IsActiveAccount, IsSuperAdmin
from apps.accounts.serializers import (
    EmailChangeConfirmSerializer,
    EmailChangeRequestSerializer,
    EmailVerificationResendSerializer,
    EmailVerificationSerializer,
    EmployerRegistrationSerializer,
    JobSeekerRegistrationSerializer,
    LoginSerializer,
    PasswordChangeSerializer,
    PasswordResetConfirmSerializer,
    PasswordResetRequestSerializer,
    UserMeSerializer,
)
from apps.accounts.services import (
    TokenValidationError,
    change_user_password,
    confirm_password_reset,
    register_employer,
    register_job_seeker,
    request_password_reset_for_address,
    resend_verification_email_for_address,
    verify_email_with_token,
)
from apps.accounts.throttling import (
    EmailChangeConfirmThrottle,
    EmailChangeRequestThrottle,
    EmailVerificationResendThrottle,
    EmailVerificationThrottle,
    LoginRateThrottle,
    PasswordChangeRateThrottle,
    PasswordResetRateThrottle,
    RegisterRateThrottle,
)


@method_decorator(ensure_csrf_cookie, name="dispatch")
class CsrfBootstrapView(APIView):
    """Initialize CSRF cookie and return the CSRF token for cross-origin safe bootstrap."""

    permission_classes = [AllowAny]
    authentication_classes = []

    @extend_schema(
        summary="Bootstrap CSRF cookie and token",
        responses={200: OpenApiTypes.OBJECT},
        tags=["Auth"],
    )
    def get(self, request: Request) -> Response:
        return Response({"csrfToken": get_token(request)}, status=status.HTTP_200_OK)


class JobSeekerRegisterView(APIView):
    """Public registration endpoint for JOB_SEEKER accounts."""

    permission_classes = [AllowAny]
    throttle_classes = [RegisterRateThrottle]

    @extend_schema(
        summary="Register a new job seeker account",
        request=JobSeekerRegistrationSerializer,
        responses={201: UserMeSerializer},
        tags=["Auth"],
    )
    def post(self, request: Request) -> Response:
        serializer = JobSeekerRegistrationSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = register_job_seeker(
            full_name=serializer.validated_data["full_name"],
            email=serializer.validated_data["email"],
            password=serializer.validated_data["password"],
        )
        return Response(
            {
                "detail": "Account created. Please check your email to verify your address.",
                "user": UserMeSerializer(user).data,
            },
            status=status.HTTP_201_CREATED,
        )


class EmployerRegisterView(APIView):
    """Public atomic registration endpoint for EMPLOYER account + organization + owner membership."""

    permission_classes = [AllowAny]
    throttle_classes = [RegisterRateThrottle]

    @extend_schema(
        summary="Register a new employer account and organization",
        request=EmployerRegistrationSerializer,
        responses={201: UserMeSerializer},
        tags=["Auth"],
    )
    def post(self, request: Request) -> Response:
        serializer = EmployerRegistrationSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user, _org, _membership = register_employer(
            full_name=serializer.validated_data["full_name"],
            email=serializer.validated_data["email"],
            password=serializer.validated_data["password"],
            organization_name=serializer.validated_data["organization_name"],
        )
        return Response(
            {
                "detail": "Employer account and organization created. Please check your email to verify your address.",
                "user": UserMeSerializer(user).data,
            },
            status=status.HTTP_201_CREATED,
        )


class LoginView(APIView):
    """Session-based email/password login with session rotation and generic error messages."""

    permission_classes = [AllowAny]
    throttle_classes = [LoginRateThrottle]

    @extend_schema(
        summary="Log in using email and password",
        request=LoginSerializer,
        responses={200: UserMeSerializer},
        tags=["Auth"],
    )
    def post(self, request: Request) -> Response:
        serializer = LoginSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        email = serializer.validated_data["email"]
        password = serializer.validated_data["password"]

        user = authenticate(request=request, email=email, password=password)
        if user is None or not user.is_account_usable:
            return Response(
                {"detail": "Invalid email or password."},
                status=status.HTTP_401_UNAUTHORIZED,
            )

        login(request, user)
        request.session.cycle_key()
        return Response(
            {"detail": "Logged in successfully.", "user": UserMeSerializer(user).data},
            status=status.HTTP_200_OK,
        )


class LogoutView(APIView):
    """Invalidate the current server-side Django session (CSRF-protected)."""

    permission_classes = [IsActiveAccount]

    @extend_schema(
        summary="Log out and invalidate session",
        request=None,
        responses={200: OpenApiTypes.OBJECT},
        tags=["Auth"],
    )
    def post(self, request: Request) -> Response:
        logout(request)
        return Response({"detail": "Logged out successfully."}, status=status.HTTP_200_OK)


class MeView(APIView):
    """Return the currently authenticated user's account summary."""

    permission_classes = [IsActiveAccount]

    @extend_schema(
        summary="Get current authenticated user",
        responses={200: UserMeSerializer},
        tags=["Auth"],
    )
    def get(self, request: Request) -> Response:
        return Response(UserMeSerializer(request.user).data, status=status.HTTP_200_OK)


class PasswordResetRequestView(APIView):
    """Request a password reset email with generic response to prevent account enumeration."""

    permission_classes = [AllowAny]
    throttle_classes = [PasswordResetRateThrottle]

    @extend_schema(
        summary="Request a password reset link",
        request=PasswordResetRequestSerializer,
        responses={200: OpenApiTypes.OBJECT},
        tags=["Auth"],
    )
    def post(self, request: Request) -> Response:
        serializer = PasswordResetRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        request_password_reset_for_address(serializer.validated_data["email"])
        return Response(
            {"detail": "If an active account exists for that email, a password reset link has been sent."},
            status=status.HTTP_200_OK,
        )


class PasswordResetConfirmView(APIView):
    """Confirm a password reset with a single-use expiring token."""

    permission_classes = [AllowAny]
    throttle_classes = [PasswordResetRateThrottle]

    @extend_schema(
        summary="Confirm password reset with token",
        request=PasswordResetConfirmSerializer,
        responses={200: OpenApiTypes.OBJECT},
        tags=["Auth"],
    )
    def post(self, request: Request) -> Response:
        serializer = PasswordResetConfirmSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            confirm_password_reset(
                raw_token=serializer.validated_data["token"],
                new_password=serializer.validated_data["new_password"],
            )
        except TokenValidationError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        except DjangoValidationError as exc:
            return Response({"new_password": list(exc.messages)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(
            {"detail": "Your password has been reset. Please log in with your new password."},
            status=status.HTTP_200_OK,
        )


class PasswordChangeView(APIView):
    """Change password for an authenticated user and revoke other sessions."""

    permission_classes = [IsActiveAccount]
    throttle_classes = [PasswordChangeRateThrottle]

    @extend_schema(
        summary="Change password for authenticated user",
        request=PasswordChangeSerializer,
        responses={200: OpenApiTypes.OBJECT},
        tags=["Auth"],
    )
    def post(self, request: Request) -> Response:
        serializer = PasswordChangeSerializer(data=request.data, context={"user": request.user})
        serializer.is_valid(raise_exception=True)
        if not request.user.check_password(serializer.validated_data["current_password"]):
            return Response(
                {"current_password": ["Current password is incorrect."]},
                status=status.HTTP_400_BAD_REQUEST,
            )
        try:
            change_user_password(
                user=request.user,
                new_password=serializer.validated_data["new_password"],
                current_session_key=request.session.session_key,
            )
        except DjangoValidationError as exc:
            return Response({"new_password": list(exc.messages)}, status=status.HTTP_400_BAD_REQUEST)
        update_session_auth_hash(request, request.user)
        request.session.cycle_key()
        return Response({"detail": "Password updated successfully."}, status=status.HTTP_200_OK)


class EmailVerificationView(APIView):
    """Verify email address using a single-use expiring token."""

    permission_classes = [AllowAny]
    throttle_classes = [EmailVerificationThrottle]

    @extend_schema(
        summary="Verify email address using token",
        request=EmailVerificationSerializer,
        responses={200: OpenApiTypes.OBJECT},
        tags=["Auth"],
    )
    def post(self, request: Request) -> Response:
        serializer = EmailVerificationSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            verify_email_with_token(serializer.validated_data["token"])
        except TokenValidationError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return Response({"detail": "Email verified successfully."}, status=status.HTTP_200_OK)


class EmailVerificationResendView(APIView):
    """Resend email verification link with generic response and rate limiting."""

    permission_classes = [AllowAny]
    throttle_classes = [EmailVerificationResendThrottle]

    @extend_schema(
        summary="Resend email verification link",
        request=EmailVerificationResendSerializer,
        responses={200: OpenApiTypes.OBJECT},
        tags=["Auth"],
    )
    def post(self, request: Request) -> Response:
        serializer = EmailVerificationResendSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        resend_verification_email_for_address(serializer.validated_data["email"])
        return Response(
            {"detail": "If an unverified account exists for that email, a verification link has been sent."},
            status=status.HTTP_200_OK,
        )


class EmailChangeRequestView(APIView):
    """Request verified alternate-email recovery (authenticated, CSRF, password confirmation)."""

    permission_classes = [IsActiveAccount]
    throttle_classes = [EmailChangeRequestThrottle]

    @extend_schema(
        summary="Request alternate-email verification challenge",
        description=(
            "Requires current password confirmation and CSRF token. Enforces 3 requests/hour "
            "and a 24-hour cooldown after a confirmed email change. Returns a generic 202 response "
            "for eligible and already-owned addresses to prevent account enumeration."
        ),
        request=EmailChangeRequestSerializer,
        responses={
            202: OpenApiTypes.OBJECT,
            400: OpenApiTypes.OBJECT,
            403: OpenApiTypes.OBJECT,
            429: OpenApiTypes.OBJECT,
        },
        tags=["Auth"],
    )
    def post(self, request: Request) -> Response:
        serializer = EmailChangeRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            request_alternate_email_change(
                user=request.user,
                target_email=serializer.validated_data["new_email"],
                current_password=serializer.validated_data["current_password"],
            )
        except (EmailRecoveryAuthError, EmailRecoveryValidationError) as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        except EmailRecoveryRateLimitError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_429_TOO_MANY_REQUESTS)

        return Response(
            {
                "detail": "If this email address is eligible, a verification link has been sent."
            },
            status=status.HTTP_202_ACCEPTED,
        )


class EmailChangeConfirmView(APIView):
    """Confirm alternate-email ownership with single-use token and atomically update primary email."""

    permission_classes = [IsActiveAccount]
    throttle_classes = [EmailChangeConfirmThrottle]

    @extend_schema(
        summary="Confirm alternate-email change using single-use token",
        description=(
            "Atomically updates the authenticated user's primary login email after verifying the "
            "single-use 30-minute token. Preserves permanent suppression on the previous address, "
            "revokes other active sessions, and rotates the current session key."
        ),
        request=EmailChangeConfirmSerializer,
        responses={
            200: OpenApiTypes.OBJECT,
            400: OpenApiTypes.OBJECT,
            403: OpenApiTypes.OBJECT,
            429: OpenApiTypes.OBJECT,
        },
        tags=["Auth"],
    )
    def post(self, request: Request) -> Response:
        serializer = EmailChangeConfirmSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            result = confirm_alternate_email_change(
                user=request.user,
                raw_token=serializer.validated_data["token"],
                current_session_key=request.session.session_key,
            )
        except EmailRecoveryTokenError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)

        request.session.cycle_key()
        redirect_map = {
            UserRole.JOB_SEEKER: "/seeker/settings",
            UserRole.EMPLOYER: "/employer/settings",
            UserRole.SUPERADMIN: "/",
        }
        return Response(
            {
                "detail": "Your primary email address has been updated and verified.",
                "user": UserMeSerializer(result.user).data,
                "redirect_path": redirect_map.get(result.user.role, "/"),
            },
            status=status.HTTP_200_OK,
        )


class SuperAdminAccessCheckView(APIView):
    """Minimal superadmin-only check endpoint verifying strict RBAC isolation."""

    permission_classes = [IsSuperAdmin]

    @extend_schema(
        summary="Superadmin RBAC verification endpoint",
        responses={200: OpenApiTypes.OBJECT},
        tags=["Admin"],
    )
    def get(self, request: Request) -> Response:
        return Response({"status": "ok", "role": request.user.role}, status=status.HTTP_200_OK)

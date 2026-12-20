"""Redis-backed distributed throttling for candidate document uploads and downloads."""
from apps.accounts.throttling import AuthScopeRateThrottle


class DocumentUploadThrottle(AuthScopeRateThrottle):
    scope = "document_upload"


class DocumentDownloadThrottle(AuthScopeRateThrottle):
    scope = "document_download"


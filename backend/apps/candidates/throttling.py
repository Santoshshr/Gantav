"""Redis-backed DRF throttles for candidate structured profile writes and skill suggestions."""
from apps.accounts.throttling import AuthScopeRateThrottle


class CandidateProfileWriteThrottle(AuthScopeRateThrottle):
    scope = "candidate_profile_write"


class CandidateSkillSuggestionThrottle(AuthScopeRateThrottle):
    scope = "candidate_skill_suggestion"


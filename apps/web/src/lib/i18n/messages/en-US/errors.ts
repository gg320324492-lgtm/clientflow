export const messages: Record<string, string> = {
  "errors.api.unauthorized.title": "Session expired",
  "errors.api.unauthorized.message": "Your session is no longer valid. Sign in again to continue.",
  "errors.api.forbidden.title": "Access denied",
  "errors.api.forbidden.message":
    "Your role in this workspace cannot view this content. Contact an administrator to adjust permissions.",
  "errors.api.unknown.title": "Request failed",
  "errors.api.unknown.message": "The service returned an unexpected status (HTTP {status}).",
  "errors.api.network.title": "Cannot reach the service",
  "errors.api.network.message": "Make sure the backend service is running, then try again.",
  "errors.api.fallback.title": "Failed to load",
  "errors.api.fallback.message": "An unexpected error occurred. Try again later.",

  "errors.integration.forbiddenAction.title": "Action not permitted",
  "errors.integration.forbiddenAction.message":
    "Your role in this workspace cannot perform this action. Contact an administrator to adjust permissions.",
  "errors.integration.forbiddenLoad.title": "Access denied",
  "errors.integration.forbiddenLoad.message":
    "Your role in this workspace cannot view {subject}. Contact an administrator to adjust permissions.",
  "errors.integration.csrf.title": "Session check failed",
  "errors.integration.csrf.message":
    "This page has been open too long or your session changed, so the security check failed. Refresh the page and try again.",
  "errors.integration.defaultSubject": "integration settings",
  "errors.integration.validation.title": "Submission failed validation",
  "errors.integration.validation.message":
    "The server rejected this submission (HTTP 422). Check your input and try again.",

  "errors.notice.signIn": "Sign in again",
  "errors.notice.contactAdmin": "Contact a workspace administrator.",
  "errors.notice.retry": "Retry",
  "errors.notice.forbiddenHint": "The server rejected this request (HTTP 403).",
};

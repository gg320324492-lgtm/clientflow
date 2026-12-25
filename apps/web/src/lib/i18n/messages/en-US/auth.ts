export const messages: Record<string, string> = {
  "auth.login.loading": "Loading sign-in page…",
  "auth.login.title": "Sign in to the ClientFlow workspace",
  "auth.login.lead": "Continue with your workspace identity provider.",
  "auth.login.devBannerTitle": "Development-mode sign-in (mock)",
  "auth.login.devBannerBody":
    "Authentication is currently provided by the backend mock provider and is for local development and testing only. The backend refuses to start with the mock provider in staging / production; this page never handles real credentials.",
  "auth.login.targetPrefix": "You will be returned to: ",
  "auth.login.redirecting": "Redirecting…",
  "auth.login.submit": "Enter the workspace with a development identity",
  "auth.login.footnote":
    "Once OD-17 selects a real identity provider, only the backend auth configuration changes; this page and session handling stay the same.",

  "auth.guard.checking": "Verifying your sign-in status…",
  "auth.guard.redirecting": "Redirecting to sign in…",
  "auth.guard.forbiddenTitle": "Access denied",
  "auth.guard.forbiddenMessage":
    "This account does not have permission to enter the workspace. Contact an administrator.",
  "auth.guard.switchAccount": "Switch account",

  "auth.logout.pending": "Signing out…",
  "auth.logout.action": "Sign out",

  // CF-216: enterprise sign-in brand panel
  "auth.login.brandEyebrow": "Enterprise · Operations workspace",
  "auth.login.brandHeadline": "The AI lead operations layer above your CRM",
  "auth.login.brandPointLeads": "Lead intake and qualification",
  "auth.login.brandPointReviews": "Human review and communication consent",
  "auth.login.brandPointAutomation": "Traceable, recoverable and erasable end to end",
  "auth.login.brandEnv": "Local development and test environment · no real credentials pass through this page",
  "auth.login.formEyebrow": "Sign in",
  "auth.login.environmentTitle": "Environment notes",
  "auth.login.brandCopyright": "© 2026 ClientFlow · Enterprise workspace",
};

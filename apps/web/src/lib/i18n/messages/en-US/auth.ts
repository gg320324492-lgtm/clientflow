export const messages: Record<string, string> = {
  "auth.login.loading": "Loading sign-in page…",
  "auth.login.title": "Sign in to the operations workspace",
  "auth.login.lead":
    "Enter the workspace with a development-mode identity to view leads, the review queue and activity.",
  "auth.login.devBannerTitle": "Development-mode sign-in (mock)",
  "auth.login.devBannerBody":
    "Authentication is currently provided by the backend mock provider and is for local development and testing only. The backend refuses to start with the mock provider in staging / production; this page never handles real credentials.",
  "auth.login.targetPrefix": "You will be returned to: ",
  "auth.login.redirecting": "Redirecting…",
  "auth.login.submit": "Sign in with development mode",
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

  // CF-213: split-screen brand panel on the sign-in page
  "auth.login.brandEyebrow": "ClientFlow operations workspace",
  "auth.login.brandHeadline": "Leads, review and automation in one calm workspace.",
  "auth.login.brandPointLeads": "The lead inbox gathers source, qualification state and assignee.",
  "auth.login.brandPointReviews": "The review queue collects every lead that needs human judgment.",
  "auth.login.brandPointAutomation": "Automations and activity keep every run traceable.",
  "auth.login.brandEnv": "Local development and test environment · no real credentials pass through this page",
  "auth.login.formEyebrow": "Sign in",
};

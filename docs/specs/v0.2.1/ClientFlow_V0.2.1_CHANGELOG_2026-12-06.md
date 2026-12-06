# ClientFlow V0.2.1 — Final Review Corrections

Date: 2026-12-06  
Status: Final Review correction release; V0.2 remains preserved as the prior baseline.

## Review outcome
The V0.2.1 pass corrected 14 cross-document findings. The specification package is materially more consistent and has an explicit final-review traceability sheet. This is a specification QA pass, not a Phase 1 Exit approval.

## Corrections
1. Aligned PRD AI release metrics with the canonical AI Evaluation gates; qualification agreement is descriptive only.
2. Replaced obsolete workflow-node and Assistant action descriptions in the GitHub backlog.
3. Removed the conflicting P0 notification settings page; external Slack/email notifications remain P2.
4. Made stable webhook event identity mandatory for production endpoints; missing identity is rejected and changed fingerprints conflict.
5. Distinguished bearer-token hash storage from encrypted HMAC signing-key storage.
6. Replaced raw suppression identifier storage with a tenant-scoped keyed HMAC lookup identifier.
7. Added ActionProposal and DataSubjectRequest state machines.
8. Clarified WorkflowStepAttempt per-attempt lifecycle and terminal immutability.
9. Added permission-evidence and suppression read/append API contracts.
10. Made booking stop conditions conditional on a verified first-CRM booking webhook.
11. Added a distinct Owner/Admin Emergency Outbound Pause settings surface.
12. Clarified Contact resolution versus Lead/enquiry merging.
13. Added an external-record uniqueness constraint.
14. Moved CF-034 ExternalOperation ledger from M3b to M4 so safe CRM writes cannot precede the ledger.

## Remaining open decisions (not specification defects)
- GoHighLevel pilot account and authentication mode.
- Email provider and sender identity.
- Authentication/session provider.
- Initial target jurisdictions and counsel-reviewed legal policy.
- Retention durations by data category.
- First-customer CRM field/pipeline mapping.
- Hosting region and production deployment design.

## Phase 1 Exit boundary
The package does not authorize production code implementation, production credentials, live CRM writes or real outbound sends. Phase 1 Exit remains pending repository audit evidence, owner review and explicit approval.

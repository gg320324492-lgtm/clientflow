# ClientFlow --- Database ERD and Data Model (WP5)

Version: V0.2.1\
Date: 2026-12-06\
Status: Proposed; subject to Phase 1 review

## 1. Modeling rules

-   UUID primary keys.
-   Every tenant-owned record includes `tenant_id`.
-   Use composite tenant-aware foreign keys or equivalent constraints to
    prevent cross-tenant references.
-   Store timestamps in UTC; render in workspace timezone.
-   Contact identity and lead enquiry are separate concepts: one contact
    can have many leads.
-   Source events and published workflow versions are immutable.
-   AI results are versioned snapshots; human edits are append-only
    overrides.
-   External side effects are tracked in an operation ledger.
-   JSONB is reserved for versioned graphs/provider metadata;
    query-critical fields remain normalized.

## 2. Entity inventory

  --------------------------------------------------------------------------------
  Entity                       Core fields               Notes
                               (illustrative)            
  ---------------------------- ------------------------- -------------------------
  Tenant                       id, name, slug, timezone, Workspace boundary
                               locale, status,           
                               created_at                

  User                         id, email, display_name,  Global identity
                               auth_subject, status      

  Membership                   id, tenant_id, user_id,   Unique tenant/user
                               role, status, created_at  

  IntegrationConnection        id, tenant_id, provider,  Never expose credentials
                               auth_mode,                
                               external_account_id,      
                               scopes,                   
                               encrypted_credentials,    
                               token_expires_at,         
                               health_state              

  WebhookEndpoint              id, tenant_id, source,    Inbound source endpoint
                               endpoint_key,             
                               auth_mode, secret_hash, encrypted_signing_secret,
                                idempotency_mode, source_event_id_path, status,      
                               created_at                

  Contact                      id, tenant_id,            Person/company identity
                               display_name, company,    
                               created_at, updated_at    

  ContactIdentifier            id, tenant_id,            Email/phone/external ID;
                               contact_id,               ambiguous matches require
                               identifier_type,          review
                               normalized_value, source, 
                               confidence, verified_at   

  Lead                         id, tenant_id,            Represents an enquiry,
                               contact_id, source,       not the contact itself
                               source_external_id,       
                               message_summary,          
                               lifecycle_state,          
                               qualification_state,      
                               assigned_membership_id,   
                               created_at, updated_at    

  LeadSourceEvent              id, tenant_id,            Immutable inbound event
                               endpoint_id, source,      
                               source_event_id,          
                               idempotency_key,          
                               payload_hash,             
                               encrypted_payload_ref,    
                               lead_id, received_at,     
                               processing_state          

  QualificationResult          id, tenant_id, lead_id,   Immutable AI/rule
                               source_event_id,          snapshot
                               model_provider,           
                               model_version,            
                               schema_version,           
                               policy_version,           
                               extracted_fields,         
                               confidence, category,     
                               score, rationale,         
                               evidence, created_at      

  LeadFieldOverride            id, tenant_id, lead_id,   Auditable manual
                               field_key,                correction
                               original_value,           
                               override_value,           
                               changed_by, reason,       
                               created_at                

  ReviewTask                   id, tenant_id, lead_id,   Human review queue
                               workflow_run_id,          
                               reason_code, status,      
                               assigned_to, resolution,  
                               resolved_by, resolved_at  

  QualificationPolicyVersion   id, tenant_id, version,   Immutable rules snapshot
                               rules_json, published_by, 
                               published_at              

  CommunicationPolicyVersion   id, tenant_id, version,   Consent, hours, caps,
                               policy_json,              stop rules
                               published_by,             
                               published_at              

  SuppressionEntry             id, tenant_id,            Tenant/channel-specific
                               contact_id,               suppression
                               identifier_type,          
                               identifier_hash,         
                               channel, suppression_scope, suppression_source, reason,          
                               evidence_ref, created_at, 
                               expires_at                

  WorkflowDefinition           id, tenant_id, key, name, Logical automation
                               status, active_version_id 

  WorkflowVersion              id, tenant_id,            Immutable after publish
                               workflow_id,              
                               version_number,           
                               graph_json, checksum,     
                               status, published_at,     
                               published_by              

  WorkflowRun                  id, tenant_id,            One execution
                               workflow_id,              
                               workflow_version_id,      
                               lead_id, source_event_id, 
                               state, correlation_id,    
                               started_at, finished_at   

  WorkflowStepRun              id, tenant_id, run_id,    Per-node execution
                               node_id, node_type,       
                               state, attempt_count,     
                               input_summary,            
                               output_summary,           
                               error_code, started_at,   
                               finished_at               

  ExternalOperation            id, tenant_id, run_id,    Side-effect ledger
                               step_run_id,              
                               integration_id, provider, 
                               operation_type,           
                               idempotency_key,          
                               request_fingerprint,      
                               external_id, state,       
                               attempt_count,            
                               last_error_code           

  CommunicationAttempt         id, tenant_id, lead_id,   Message intent and
                               run_id,                   delivery state
                               policy_version_id,        
                               channel, template_id,     
                               recipient_ref,            
                               provider_message_id,      
                               state, scheduled_at,      
                               sent_at, delivered_at     

  LeadActivityEvent            id, tenant_id, lead_id,   User-facing timeline
                               run_id, actor_type,       
                               actor_id, event_type,     
                               summary, metadata,        
                               occurred_at               

  AuditEvent                   id, tenant_id,            Security/admin audit
                               actor_type, actor_id,     
                               action, resource_type,    
                               resource_id, outcome,     
                               metadata, occurred_at     

  OutboxEvent                  id, tenant_id,            Transactional queue
                               aggregate_type,           outbox
                               aggregate_id, event_type, 
                               payload_ref, status,      
                               available_at,             
                               published_at              
  --------------------------------------------------------------------------------

## 3. ER diagram

``` mermaid
erDiagram
    TENANT ||--o{ MEMBERSHIP : has
    USER ||--o{ MEMBERSHIP : joins
    TENANT ||--o{ INTEGRATION_CONNECTION : owns
    TENANT ||--o{ WEBHOOK_ENDPOINT : owns
    TENANT ||--o{ CONTACT : owns
    CONTACT ||--o{ CONTACT_IDENTIFIER : has
    CONTACT ||--o{ LEAD : submits
    TENANT ||--o{ LEAD : owns
    LEAD ||--o{ LEAD_SOURCE_EVENT : receives
    LEAD ||--o{ QUALIFICATION_RESULT : evaluated_by
    LEAD ||--o{ LEAD_FIELD_OVERRIDE : corrected_by
    LEAD ||--o{ REVIEW_TASK : reviewed_in
    TENANT ||--o{ QUALIFICATION_POLICY_VERSION : configures
    TENANT ||--o{ COMMUNICATION_POLICY_VERSION : configures
    TENANT ||--o{ SUPPRESSION_ENTRY : maintains
    TENANT ||--o{ WORKFLOW_DEFINITION : owns
    WORKFLOW_DEFINITION ||--o{ WORKFLOW_VERSION : versions
    WORKFLOW_VERSION ||--o{ WORKFLOW_RUN : executes
    LEAD ||--o{ WORKFLOW_RUN : triggers
    WORKFLOW_RUN ||--o{ WORKFLOW_STEP_RUN : contains
    WORKFLOW_STEP_RUN ||--o{ EXTERNAL_OPERATION : creates
    INTEGRATION_CONNECTION ||--o{ EXTERNAL_OPERATION : used_by
    WORKFLOW_RUN ||--o{ COMMUNICATION_ATTEMPT : initiates
    LEAD ||--o{ COMMUNICATION_ATTEMPT : receives
    LEAD ||--o{ LEAD_ACTIVITY_EVENT : records
    TENANT ||--o{ AUDIT_EVENT : records
    TENANT ||--o{ OUTBOX_EVENT : publishes
```

## 4. Critical constraints and indexes

1.  `membership(tenant_id, user_id)` unique.
2.  `workflow_version(workflow_id, version_number)` unique.
3.  `external_operation(tenant_id, idempotency_key)` unique.
4.  `lead_source_event(tenant_id, endpoint_id, idempotency_key)` unique
    when an idempotency key is supplied.
5.  Index leads by `(tenant_id, created_at DESC)`,
    `(tenant_id, qualification_state)`,
    `(tenant_id, assigned_membership_id)`.
6.  Index runs by `(tenant_id, state, started_at DESC)` and
    `(tenant_id, lead_id)`.
7.  Index review tasks by `(tenant_id, status, created_at)`.
8.  Index outbox by `(status, available_at)`.
9.  Never deduplicate different leads solely on matching email/phone.
    Contact matching and lead-event deduplication are separate.
10. Enforce tenant consistency on all relationships.

## 5. Dedupe semantics

-   **Event idempotency:** same source event key → same
    `LeadSourceEvent` and no second workflow run.
-   **Contact resolution:** matching email/phone may link to an existing
    Contact; if ambiguous, create a review task.
-   **Lead dedupe:** same event is the same lead event. A new enquiry
    from an existing Contact is a new Lead unless an explicit source
    external ID or configured duplicate rule establishes that it is the
    same enquiry.
-   Never use a payload hash alone as a universal identity key;
    legitimate separate form submissions can have identical content.

------------------------------------------------------------------------

## V0.2 Normative Data Model Additions

This section is authoritative and supersedes any implication that the
V0.1 entity inventory is complete.

### `CommunicationPermissionEvidence` (append-only)

Fields: `id`, `tenant_id`, nullable `contact_id`, nullable `lead_id`,
nullable `source_event_id`, `recipient_identifier_type`,
`recipient_identifier_ref`, `recipient_jurisdiction`, `recipient_type`,
`channel`, `message_purpose`, `permission_status`, `permission_source`,
`captured_at`, `evidence_reference`, `notice_version`,
`policy_jurisdiction`, `policy_version`, `customer_attested_by`,
`created_at`. - `message_purpose`:
`requested_response | service_administrative | marketing`. -
`permission_status`:
`unknown | consented | requested_response | soft_opt_in_claimed | not_required_claimed | withdrawn | objected`. -
Evidence is append-only; a change creates a new evidence record/event
rather than silently rewriting history. - AI output cannot set legal
purpose, permission status or lawful basis.

### `ExternalRecordMapping`

Fields: `id`, `tenant_id`, `integration_id`, `internal_entity_type`,
`internal_entity_id`, `external_object_type`, `external_record_id`,
`mapping_version`, `sync_state`, `last_synced_at`, `created_at`,
`updated_at`. Constraints: unique
`(tenant_id, integration_id, internal_entity_type, internal_entity_id, external_object_type)`;
provider external IDs are tenant/integration scoped. Do not store
opportunity/deal IDs as Contact identifiers.

### `WorkflowStepAttempt` (append-only)

Fields: `id`, `tenant_id`, `workflow_step_run_id`, `attempt_number`,
`state`, `started_at`, `finished_at`, `external_operation_id`,
`provider_request_id`, `safe_error_code`, `input_summary_ref`,
`output_summary_ref`, `created_at`. Constraint: unique
`(tenant_id, workflow_step_run_id, attempt_number)`. `WorkflowStepRun`
is the logical step/current aggregate; attempts preserve each execution.

### `ActionProposal`

Fields: `id`, `tenant_id`, `actor_membership_id`, `action_type`,
`target_type`, `target_id`, `scope_json`, `payload_fingerprint`,
`status`, `confirmation_token_hash`, `expires_at`, `confirmed_by`,
`confirmed_at`, `cancelled_at`, `result_reference`, `created_at`.
Statuses:
`proposed | confirmed | cancelled | expired | executing | completed | rejected`.
Store only a hash of a single-use confirmation token. Revalidate
permission and state when confirming.

### `DataSubjectRequest` (public-launch capability)

Fields: `id`, `tenant_id`, `request_type`, `subject_reference`,
`requester_reference`, `verification_state`, `scope_json`, `status`,
`received_at`, `deadline_at`, `assigned_to`, `completion_evidence_ref`,
`completed_at`. For a controlled pilot, requests may be handled through
a documented, access-controlled manual runbook; productized request
tracking/export/delete APIs are a public-launch gate.

### `LeadOperationalSummary` (derived read model, not a second source of truth)

Expose `crm_sync_state`, `follow_up_state`, last sync/send timestamps
and current unresolved action by deriving from `ExternalOperation`,
`CommunicationAttempt` and policy events. If materialized, rebuild it
from source events/ledger. Never allow independent user PATCH of derived
states.

### `SuppressionEntry` V0.2 fields

Add `suppression_scope`, `suppression_source`, `suppressed_at`,
`policy_version`, and a minimal `identifier_hash`/token where needed. It
must not cascade-delete with a Lead or Contact if doing so would permit
prohibited re-contact. Document the legal basis and retention period for
retained suppression records.

## 7. V0.2 Relationship and constraint additions

``` mermaid
erDiagram
    TENANT ||--o{ COMMUNICATION_PERMISSION_EVIDENCE : records
    CONTACT o|--o{ COMMUNICATION_PERMISSION_EVIDENCE : relates_to
    LEAD o|--o{ COMMUNICATION_PERMISSION_EVIDENCE : relates_to
    INTEGRATION_CONNECTION ||--o{ EXTERNAL_RECORD_MAPPING : maps
    WORKFLOW_STEP_RUN ||--o{ WORKFLOW_STEP_ATTEMPT : attempts
    ACTION_PROPOSAL }o--|| MEMBERSHIP : proposed_by
    TENANT ||--o{ ACTION_PROPOSAL : owns
    TENANT ||--o{ DATA_SUBJECT_REQUEST : tracks
```

Additional constraints: 1. `CommunicationPermissionEvidence` is
append-only; all references are tenant-consistent. 2.
`ExternalRecordMapping` unique key:
`(tenant_id, integration_id, internal_entity_type, internal_entity_id, external_object_type)`.
3. `WorkflowStepAttempt` unique key:
`(tenant_id, workflow_step_run_id, attempt_number)`. Create one row per attempt; its state may advance while that attempt is executing, but terminal attempt records are immutable and every retry creates a new attempt row. 4. `ActionProposal` confirmation token is stored as a hash,
expires, is single-use and cannot be replayed. 5. `SuppressionEntry`
must not cascade-delete with Lead/Contact if that would permit
re-contact. Use a minimal suppression identifier and documented
retention basis. 6. `LeadOperationalSummary` is a rebuildable
projection, not an independent writable source of truth. 7.
`DataSubjectRequest` is a public-launch capability; pilot manual
processing requires an access-controlled runbook and audit evidence.


---

## 8. V0.2.1 Final Review data-integrity corrections

### WebhookEndpoint authentication and event identity
Add/confirm these fields on `WebhookEndpoint`:
- `auth_mode`: `bearer_token | hmac_sha256`.
- `secret_hash`: used only for bearer-token verification.
- `encrypted_signing_secret`: used for HMAC verification and encrypted with the application/KMS key; it is never returned to the client.
- `idempotency_mode`: `header | payload_field`.
- `source_event_id_path`: required when `idempotency_mode=payload_field`.

An endpoint cannot be marked production-ready unless a stable source event identity is configured and replay tests pass. HMAC verification requires access to the original signing secret, so a one-way hash is not sufficient for HMAC. Bearer tokens should be stored as a one-way hash.

### SuppressionEntry privacy
The canonical suppression record stores `identifier_hash` (prefer a tenant-scoped keyed HMAC of the normalized recipient identifier), not raw `identifier_value`. Keep `identifier_type`, `channel`, `suppression_scope`, `suppression_source`, `reason`, `evidence_ref`, `suppressed_at`, `policy_version` and legally required expiry/retention metadata. Restrict lookup to the send-time policy service.

### ExternalRecordMapping uniqueness
In addition to the internal mapping uniqueness key, enforce unique `(tenant_id, integration_id, external_object_type, external_record_id)` where provider semantics permit. This prevents one external object from being silently mapped to multiple internal records.

### Attempt record semantics
`WorkflowStepAttempt` is an append-per-attempt history. A single attempt row may transition from `started` to a terminal result while executing; once terminal, it is immutable. Retrying creates a new row with the next attempt number. Do not overwrite or erase previous attempts.

### Explicit inventory additions
`CommunicationPermissionEvidence`, `ExternalRecordMapping`, `WorkflowStepAttempt`, `ActionProposal` and `DataSubjectRequest` are first-class entities as defined above. `LeadOperationalSummary` remains a rebuildable projection, not a writable source of truth.

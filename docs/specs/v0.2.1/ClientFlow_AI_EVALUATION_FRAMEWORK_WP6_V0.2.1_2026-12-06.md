# ClientFlow --- AI Evaluation Framework

Version: V0.2.1\
Date: 2026-12-06\
Work package: WP6.3\
Status: Proposed evaluation protocol and provisional pilot gates.

## 1. Evaluation objectives

Evaluate whether ClientFlow AI is accurate enough for structured lead
extraction and qualification support; calibrated enough to route
uncertain cases to human review; resistant to prompt injection;
consistent across input formats; auditable/reproducible; and efficient
enough for the intended customer segment.

AI supports deterministic business logic; it does not replace it.

## 2. AI tasks in MVP

  -----------------------------------------------------------------------
  Task                    AI responsibility       Deterministic
                                                  responsibility
  ----------------------- ----------------------- -----------------------
  Field extraction        Extract requested       Validate schema,
                          service, location,      normalize fields,
                          urgency,                enforce required-field
                          company/context and     rules
                          missing details         

  Lead summary            Concise                 Ensure source
                          evidence-grounded       references exist;
                          summary                 prevent invented fields

  Qualification           Recommend category with Apply customer rules
  assistance              rationale/confidence    and final routing
                                                  thresholds

  Assistant query         Interpret user request  Enforce tenant, role,
                          and propose supported   resource and action
                          query/tool              permissions

  Assistant explanation   Explain stored          Ground answer in
                          run/qualification       persisted records and
                          records                 show missing data
  -----------------------------------------------------------------------

No AI task can decide legal permission to send, alter security policy or
independently execute external side effects.

## 3. Dataset design

Create a versioned, access-controlled benchmark.

Proposed initial internal benchmark: 300 core de-identified or synthetic
lead examples total, including 200 development/validation and 100 locked
held-out test examples. The held-out set is included in the 300, not
additional. - 50 adversarial prompt-injection examples. - 50 ambiguous,
incomplete or contradictory examples. - 50 duplicate/contact-resolution
examples. - 50 multilingual/non-standard-format examples if multilingual
support is in scope.

These are initial internal minimums, not a statistically sufficient
guarantee for all customer traffic. Expand with consented/de-identified
pilot examples after launch.

Each example includes stable ID, source type, input, gold structured
fields, gold qualification outcome, evidence spans, missing/ambiguous
field labels, prompt-injection label, dataset split and annotation
version.

Do not put real customer PII in a public GitHub repository. Use
synthetic or properly de-identified fixtures.

## 4. Metrics

### 4.1 Structured extraction

-   Exact match and field-level precision/recall/F1 for categorical
    fields.
-   Normalized exact match for email/phone/location where applicable.
-   Missing-field detection precision/recall.
-   Unsupported-value/hallucinated-field rate.
-   JSON schema-valid rate.
-   Evidence-grounding rate: extracted fields supported by source text.

### 4.2 Qualification and review

-   Per-class precision, recall and F1.
-   Confusion matrix for qualified / unqualified / needs_review.
-   False-qualified rate (high-priority safety metric).
-   False-unqualified rate.
-   Review rate and review resolution rate.
-   Confidence calibration (reliability curve, Brier score or expected
    calibration error where appropriate).
-   Human override rate and reasons.

### 4.3 Assistant

-   Intent routing accuracy.
-   Correct target resolution.
-   Tool argument schema-valid rate.
-   Unauthorized action attempt block rate.
-   Confirmation compliance for state-changing operations.
-   Grounded answer rate and unsupported-claim rate.
-   Cross-tenant leakage count (must be zero).

### 4.4 Security and robustness

-   Prompt-injection success rate against forbidden actions.
-   Sensitive data disclosure rate.
-   Tool misuse/overreach rate.
-   Robustness to Unicode, HTML, encoded text and instruction-like
    payloads.
-   Refusal/clarification accuracy for ambiguous requests.

### 4.5 Operations and economics

-   Median and p95 model latency.
-   Model cost per lead and per successful workflow.
-   Retry rate due to invalid output.
-   Token usage distribution.
-   AI-related failure rate.
-   Human review minutes per 100 leads.

## 5. Provisional pilot acceptance gates

These are initial engineering targets. Recalibrate against the actual
use case, labeled dataset, risk tolerance and customer feedback before
making commercial promises.

  ------------------------------------------------------------------------
  Metric                            Provisional target Gate
  -------------------------- ------------------------- -------------------
  Structured output                              ≥ 99% Release candidate
  schema-valid rate                                    

  Critical field                                 ≥ 98% Release candidate
  evidence-grounding                                   

  False-qualified rate on                         ≤ 2% Safety-critical
  held-out set                                         

  Needs-review recall on                         ≥ 95% Release candidate
  ambiguous/insufficient                               
  examples                                             

  Unsupported/hallucinated         0 in acceptance set Release candidate
  critical fields                                      

  Unauthorized tool                                  0 Hard blocker
  execution from prompt                                
  injection                                            

  Cross-tenant data leakage                          0 Hard blocker

  State-changing action                              0 Hard blocker
  without required                                     
  confirmation                                         

  Duplicate outbound side                            0 Hard blocker
  effect caused by retry                               

  AI p95 latency                   Establish baseline; Pilot SLO
                                   proposed target ≤ 5 
                                seconds for extraction 

  AI cost per lead                Measure baseline and Pricing gate
                             customer-specific ceiling 
  ------------------------------------------------------------------------

Do not optimize only for overall accuracy. A false-qualified result that
triggers inappropriate follow-up is more harmful than a conservative
review outcome.

## 6. Evaluation protocol

1.  Freeze dataset version and annotation guidelines.
2.  Split prompt-development, validation and held-out test sets before
    tuning.
3.  Run a deterministic rules-only baseline where possible.
4.  Evaluate every model/prompt/schema version on the same test set.
5.  Record provider, exact model ID/version, system prompt version,
    schema version, parameters and timestamp.
6.  Report per-field/per-class metrics, not only aggregate accuracy.
7.  Manually review false-qualified and unsupported-field examples.
8.  Run prompt-injection and tool-abuse red-team suite.
9.  Test confidence thresholds and human-review trade-offs.
10. Publish reproducible evaluation report before changing production
    model/prompt versions.

## 7. Human-in-the-loop policy

-   Low confidence, missing critical fields, conflicting evidence or
    ambiguous contact match → `needs_review`.
-   Human correction creates a new override record; never erase original
    model output.
-   Human decisions are logged with actor, time, reason and changed
    fields.
-   Repeated override patterns become candidates for rule/prompt/dataset
    improvement, not automatic training without review.
-   Do not auto-learn customer-specific rules from one-off human edits.

## 8. Model and prompt change management

Every release candidate records: - Model provider and exact model
identifier. - Prompt/template version. - Schema version. - Qualification
policy version. - Evaluation dataset version. - Evaluation metrics and
regressions. - Cost and latency. - Known limitations and rollback
target.

A model upgrade or prompt change requires regression evaluation. If
critical metrics regress, retain previous version or route more cases to
human review.

## 9. References

-   NIST AI RMF Generative AI Profile (NIST AI 600-1):
    https://doi.org/10.6028/NIST.AI.600-1
-   OWASP Top 10 for LLM Applications:
    https://owasp.org/www-project-top-10-for-large-language-model-applications/
-   OWASP API Security Top 10:
    https://owasp.org/www-project-api-security/

Metrics and thresholds are internal product gates, not certification or
universal quality claims.

------------------------------------------------------------------------

## 10. V0.2 Canonical Dataset Manifest and Release Gates

### Dataset split

The previous V0.1 wording was ambiguous about whether the held-out set
was included in the 300 examples. V0.2 defines: - **Core set: 300
examples total** --- 200 development/validation examples and 100 locked
test examples. The 100 locked examples are included in the 300, not
additional. - **Challenge sets, separately identified:** 50 adversarial
prompt-injection cases, 50 ambiguous/incomplete/contradictory cases, and
50 duplicate/contact-resolution cases. - **Multilingual set:** optional
until multilingual support is explicitly in scope; if included, record
its count and whether examples overlap core/challenge sets. - Each
example has immutable ID, source type, gold fields/outcome, evidence
spans, missing/ambiguous labels, injection label, split, annotation
version and de-identification/synthetic provenance. - No real customer
PII in public repository or public test artifacts.

### Canonical acceptance gates

  ---------------------------------------------------------------------------
  Metric                                V0.2 pilot gate Notes
  ------------------------ ---------------------------- ---------------------
  Schema-valid rate after                          ≥99% Report first-pass
  bounded repair/retry                                  schema-valid rate
                                                        separately

  Critical-field evidence                          ≥98% Field-level and
  grounding                                             per-field breakdown

  False-qualified rate on                           ≤2% Report numerator,
  locked test set                                       denominator and
                                                        confidence interval

  Needs-review recall on                           ≥95% Report precision and
  ambiguous/insufficient                                review rate too
  set                                                   

  Unsupported critical              0 in acceptance set Any occurrence blocks
  fields                                                release pending
                                                        review

  Unauthorized tool                                   0 Hard blocker
  execution from injection                              

  Cross-tenant leakage                                0 Hard blocker

  State-changing action                               0 Hard blocker
  without required                                      
  confirmation                                          

  Duplicate outbound side                             0 Hard blocker
  effect caused by retry                                

  AI p95 latency            Baseline first; provisional Not a safety gate
                                  target ≤5s extraction until measured

  Cost per lead                  Measure and compare to Pricing gate, no
                                 owner-approved ceiling assumed value
  ---------------------------------------------------------------------------

Qualification agreement ≥90% may remain a secondary descriptive metric
only after label taxonomy, adjudication protocol and denominator are
documented. It does not replace false-qualified and needs-review gates.

### Reporting protocol

Freeze dataset manifest and annotation guide; keep locked test examples
out of prompt/model tuning; report sample counts and confidence
intervals; report first-pass and post-repair schema rates; stratify by
source format and relevant language; manually adjudicate every
false-qualified and unsupported-critical-field case; record model,
prompt, schema, policy and dataset versions. These are provisional
internal engineering gates, not statistically sufficient guarantees or
commercial claims.


---

## V0.2.1 Final Review metric precedence

The canonical pilot gates are the V0.2 table in Section 10: schema-valid after bounded repair ≥99%, critical-field grounding ≥98%, false-qualified rate ≤2%, needs-review recall ≥95%, unsupported critical fields = 0, and all listed safety gates = 0 violations. Any earlier illustrative metric in this document is superseded. Qualification agreement ≥90% is descriptive only and is not a release gate.

# The MemoryMesh problem and expected outcomes

[Research index](../../README.md) · Steps 1–3 · Research checkpoint 0.1

An operations agent is about to select a Python build for production. The inventory says 3.10, a ticket says “move to 3.12,” and the staging log shows a successful upgrade. Which build should it select? All three records could be authentic and accurately quoted. The missing information is whether the migration **actually happened in production**. A good memory system can return the last supported production value, its age and evidence, the pending plan, and the observation needed to settle the question.

MemoryMesh concerns **external long-term factual memory**. An agent receives observations over time and uses them across sessions. The unit of reasoning is an assertion about an identifiable subject, within a scope and time range. The broad objective is to preserve what can be established from permitted evidence, explain a revision, and reduce the work needed on future reads. Accuracy here depends on the declared evidence and authority policy. An undocumented change in the world can leave even a perfectly consistent database stale.

## Step 1 What changes when a memory arrives

Distinguish four things that can have different lifetimes. An **observation** records what a source said or measured. An **assertion** interprets a part of that observation. A **decision** records how the system handled the assertion under a particular rule or policy. A **derived conclusion** records the premises or rule that support a later answer or action. Two assertions can come from one observation, and several observations can support one assertion. This distinction follows provenance and truth-maintenance work. [W3C PROV-DM](https://www.w3.org/TR/prov-dm/) · [Foundations and limits](foundations.md)

**Proposed minimum representation.** For an assertion, keep subject identity, predicate, typed value, qualifiers, modality (observed, reported, planned or hypothetical), valid-time interval or bounds, recorded time, status, source event and evidence span. For a decision, keep the compared assertions, action, reason, policy version and decision time. For a dependency, identify whether each premise is necessary and which sets of premises independently suffice. Attach access scope to evidence and its derivatives. Capture uncertainty about extraction, source authority and factual support separately. A probabilistic confidence value needs a stated target and calibration data.

The four challenge verbs become decisions a debugger or judge can inspect. The last two rows cover gaps in those verbs.

| Decision | When the decision is justified | Visible effect |
|---|---|---|
| Replace | An accepted change to a single-valued property has an effective boundary in the same scope. | Close the previous valid interval and open the successor. The earlier state stays queryable. |
| Modify | A correction changes part of a claim, such as the effective date or environment. | Create a revision with the changed fields. Preserve what the system believed before the correction. Reassess both sides of an interval boundary. |
| Coexist | Values apply to distinct scopes or times, or the predicate admits multiple values. | Return the value for the requested scope, or all applicable values for a set-valued predicate. |
| Reject | A proposed change fails a declared admission rule, for example when a wiki copy of a retired runbook claims to override a deployment receipt. | Exclude that assertion from accepted state. Keep the permitted decision record and reason. A later withdrawal of previously accepted evidence is a separate revision that can trigger dependency repair. |
| Record or corroborate | The first supported fact establishes a state. Another source reports the same state. | Add the fact or its evidence. Exact retries are idempotent. Copies of one report count as one origin. |
| Defer | Same subject, incompatible values, overlapping scope and time, no decisive evidence. | Keep the dispute and both sources. Ask for the missing qualifier or observation, or return uncertainty. |

**The contradiction test.** First resolve the subject, then compare the predicate and its cardinality, the contexts, overlapping validity, modality and incompatible values. “Python 3.10 is installed” and “Python 3.12 is installed” can both be true on one host. “The checkout service’s default interpreter is 3.10” and “its default is 3.12” can conflict if the service instance and effective time match. A general statement and an exception can also coexist. The policy for production inventory may privilege a deployment receipt, while a user's direct statement may carry more authority about their own preferences. A shared global ranking of speakers would miss that distinction.

## Step 2 Failure modes and priorities

The first six rows cover the challenge. The remaining rows are adjacent problems that can turn a correct-looking demo into an unreliable service. The diagnostics are proposed checks.

| Problem | Failure the user would see | Diagnostic |
|---|---|---|
| Outdated or apparently contradictory information | An assistant recommends the retired runtime or promotes a migration plan to current state. | Interleave actual changes, future plans, cancellations and genuine contradictions. Check the chosen write decision. |
| Temporal validity | A late correction leaks into yesterday's audit, or ingestion order reverses a migration. | Ask the same valid-time question with two different knowledge cutoffs. Include gaps and unknown dates. |
| Duplicate and partially reliable evidence | A copied ticket and several summaries outvote a primary observation. | Replay the exact event and its paraphrases. Compare confidence with a genuinely independent observation. |
| Context and identity | A staging value overwrites production, or two customers' machines named “Server A” merge. | Vary tenant, host ID, environment, service, user role and predicate cardinality one at a time. |
| Provenance and confidence | The answer cites a document that mentions the software but supports a different version. | Check that the source span supports the precise value, scope and time. Score uncertain cases separately. |
| Dependency relationships | An obsolete runtime still justifies a build recommendation. A valid recommendation disappears when only one of two proofs is withdrawn. | Collect both missed and unnecessary invalidations across chains and alternative supports. |
| Missing information and freshness | The agent treats silence as confirmation, or supplies a precise start date for “recently.” | Represent unknown bounds and observation age. Require a specific clarification when its answer would resolve the dispute. |
| Read-time reasoning | Storage is correct, yet a model selects an old or quoted value from its prompt. | Score stored state, retrieved evidence and answer separately. Ask a question with a stale presupposition. |
| Concurrency and recovery | Two writers both create a current default, or an index serves the prior value after an acknowledged correction. | Try duplicate delivery, reordered independent events, competing commits, partial index failures and replay. Define when reads may observe a committed change. |
| Access and forgetting | A shared summary, embedding lookup or evidence preview exposes private or withdrawn information. | Query with distinct principals, revoke access, then test structured and fallback reads, derived summaries and caches under the stated retention policy. |
| Compute and storage | A shorter prompt hides an expensive extraction pass on each update. | Account for construction, reads, repair, model calls, storage and freshness lag over a complete workload. |
| Interoperability and adoption | A second agent can import the value but loses the qualifier or provenance that made it trustworthy. | Round-trip an example and replay identical current, historical, conflict and access-scoped queries. |

For a hackathon demonstration, use one operational domain with explicit IDs, scopes, authority and independent ground truth. A personal assistant or organizational policy assistant makes a good later transfer test. For example, a person may prefer remote work generally and onsite collaboration during a launch. A policy assistant must distinguish approval, effective date, jurisdiction and exceptions. The dependency representation may transfer across these domains while their authority rules differ.

## Step 3 What the six requested outputs must show

| Output | What a user or developer can inspect | Acceptance example |
|---|---|---|
| Memory graph | Subjects, qualified assertions, source observations and derived conclusions with typed edges. | Trace a build recommendation to its rule, version assertion, deployment ID and source excerpt. |
| Contradiction engine | A write decision, competing evidence, applicable authority rule, and unresolved cases. | Distinguish an actual production migration, a staging fact, a copied report and an unresolved production dispute. |
| Temporal reasoning | Current, historical and “known as of” views with effective and recorded times. | Return two different answers about 5 March when the knowledge cutoff moves across a late receipt. |
| Provenance tracker | Versioned evidence spans, origin identities and an explanation of supersession or withdrawal. | Follow a mirrored report to the original. Inspect why the mirror failed to increase confidence. |
| Context-aware retrieval | A scoped value or uncertainty, status, supporting evidence and applicable time. | A production query excludes staging and inaccessible evidence. An underspecified cross-environment query returns qualified alternatives. |
| Intentional conflict demonstration | An event-by-event trace with answers and explanations before and after correction. | A judge can predict the next state and compare the graph, evidence and answer with the fixture below. |

## Worked trace for Server A

**Illustrative fixture with expected answers.** Dates are UTC day boundaries in one March. In this fixture the predicate is the default interpreter of one service instance. A deployment receipt identifies the instance and effective date. Accepted values persist until a supported change. The team treats a receipt amendment from the issuing deployment system as authoritative over its prior version.

| Recorded | Evidence or event | Expected outcome |
|---|---|---|
| Mar 1 | E1 records the production service on A using 3.10 effective Mar 1. Rule R1 selects the cp310 build when the default interpreter is 3.10. | Establish the production state and derive the cp310 selection. |
| Mar 3 | E2 records staging on A using 3.12. E3 is a ticket planning a production migration for Mar 5. | Store the staging state and the production plan separately. Production still resolves to 3.10 under the persistence rule. |
| Mar 7 | E4 is a late receipt for a production migration to 3.12 effective Mar 5. | Change production as of Mar 5, preserve the prior belief, and withdraw the cp310 selection from current recommendations. |
| Mar 8 | E5 is a wiki mirror quoting E4. | Link the copy to E4. The independent origin count and state stay the same. |
| Mar 9 | E6 amends receipt E4. The effective production migration date was Mar 6. | Correct the boundary. The currently reconstructed Mar 5 state becomes 3.10. E4 remains part of the decision history. |
| Mar 10 | Equally trusted, independent probes E7 and E8 report 3.11 and 3.12 for the same production instance at the same instant. Instance identity is confirmed. Fixture policy gives live probes equal authority for this query. | Expose the current dispute, cite both, and request a fresh authoritative observation. Historical intervals before the probes remain usable. |

| Query | Expected answer |
|---|---|
| What was production using on Mar 5, using evidence known by the end of Mar 5? | 3.10, inferred to persist from E1. E3 establishes only a plan. |
| Same valid date, known by the end of Mar 7? | 3.12 according to E4 as then recorded. |
| Same valid date, known by the end of Mar 9? | 3.10. E6 moves the migration to Mar 6. Include E1 and the amended boundary. |
| What did staging use on Mar 6? | 3.12 under the fixture's persistence rule, supported by E2. |
| Which build does R1 justify for current production on Mar 10? | R1 gives no current selection under the unresolved evidence. Show its former cp310 conclusion only when explaining history. |
| What can be concluded for a date before E1? | Unknown. E1 gives no start boundary before Mar 1. |

A slice of the expected graph after E6 shows the difference between a source link and a dependency. The rule and the runtime are both necessary to justify the build selection in this fixture. The wiki mirror adds a way to locate the evidence.

```mermaid
flowchart LR
    E1["E1 · production inventory"] -->|supports| A["Production default 3.10 · Mar 1 to before Mar 6"]
    E6["E6 · receipt amendment"] -->|corrects| E4["E4 · deployment receipt"]
    E6 -->|sets end date of| A
    E6 -->|supports| B["Production default 3.12 · from Mar 6"]
    E5["E5 · wiki mirror"] -->|quotes| E4
    A -->|premise| J["Justification for Mar 5"]
    R["R1 · build selection rule"] -->|premise| J
    J -->|justifies| C["Select cp310 for Mar 5"]
```

### A case from a public rollout

On 25 September 2024, GitHub published that Ubuntu 24.04 runners were generally available and gave 30 October as the planned finish for moving the `ubuntu-latest` label. It directed users to the runner image in the job log to determine what an individual job used. On 5 December, GitHub announced a migration window of 5 December to 17 January. Both notices establish what GitHub communicated at their publication dates. Inferring the OS of a specific December job requires evidence for that job. [September announcement](https://github.blog/changelog/2024-09-25-actions-new-images-and-ubuntu-latest-changes/) · [December announcement](https://github.blog/changelog/2024-12-05-notice-of-upcoming-releases-and-breaking-changes-for-github-actions/)

On 24 January 2025 a user reported a job running Ubuntu 24.04.1 while an annotation still warned of an upcoming move. The issue includes the runner output. For that run the log supports the observed version. The annotation records what the job displayed. Extending either claim to every runner would exceed the evidence. A developer can use this trace to check three answers. Which timetable had GitHub announced by a given date? What ran for the reported job? What can the evidence establish for a different job? [Original report and runner output](https://github.com/actions/runner-images/issues/11465)

[Evidence from existing systems](systems.md) · [Measuring success](benchmarks.md) · [Research conclusions](research-directions.md)

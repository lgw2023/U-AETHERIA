# Decision-Making and Design Proposals

## When a proposal is required

Open a design proposal before implementing changes that affect:
- public API or event schema;
- database identity, migrations, memory semantics or deletion;
- permissions, device pairing or external data transfer;
- DSH execution and tool approval;
- Live2D/asset package compatibility;
- platform support or release distribution;
- license, governance or content policy.

## Proposal format

1. Problem and user impact.
2. Current behavior and supporting evidence.
3. Proposed decision.
4. Alternatives and trade-offs.
5. Security/privacy/licensing impact.
6. Migration and backward compatibility.
7. Test and acceptance criteria.
8. Unresolved questions.

## Decision authority

The Founder makes final project decisions under the Founder-led governance model. Accepted decisions are recorded as ADRs. A substantive change to an accepted decision requires an explicit superseding decision and preserved history. Correcting a broken reference, distinguishing a proposal from a confirmed decision, or aligning a derivative document with its existing source does not create a new product decision. Unresolved alternatives remain in [Open Decisions](../implementation/open-decisions.md); the [documentation coordination rules](../implementation/documentation-coordination.md) identify the authoritative source and affected documents.

## Conflict of interest

If a report concerns the Founder or the person normally responsible for moderation, an independent reviewer should be appointed before public community operations begin. The project currently has not appointed such a reviewer; this is a launch-readiness item.

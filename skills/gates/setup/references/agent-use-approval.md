# Agent use approval and QMS software validation

Confirm the use of an AI agent on this product is approved under your QMS: the tool, the model and its version, where code and records are processed, and how agent output is reviewed. Ask the QA/RA owner whether the agent counts as software used in the QMS that must be validated for its intended use (ISO 13485 4.1.6) or as a development tool controlled another way; the agent never makes that decision.

In the US, FDA's Computer Software Assurance guidance (final, 3 February 2026, aligned with the QMSR) describes one risk-based way to do that validation: establish the intended use (direct use in the QMS, such as maintaining a quality record, or use that supports it), identify the reasonably foreseeable failures, decide whether a failure is high process risk, and scale the assurance activities and objective evidence to that risk. The guidance is nonbinding. Its process-risk analysis is separate from the device risk analysis under ISO 14971, and it does not cover verification or validation of device software functions, which stay with design controls.

Record the answer, who gave it, and the validation reference: intended use, pinned tool and model versions, how output is reviewed, what triggers revalidation. A validation still in progress is recorded as open; work may start, and `release` stops until it is complete. Record the approval reference for agent use, or stop. Fill [AGENT-VALIDATION-TEMPLATE.md](../AGENT-VALIDATION-TEMPLATE.md) or point to your own equivalent.

*Done when:* An approval reference for agent use and the QA/RA owner's answer are recorded, or setup stops.

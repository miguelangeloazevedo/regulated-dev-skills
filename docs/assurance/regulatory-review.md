# Regulatory review

These are declarations, not authenticated decisions or product certification.

Generated from [the source register](../../assurance/regulatory-review.json). Structural checks do not authenticate the underlying evidence.

## Review coverage

```json
{
  "purpose": "Priority review inventory, not exhaustive regulatory mapping or completed expert review.",
  "unreviewed": [
    "Independent human review of all entries",
    "Jurisdiction-specific pathways and changing overlays",
    "Complete clause-by-clause lifecycle mapping",
    "Real-product applicability and validation",
    "Named reviewer competence dossier acceptance"
  ]
}
```

## qualification-and-classification

**State:** declared

Qualify each software/module by intended purpose and applicable jurisdiction before assigning device or IEC software safety classifications. EU device risk class and IEC software safety class are different decisions.

**Basis:** interpretation

**Jurisdictions:** [&#x27;EU&#x27;, &#x27;US&#x27;]

**Content bindings:**

```json
[
  {
    "path": "skills/gates/intake/SKILL.md",
    "sha256": "15078287ae7398b8820dbf4b8f048b91efbfa03860ea2d99726a31f8e1f4b3a2"
  }
]
```

**Sources:** Regulation (EU) 2017/745 (as applicable at project intake) Article 2(1); Annex VIII 3.1, 3.3, Rule 11 and other applicable rules; FD&amp;C Act (as applicable at project intake) Sections 201(h) and 520(o); IEC 62304 (2006+A1:2015) 4.3

**Human review:** completed

**Review declaration (completion is not acceptance):**

```json
{
  "by": "Miguel Azevedo (Author and maintainer, not independent)",
  "conclusion": "Accepted: the statement matches the cited sources at the stated edition and locator, for this revision.",
  "evidence": "https://github.com/miguelangeloazevedo/regulated-dev-skills/issues/56",
  "kind": "human",
  "on": "2026-12-18",
  "revision": "c60d6db58fd11110a26e6521e422152d126144f5",
  "status": "completed"
}
```

## no-automated-default

**State:** declared

The tooling never assigns a default safety class. IEC 62304 4.3 g) applies class C requirements until classification; the responsible person must resolve this obligation and the tool&#x27;s undecided state, not treat a warning as exemption.

**Basis:** repository_rule

**Classes:** [&#x27;A&#x27;, &#x27;B&#x27;, &#x27;C&#x27;]

**Content bindings:**

```json
[
  {
    "path": "skills/gates/intake/SKILL.md",
    "sha256": "15078287ae7398b8820dbf4b8f048b91efbfa03860ea2d99726a31f8e1f4b3a2"
  }
]
```

**Sources:** IEC 62304 (2006+A1:2015) 4.3 g)

**Human review:** completed

**Review declaration (completion is not acceptance):**

```json
{
  "by": "Miguel Azevedo (Author and maintainer, not independent)",
  "conclusion": "Accepted: the statement matches the cited sources at the stated edition and locator, for this revision.",
  "evidence": "https://github.com/miguelangeloazevedo/regulated-dev-skills/issues/56",
  "kind": "human",
  "on": "2026-12-18",
  "revision": "c60d6db58fd11110a26e6521e422152d126144f5",
  "status": "completed"
}
```

## 62304-5.2.3

**State:** declared

Software-implemented risk control requirements are included in requirements to the extent appropriate; this clause&#x27;s class applicability is B/C. This does not exempt class A from device risk management.

**Basis:** obligation

**Classes:** [&#x27;B&#x27;, &#x27;C&#x27;]

**Content bindings:**

```json
[
  {
    "path": "skills/gates/intake/CLASS-OBLIGATIONS.md",
    "sha256": "6824ff9327259af3e55f88bc4766222ba7b8a0c516e016ebbb090a76b9ba449b"
  }
]
```

**Sources:** IEC 62304 (2006+A1:2015) 5.2.3

**Human review:** completed

**Review declaration (completion is not acceptance):**

```json
{
  "by": "Miguel Azevedo (Author and maintainer, not independent)",
  "conclusion": "Accepted: the statement matches the cited sources at the stated edition and locator, for this revision.",
  "evidence": "https://github.com/miguelangeloazevedo/regulated-dev-skills/issues/56",
  "kind": "human",
  "on": "2026-12-18",
  "revision": "c60d6db58fd11110a26e6521e422152d126144f5",
  "status": "completed"
}
```

## 62304-5.2.4

**State:** declared

Re-evaluate the medical-device risk analysis when software requirements are established and update it as appropriate.

**Basis:** obligation

**Classes:** [&#x27;A&#x27;, &#x27;B&#x27;, &#x27;C&#x27;]

**Content bindings:**

```json
[
  {
    "path": "skills/gates/intake/CLASS-OBLIGATIONS.md",
    "sha256": "6824ff9327259af3e55f88bc4766222ba7b8a0c516e016ebbb090a76b9ba449b"
  }
]
```

**Sources:** IEC 62304 (2006+A1:2015) 5.2.4

**Human review:** completed

**Review declaration (completion is not acceptance):**

```json
{
  "by": "Miguel Azevedo (Author and maintainer, not independent)",
  "conclusion": "Accepted: the statement matches the cited sources at the stated edition and locator, for this revision.",
  "evidence": "https://github.com/miguelangeloazevedo/regulated-dev-skills/issues/56",
  "kind": "human",
  "on": "2026-12-18",
  "revision": "c60d6db58fd11110a26e6521e422152d126144f5",
  "status": "completed"
}
```

## architecture-and-detailed-design

**State:** declared

Architecture and architecture verification in 5.3.1-.4/.6 apply B/C; risk-dependent segregation in 5.3.5 is C. Unit subdivision 5.4.1 is B/C; detailed unit/interface design and its verification 5.4.2-.4 are C. Stronger project documentation can be planned without mislabelling it a class-A standard obligation.

**Basis:** obligation

**Content bindings:**

```json
[
  {
    "path": "skills/gates/intake/CLASS-OBLIGATIONS.md",
    "sha256": "6824ff9327259af3e55f88bc4766222ba7b8a0c516e016ebbb090a76b9ba449b"
  }
]
```

**Sources:** IEC 62304 (2006+A1:2015) 5.3.1-5.3.6; 5.4.1-5.4.4

**Human review:** completed

**Review declaration (completion is not acceptance):**

```json
{
  "by": "Miguel Azevedo (Author and maintainer, not independent)",
  "conclusion": "Accepted: the statement matches the cited sources at the stated edition and locator, for this revision.",
  "evidence": "https://github.com/miguelangeloazevedo/regulated-dev-skills/issues/56",
  "kind": "human",
  "on": "2026-12-18",
  "revision": "c60d6db58fd11110a26e6521e422152d126144f5",
  "status": "completed"
}
```

## 14971-control-implementation

**State:** declared

Implement every selected risk control and verify its implementation. Keep the evidence distinct from the claim that the control reduces risk effectively.

**Basis:** obligation

**Content bindings:**

```json
[
  {
    "path": "skills/regulated/risk/references/control-evidence.md",
    "sha256": "248f34039f69d8e5ced651190729104a9084a1ab7ce061747e3556c4305afe61"
  }
]
```

**Sources:** ISO 14971 (2019) 7.2

**Human review:** completed

**Review declaration (completion is not acceptance):**

```json
{
  "by": "Miguel Azevedo (Author and maintainer, not independent)",
  "conclusion": "Accepted: the statement matches the cited sources at the stated edition and locator, for this revision.",
  "evidence": "https://github.com/miguelangeloazevedo/regulated-dev-skills/issues/56",
  "kind": "human",
  "on": "2026-12-18",
  "revision": "c60d6db58fd11110a26e6521e422152d126144f5",
  "status": "completed"
}
```

## 14971-control-effectiveness

**State:** declared

Verify each risk control&#x27;s effectiveness, recording results in the risk management file. One suitable activity may support implementation and effectiveness, but both claims need evidence. Separate physical records are not a universal additional ISO requirement.

**Basis:** obligation

**Content bindings:**

```json
[
  {
    "path": "skills/regulated/risk/references/control-evidence.md",
    "sha256": "248f34039f69d8e5ced651190729104a9084a1ab7ce061747e3556c4305afe61"
  }
]
```

**Sources:** ISO 14971 (2019) 7.2

**Human review:** completed

**Review declaration (completion is not acceptance):**

```json
{
  "by": "Miguel Azevedo (Author and maintainer, not independent)",
  "conclusion": "Accepted: the statement matches the cited sources at the stated edition and locator, for this revision.",
  "evidence": "https://github.com/miguelangeloazevedo/regulated-dev-skills/issues/56",
  "kind": "human",
  "on": "2026-12-18",
  "revision": "c60d6db58fd11110a26e6521e422152d126144f5",
  "status": "completed"
}
```

## 14971-residual-dispositions

**State:** declared

Evaluate individual residual risk against planned criteria; consider more controls if unacceptable. Where additional control is impracticable, benefit-risk evaluation needs supporting data and human evaluation. Do not substitute an acceptable calculated band, overall review or business benefit for this disposition.

**Basis:** obligation

**Content bindings:**

```json
[
  {
    "path": "skills/regulated/risk/references/control-evidence.md",
    "sha256": "248f34039f69d8e5ced651190729104a9084a1ab7ce061747e3556c4305afe61"
  }
]
```

**Sources:** ISO 14971 (2019) 7.3, 7.4; overall residual risk under clause 8 is a separate activity

**Human review:** completed

**Review declaration (completion is not acceptance):**

```json
{
  "by": "Miguel Azevedo (Author and maintainer, not independent)",
  "conclusion": "Accepted: the statement matches the cited sources at the stated edition and locator, for this revision.",
  "evidence": "https://github.com/miguelangeloazevedo/regulated-dev-skills/issues/56",
  "kind": "human",
  "on": "2026-12-18",
  "revision": "c60d6db58fd11110a26e6521e422152d126144f5",
  "status": "completed"
}
```

## bc-result-signing

**State:** declared

A/B/C require direct signatures on each verification result by a named human independent of the author/builder, competence established by the QMS, and established Part 11 surrounding-system controls/intended-use validation. A report cannot substitute. This is stricter repository policy, not an IEC 62304 per-test-signature mandate or universal legal-applicability claim. The shipped backend cannot authenticate that system, so verification acceptance and product release remain held.

**Basis:** repository_rule

**Classes:** [&#x27;A&#x27;, &#x27;B&#x27;, &#x27;C&#x27;]

**Content bindings:**

```json
[
  {
    "path": "skills/regulated/verify/SKILL.md",
    "sha256": "2bcf73d4d2f882d8a81c6be063aded301cf603a31697603b68ba5df4a98167e0"
  }
]
```

**Sources:** IEC 62304 (2006+A1:2015) 5.1.6 and applicable verification clauses; repository policy adds the per-result signing rule

**Human review:** completed

**Review declaration (completion is not acceptance):**

```json
{
  "by": "Miguel Azevedo (Author and maintainer, not independent)",
  "conclusion": "Accepted: the statement matches the cited sources at the stated edition and locator, for this revision.",
  "evidence": "https://github.com/miguelangeloazevedo/regulated-dev-skills/issues/56",
  "kind": "human",
  "on": "2026-12-18",
  "revision": "c60d6db58fd11110a26e6521e422152d126144f5",
  "status": "completed"
}
```

## software-release

**State:** declared

Complete and evaluate software verification before release (all classes), document anomalies (all), assess their unacceptable-risk implications under 5.8.3 (B/C), identify the version and preserve/deliver the configuration under the applicable clauses. A green structural check is not a human release decision or product verification.

**Basis:** obligation

**Content bindings:**

```json
[
  {
    "path": "skills/gates/intake/CLASS-OBLIGATIONS.md",
    "sha256": "6824ff9327259af3e55f88bc4766222ba7b8a0c516e016ebbb090a76b9ba449b"
  }
]
```

**Sources:** IEC 62304 (2006+A1:2015) 5.8.1-5.8.8 with clause-specific safety-class applicability

**Human review:** completed

**Review declaration (completion is not acceptance):**

```json
{
  "by": "Miguel Azevedo (Author and maintainer, not independent)",
  "conclusion": "Accepted: the statement matches the cited sources at the stated edition and locator, for this revision.",
  "evidence": "https://github.com/miguelangeloazevedo/regulated-dev-skills/issues/56",
  "kind": "human",
  "on": "2026-12-18",
  "revision": "c60d6db58fd11110a26e6521e422152d126144f5",
  "status": "completed"
}
```

## qms-tool-validation

**State:** declared

For software used in an ISO 13485 QMS, document validation procedures, validate before first use and revalidate as appropriate after software/application changes. The approach is proportionate to risk of use. A package version, passing unit suite or declared boolean does not validate an adopting organisation&#x27;s intended use. In the US, FDA&#x27;s Computer Software Assurance guidance (nonbinding) describes a risk-based way to scale that validation to process risk, separate from the device risk analysis.

**Basis:** obligation

**Jurisdictions:** [&#x27;EU&#x27;, &#x27;US&#x27;]

**Content bindings:**

```json
[
  {
    "path": "spec/approval.md",
    "sha256": "2b691edf06d19f1ff9e51024090f15b10486c9afb627e83feb1281722b5b03c3"
  },
  {
    "path": "skills/gates/setup/SKILL.md",
    "sha256": "9658ad5a4f83c2837fd2e383fe727041af170b789d77236fcf6cd145f3e6a902"
  },
  {
    "path": "skills/gates/setup/references/agent-use-approval.md",
    "sha256": "69b6285e05a6125e3dbdb3dfe5745c2ea23bfbaf4f9a7419cb2b584e1ab332a6"
  }
]
```

**Sources:** ISO 13485 (2016) 4.1.6; Computer Software Assurance for Production and Quality Management System Software (Final, 3 February 2026) Sections III, V.A, V.B

**Human review:** completed

**Review declaration (completion is not acceptance):**

```json
{
  "by": "Miguel Azevedo (Author and maintainer, not independent)",
  "conclusion": "Accepted: the statement matches the cited sources at the stated edition and locator, for this revision.",
  "evidence": "https://github.com/miguelangeloazevedo/regulated-dev-skills/issues/56",
  "kind": "human",
  "on": "2026-12-18",
  "revision": "c60d6db58fd11110a26e6521e422152d126144f5",
  "status": "completed"
}
```

## reviewer-competence

**State:** declared

Competence rests on relevant education, training, skills and experience with retained supporting evidence. A CV supports competence but does not demonstrate that a named reviewer assessed this revision or provide independent review of their own work.

**Basis:** interpretation

**Content bindings:**

```json
[
  {
    "path": "spec/approval.md",
    "sha256": "2b691edf06d19f1ff9e51024090f15b10486c9afb627e83feb1281722b5b03c3"
  }
]
```

**Sources:** ISO 13485 (2016) 6.2; version-bound independent review is the repository&#x27;s assurance practice

**Human review:** completed

**Review declaration (completion is not acceptance):**

```json
{
  "by": "Miguel Azevedo (Author and maintainer, not independent)",
  "conclusion": "Accepted: the statement matches the cited sources at the stated edition and locator, for this revision.",
  "evidence": "https://github.com/miguelangeloazevedo/regulated-dev-skills/issues/56",
  "kind": "human",
  "on": "2026-12-18",
  "revision": "c60d6db58fd11110a26e6521e422152d126144f5",
  "status": "completed"
}
```

## electronic-record-system

**State:** declared

Assess legal applicability separately from universal A/B/C repository policy requiring established Part 11 surrounding-system controls/intended-use validation and QMS-established competence. Review actual identity, authority, signature meaning/revision binding, audit trails, integrity, corrections, retention and retrieval. Hashes, names, tags and assessment declarations alone do not establish those controls; unestablished controls hold verification acceptance/release. No system-compliance claim is made for this library or its GitHub reference.

**Basis:** interpretation

**Jurisdictions:** [&#x27;US&#x27;, &#x27;EU&#x27;]

**Content bindings:**

```json
[
  {
    "path": "skills/regulated/configuration-management/references/document-and-record-control.md",
    "sha256": "3a39f4274289be82a097c286c552e2056097424e6ad659ac6ec476212fdc5d6b"
  }
]
```

**Sources:** 21 CFR Part 11 (applicable regulatory text) 11.1(b), 11.10(a)-(g), 11.50, 11.200; applicability assessed separately; ISO 13485 (2016) 4.2.4, 4.2.5

**Human review:** completed

**Review declaration (completion is not acceptance):**

```json
{
  "by": "Miguel Azevedo (Author and maintainer, not independent)",
  "conclusion": "Accepted: the statement matches the cited sources at the stated edition and locator, for this revision.",
  "evidence": "https://github.com/miguelangeloazevedo/regulated-dev-skills/issues/56",
  "kind": "human",
  "on": "2026-12-18",
  "revision": "c60d6db58fd11110a26e6521e422152d126144f5",
  "status": "completed"
}
```

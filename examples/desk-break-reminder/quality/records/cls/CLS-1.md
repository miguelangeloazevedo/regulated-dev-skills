---
id: CLS-1
type: cls
title: Qualification of the desk break reminder
status: approved
authored_by: bob
sources: ["MDR Art 2(1)", "MDCG 2019-11 3.1", "FD&C Act 520(o)(1)", "FDA General Wellness guidance (2026-01-06)", "Regulation (EU) 2024/2847 Art 2(2), 14, 71(2)"]
as_of: 2026-12-16
approval:
  by: alice
  role: qa_ra
  on: 2026-12-16
  revision: 6e21f01ff808fbeaf10d87d57081e77e1a9e87d635130604944d1a143fceb101
  ref: example
---

## Qualification
Fictional. One module: a phone app that reminds office workers to stand up and move for a few minutes, at an interval and within working hours they choose. The intended purpose and every claim in the app and its store listing are about general activity during the working day; none names a disease, injury or condition, and no user group is defined by one.

EU: not a medical device. The software has no medical purpose of its own under MDR Art 2(1); MDCG 2019-11 (section 3.1) treats software for purely non-medical purposes, such as wellness and fitness apps, as not medical device software. It is ruled out on intended purpose: it has no medical purpose.

US: not a device. FD&C Act 520(o)(1)(B) excludes software for maintaining or encouraging a healthy lifestyle that is unrelated to the diagnosis, cure, mitigation, prevention or treatment of a disease or condition. The other exclusions, (A) administrative support, (C) patient records, (D) device or laboratory data and (E) clinical decision support, do not describe it. FDA's General Wellness guidance (final, 6 January 2026, nonbinding) describes the same boundary for low-risk general wellness products and expects the labelling and marketing to stay within the wellness claim.

## Classification
Not applicable: not a device in either jurisdiction.

## Software safety class
none. IEC 62304 is not claimed; the development plan sets the depth and records why.

## What would change this
A claim to prevent, treat or alleviate a disease or condition (for example "reduces the risk of deep vein thrombosis"), a user group defined by a condition (for example "after surgery"), or a feature that measures a physiological parameter. Any of these goes back to `/intake` before it ships. In the EU a claim of preventing or alleviating disease is a medical purpose under Art 2(1); in the US the change is assessed again against 520(o)(1)(B) and the guidance's two factors.

## Overlays
AI: none. Cybersecurity: the EU Cyber Resilience Act (Regulation (EU) 2024/2847) excludes devices under the MDR (Art 2(2)), so as software that is not a device the app is a product with digital elements under it; reporting of actively exploited vulnerabilities and severe incidents (Art 14) applies from 11 September 2026 and the other obligations from 11 December 2027 (Art 71(2)). Usability: IEC 62366-1 does not apply; usability work is a product choice. Personal data: GDPR applies to the stored break history; the privacy owner decides whether any of it is data concerning health.

# Example: software that is not a medical device (fictional)

A desk break reminder: a phone app that reminds office workers to stand up and move, at an interval and within working hours they choose. `/intake` qualified it as not a device in the EU and the US ([CLS-1](quality/records/cls/CLS-1.md)), so its safety class is `none`, and the [development plan](quality/records/plan/PLAN-1.md) chose a smaller depth, with a reason for each activity left out and the QA/RA owner who accepted it.

| | Device examples | This example |
| --- | --- | --- |
| Classification record | Risk class and rule-out table | Qualification with the step that rules it out, and what would change it |
| Software safety class | A or B, IEC 62304 claimed | `none`, IEC 62304 not claimed |
| Development plan | Depth required by the class | Depth chosen per activity, with the reason and who accepted it |
| Risk management | ISO 14971 records | None; security handled under the EU Cyber Resilience Act |
| Result signatures | Direct independent-human signature required | Not required; result recorded by the tester |
| `--release` | Held (`RDS425`) | Passes on structure |

```bash
python3 tools/validate.py records examples/desk-break-reminder/quality \
  --roles examples/desk-break-reminder/quality/roles.yml \
  --project examples/desk-break-reminder/AGENTS.md --release
```

It exits 0 and says the release gate passed on structure: the project block points to the classification record, every record in scope is approved, each requirement has a passing current result and each user need a passing validation result. It does not show the qualification is right. A person decided `none` with `/intake` and `/approve`; the validator only reads it. Set `safety_class: A` in a copy and the same command fails with `RDS425` (release held) and `RDS405` (no risk management report or design review).

The names, approvals, host references (`ref: example`), results and baseline are fictional and demonstrate record structure only. Never reuse them as evidence. Nothing here qualifies a real product: the claims decide it, and a claim to prevent or alleviate a disease gives software a medical purpose in the EU.

# Lumbar facet documentation requirements

This is the Before Care simulation policy for synthetic New York hospital outpatient cases. It covers initial and confirmatory diagnostic medial branch blocks (MBB), and initial and repeat thermal radiofrequency ablation (RFA). Jurisdiction, policy versions and source dates are in ADR-001. The evidence labels describe the documentation available at review time.

| ID | Applies to | Evidence requirement | L35936 section | Window |
| --- | --- | --- | --- | --- |
| FCT-01 | All | Predominantly axial lumbar pain of at least moderate severity with a documented functional limitation measured on an identified pain or disability instrument. | Coverage Guidance, general criteria 1 | Current episode |
| FCT-02 | All | Index pain was present for at least three months. Use calendar dates when available. | General criteria 2 | At least 3 calendar months |
| FCT-03 | All | The record documents insufficient response to tolerated noninvasive conservative care. | General criteria 2 | Current episode |
| FCT-04 | All | The clinical review addresses untreated radiculopathy and neurogenic claudication. The facet synovial cyst exception requires manual review. | General criteria 3 | Current episode |
| FCT-05 | All | Clinical assessment or imaging addresses other pathology that could account for the index pain. | General criteria 4 | Current episode |
| FCT-06 | All | An identified baseline pain measure is recorded. Use the same instrument for comparisons after every relevant diagnostic block. Capture the baseline disability measure when the patient qualifies for treatment. | General criteria footnote and limitations scale note | Current episode and linked procedures |
| FCT-07 | All | The request identifies CT or fluoroscopy as image guidance for the facet procedure. | Limitations 1 | Requested session |
| FCT-08 | All | The session has one spinal region and one or two distinct levels. Laterality is recorded independently of level count. | Limitations 4 and 7 | Requested session |
| FCT-09 | Diagnostic MBB | The documentation identifies diagnostic intent and the target levels. Record the contemplated RFA pathway if the diagnostic workup succeeds. | Diagnostic procedures, introductory criteria | Requested session |
| FCT-10 | Confirmatory MBB | A completed first block at the matching level documents at least 80% relief of the index pain, supported by the measurement record and consistent in duration with the agent used. | Diagnostic procedures 2 | Linked first block |
| FCT-11 | Confirmatory MBB | At least 14 days separate first and confirmatory blocks. A shorter interval with a documented clinical exception goes to manual review. | Diagnostic procedures, interval paragraph | Linked first block |
| FCT-12 | Diagnostic MBB | The recorded regional session count plus the requested diagnostic session is at most four. Count distinct sessions, with verified history coverage. | Diagnostic procedures, frequency limitation | Rolling 12 calendar months |
| FCT-13 | Initial RFA | Two distinct qualifying completed diagnostic MBBs each document at least 80% sustained relief of the index pain with duration consistent with the agent used. Validate shared assessment scale, lumbar target and prior block qualification. | Facet Joint Denervation, initial procedure | Linked block pair |
| FCT-14 | Repeat RFA | The linked same-site procedure documents either at least 50% sustained pain improvement for six months or at least 50% consistent functional improvement from baseline on the same instrument. | Facet Joint Denervation, repeat procedure | Linked prior RFA |
| FCT-15 | RFA | The documented regional RFA session count plus the requested session is at most two. | Facet Joint Denervation, frequency limitation | Rolling 12 calendar months |
| FCT-16 | Repeat RFA | A gap of two years or more, or uncertainty about the pain source, requires renewed diagnostic review. | Limitations 8 | Linked prior RFA |
| FCT-17 | All | Structured evidence records that the performing provider is appropriately trained and credentialed for this outpatient procedure. | Provider Qualifications | At requested session |
| FCT-18 | All | Screen for case features needing further assessment, including sedation plans, concurrent blocks, implants, prior anterior lumbar interbody fusion, or a previously successful same-level ablation when requesting a diagnostic block. An affirmative exception or unresolved applicability goes to manual review. | Limitations 2–3, 5, 9–10 and exclusions 2–6 | Current episode and relevant history |

Use the applicable LCD citations for the date-selected policy version. Mandatory evidence and manual routing conditions are encoded separately. For calendar windows, clamp subtraction to the last valid calendar day and include the start date. Count prior completed sessions before the intended service date and assess planned same-day procedures as one requested session. Unverified or incomplete history leaves frequency unresolved. Do not convert a date, threshold, range, or absence of a document into stronger evidence.

A57826 supplies linked documentation and billing context. Keep project procedure IDs internal and fee schedules out of the fixtures. The benefit numbers in [benefit-variants.json](benefit-variants.json) are scenario inputs in integer cents or basis points, effective within the simulation. A covered in-network adjudication consumes the eligible balance under the selected plan variant. The annual cap and deductible reset by calendar benefit year.

Source sections and provenance are recorded in [ADR-001](../docs/decisions/001-lumbar-facet-scope.md).

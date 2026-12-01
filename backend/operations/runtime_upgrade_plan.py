"""Pinned additive upgrade plan from the deployed 0032 schema.

This module has no database or Django dependency. Used by the isolated rehearsal
and read-only staged preflight; it does not authorize production migration.
"""
from hashlib import sha1
from pathlib import Path

BASELINE=("operations","0032_shifthandover")
BASELINE_BLOB="6414bf4873cb4b267c28d626b7444970002f8340"
PINS={
    "0033_handover_followup_policy":"a430ac7196b18037f7c5702e6f920bb2838cdfc4",
    "0034_handover_reminder":"0c56d2444b98755282dca7f288817ff98a375fd1",
    "0035_handover_escalation":"be1b2cada9bd1651fc813da904f8f474431e6628",
    "0036_handover_client_submission":"b55473addae1335506f05d347967bb66bf3a0918",
    "0037_equipment_custody":"72f2baf949d99fbb7b76651a831c5839ddd7df06",
    "0038_equipment_recovery":"97dd0be816cc25b257f5d038704a187d4bce89da",
    "0039_offline_duty_receipt":"78f0c227dca40a54b5df0a6e2a05e039d48d4e19",
    "0040_shift_staffing_target":"35774cc828d931acf6c2db912c907f4aa0abed6a",
    "0041_contract_response_target":"fce1f7aa32ea95041bf481815237e615f199e494",
    "0042_workforce_review":"9bfa1cfea05544c8e2e51d2ba2403628692420ca",
    "0043_scan_checkpoint":"828d0c4491c9d3654193f8e6ac953166e652ebe9",
    "0044_customer_credit_proposal":"9e95779d4821c2a32465ca9dc3c689457868b64a",
    "0045_payroll_adjustment_proposal":"7fab49bdd2bebecbe0e87a75c7dd21405e8c7c31",
    "0046_tenant_plan_proposal":"c668998518e492b0f166d61e062fb33e5a9c8534",
    "0047_post_proof":"b4ee9d08248c48b81ef0e5e6649771603fb07e87",
    "0048_client_service_release":"6d721b57c33ec27c22674631e1c63e56a7804f00",
    "0049_site_location_policy":"056e064fdcbb84791bbe71f4cf4c6e7c80f806c8",
    "0050_payroll_release_review":"e562d958e5e61fc3aada2c3ebe8b8cb421e941c3",
    "0051_receivable_action":"db6aa9641dcd382311c5599379f39b38b7a39637",
    "0052_recruitment_case":"78ec5718dc6e320102068b94f7351f176964167e",
    "0053_credential_renewal":"9a7d90e239eca3bce4b5cfe4af4a57c1c1ffd429",
    "0054_personnel_case_review":"e19e22c6b4695e227a0d548efe2811dacfa5163b",
    "0055_synthetic_drill_attempt":"a008a1a854c32d575844c92b88bdd23f9a6af371",
}
CHAIN=tuple(("operations",name) for name in PINS)
TARGET=CHAIN[-1]


def verify_pinned_files(directory):
    directory=Path(directory)
    for name,expected in {BASELINE[1]:BASELINE_BLOB,**PINS}.items():
        content=(directory/(name+".py")).read_bytes()
        digest=sha1(b"blob "+str(len(content)).encode()+b"\0"+content).hexdigest()
        if digest!=expected:raise ValueError("Migration blob mismatch: "+name)


def approved_suffix(applied,leaves,plan):
    """Return only the exact missing forward suffix, or fail closed."""
    applied=set(applied)
    unexpected={node for node in applied if node[0]=="operations" and node[1]>BASELINE[1] and node not in CHAIN}
    if unexpected:
        raise ValueError("Unreviewed operations migrations already applied.")
    if BASELINE not in applied:
        raise ValueError("Baseline 0032 is not applied.")
    if set(leaves)!={TARGET}:
        raise ValueError("Unexpected operations migration leaf.")
    seen_missing=False
    remaining=[]
    for node in CHAIN:
        if node not in applied:
            seen_missing=True
            remaining.append(node)
        elif seen_missing:
            raise ValueError("Non-contiguous applied migration history.")
    expected=[(*node,False) for node in remaining]
    if list(plan)!=expected:
        raise ValueError("Unexpected, unordered or backwards migration plan.")
    return tuple(remaining)

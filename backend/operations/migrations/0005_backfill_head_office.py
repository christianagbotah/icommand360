from django.db import migrations


def create_and_assign_head_offices(apps, schema_editor):
    Organisation = apps.get_model("operations", "Organisation")
    Branch = apps.get_model("operations", "Branch")
    fields = {
        "Client", "Site", "Contract", "Employee", "Deployment",
        "Shift", "Incident", "Invoice", "Payment", "PayrollRun",
    }
    for organisation in Organisation.objects.all().iterator():
        branch, _ = Branch.objects.get_or_create(
            organisation_id=organisation.pk, code="HQ",
            defaults={"name": "Head Office", "is_head_office": True, "status": "active"}
        )
        for model_name in fields:
            model = apps.get_model("operations", model_name)
            model.objects.filter(organisation_id=organisation.pk, branch__isnull=True).update(branch_id=branch.pk)


def backwards(apps, schema_editor):
    # Preserve all generated branch relationships and never delete accounting
    # or personnel records if a schema rollback is requested.
    pass


class Migration(migrations.Migration):
    dependencies = [("operations", "0004_branch_remove_accessgrant_grant_scope_unique_and_more")]
    operations = [migrations.RunPython(create_and_assign_head_offices, backwards)]

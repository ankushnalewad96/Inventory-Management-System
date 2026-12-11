from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("pharma_app", "0015_retailer_trial_paid_until"),
    ]

    operations = [
        migrations.AddField(
            model_name="sale",
            name="offline_id",
            field=models.CharField(blank=True, editable=False, max_length=40, null=True),
        ),
        migrations.AddConstraint(
            model_name="sale",
            constraint=models.UniqueConstraint(
                condition=models.Q(("offline_id__isnull", False)),
                fields=("retailer", "offline_id"),
                name="unique_sale_offline_id_per_retailer",
            ),
        ),
    ]

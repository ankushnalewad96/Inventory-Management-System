# Self sign-up: free trial end date and paid-until date per shop.

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('pharma_app', '0014_billimportmemory'),
    ]

    operations = [
        migrations.AddField(
            model_name='retailer',
            name='trial_ends_on',
            field=models.DateField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name='retailer',
            name='paid_until',
            field=models.DateField(blank=True, null=True),
        ),
    ]

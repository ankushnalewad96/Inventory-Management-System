# New Purchase > Upload Bill: what each shop taught the bill reader.

import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('pharma_app', '0013_purchases_cash_only'),
    ]

    operations = [
        migrations.CreateModel(
            name='BillImportMemory',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('kind', models.CharField(choices=[('columns', 'Column matching'), ('product', 'Product name on bill')], max_length=20)),
                ('key', models.CharField(max_length=255)),
                ('value', models.JSONField(default=dict)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('retailer', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='bill_import_memory', to='pharma_app.retailer')),
            ],
            options={
                'constraints': [models.UniqueConstraint(fields=('retailer', 'kind', 'key'), name='unique_bill_import_memory')],
            },
        ),
    ]

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('ingestion', '0004_dataimportbatch_dataqualitylog_forexprice_and_more')]

    operations = [
        migrations.CreateModel(
            name='TreasuryYieldObservation',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('series_code', models.CharField(max_length=80)),
                ('observation_date', models.DateField()),
                ('value', models.DecimalField(decimal_places=8, max_digits=20)),
                ('source_timestamp', models.DateTimeField(blank=True, null=True)),
                ('publication_timestamp', models.DateTimeField(blank=True, null=True)),
                ('collected_at', models.DateTimeField(auto_now_add=True)),
                ('revision', models.PositiveIntegerField(default=1)),
                ('lineage', models.JSONField(default=dict)),
                ('validation_status', models.CharField(default='UNVALIDATED', max_length=20)),
                ('source', models.ForeignKey(on_delete=models.deletion.PROTECT, related_name='treasury_yields', to='cot.datasource')),
            ],
            options={
                'indexes': [
                    models.Index(fields=['series_code', 'observation_date'], name='ingestion_t_series__253411_idx'),
                    models.Index(fields=['observation_date'], name='ingestion_t_observa_f8da26_idx'),
                ],
                'constraints': [models.UniqueConstraint(fields=('source', 'series_code', 'observation_date', 'revision'), name='unique_treasury_yield_revision')],
            },
        ),
    ]

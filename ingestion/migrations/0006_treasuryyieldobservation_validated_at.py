from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('ingestion', '0005_treasuryyieldobservation')]

    operations = [
        migrations.AddField(
            model_name='treasuryyieldobservation',
            name='validated_at',
            field=models.DateTimeField(blank=True, null=True),
        ),
    ]

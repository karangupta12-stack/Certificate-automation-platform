import core.storage
import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0006_preserve_emaillog_opened'),
    ]

    operations = [
        migrations.CreateModel(
            name='CertificateTemplate',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('name', models.CharField(db_index=True, max_length=255)),
                ('template_file', models.ImageField(storage=core.storage.certificate_private_storage, upload_to=core.storage.certificate_template_upload_to)),
                ('image_format', models.CharField(choices=[('PNG', 'PNG'), ('JPEG', 'JPEG')], max_length=5)),
                ('width', models.PositiveIntegerField()),
                ('height', models.PositiveIntegerField()),
                ('created_at', models.DateTimeField(auto_now_add=True, db_index=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
            ],
        ),
        migrations.CreateModel(
            name='GeneratedCertificate',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('recipient_name', models.CharField(db_index=True, max_length=255)),
                ('template_name_snapshot', models.CharField(blank=True, max_length=255)),
                ('pdf_file', models.FileField(storage=core.storage.certificate_private_storage, upload_to=core.storage.certificate_generated_pdf_upload_to)),
                ('generation_settings', models.JSONField(blank=True, default=dict)),
                ('created_at', models.DateTimeField(auto_now_add=True, db_index=True)),
                ('template', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='generated_certificates', to='core.certificatetemplate')),
            ],
        ),
    ]

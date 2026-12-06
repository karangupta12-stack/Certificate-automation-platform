from django.db import migrations, models


def deduplicate_recipients(apps, schema_editor):
    """Archive originals, merge missing metadata, and repair scheduled references."""
    Recipient = apps.get_model('core', 'Recipient')
    Archive = apps.get_model('core', 'RecipientDuplicateArchive')
    ScheduledCampaign = apps.get_model('core', 'ScheduledCampaign')
    alias = schema_editor.connection.alias
    groups = {}
    for row in Recipient.objects.using(alias).order_by('id').values():
        key = (row['user_id'], (row['email'] or '').strip().lower())
        groups.setdefault(key, []).append(row)

    replacements = {}
    for (user_id, email), rows in groups.items():
        kept = rows[0]
        if len(rows) > 1:
            for row in rows:
                snapshot = dict(row)
                snapshot['created_at'] = row['created_at'].isoformat()
                Archive.objects.using(alias).create(
                    user_id=user_id, original_recipient_id=row['id'],
                    kept_recipient_id=kept['id'], data=snapshot,
                )
            for row in rows[1:]:
                for field in ('name', 'college', 'year', 'mobile', 'event_name'):
                    if not kept[field] and row[field]:
                        kept[field] = row[field]
                kept['extra_data'] = {**row['extra_data'], **kept['extra_data']}
                replacements[(user_id, row['id'])] = kept['id']
        Recipient.objects.using(alias).filter(pk=kept['id']).update(
            email=email,
            **{field: kept[field] for field in ('name', 'college', 'year', 'mobile', 'event_name', 'extra_data')},
        )

    # Recipient IDs are also stored in scheduled payloads, outside foreign keys.
    for schedule in ScheduledCampaign.objects.using(alias).select_related('campaign').iterator():
        payload = dict(schedule.payload)
        old_ids = payload.get('recipient_ids', [])
        mapped = [replacements.get((schedule.campaign.user_id, int(pk)), pk) for pk in old_ids]
        if mapped != old_ids:
            payload['recipient_ids'] = list(dict.fromkeys(mapped))
            schedule.payload = payload
            schedule.save(using=alias, update_fields=['payload'])

    for (user_id, original_id), kept_id in replacements.items():
        Recipient.objects.using(alias).filter(user_id=user_id, pk=original_id).delete()


class Migration(migrations.Migration):
    dependencies = [('core', '0011_duplicate_tracking')]

    operations = [
        # Intentionally irreversible: rolling back must not silently discard archives.
        migrations.RunPython(deduplicate_recipients),
        migrations.AddConstraint(
            model_name='recipient',
            constraint=models.UniqueConstraint(fields=['user', 'email'], name='unique_recipient_per_user'),
        ),
    ]

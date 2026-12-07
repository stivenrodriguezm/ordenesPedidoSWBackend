# (2026-12-07) Recibos de caja digitales e impresos desde la plataforma.
# Escrita a mano con el número siguiente a la 0091 (la 0061 depende de esta; ver proyecto.md).
# Expansiva: agrega columnas y una tabla, no borra ni renombra nada.
from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion
import django.utils.timezone


def solo_mysql(sql):
    """El DEFAULT en la base es solo para MySQL (producción y pruebas); SQLite no admite ALTER COLUMN."""
    def ejecutar(apps, schema_editor):
        if schema_editor.connection.vendor == 'mysql':
            schema_editor.execute(sql)
    return ejecutar


def origen_de_los_existentes(apps, schema_editor):
    """Digitales son solo los que entregó la serie automática (de 10100 a su último número);
    todos los demás son de talonario. En producción la serie nunca se usó y hay números de
    papel desde 10100 (p. ej. 32831 y 49069), así que el número solo no basta."""
    ReciboCaja = apps.get_model('ordenes', 'ReciboCaja')
    ConsecutivoDocumento = apps.get_model('ordenes', 'ConsecutivoDocumento')
    serie = ConsecutivoDocumento.objects.filter(serie='recibo_caja_automatico').first()
    if serie:
        ReciboCaja.objects.filter(origen='', id__gte=10100, id__lte=serie.ultimo).update(origen='digital')
    ReciboCaja.objects.filter(origen='').update(origen='papel')


class Migration(migrations.Migration):

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ('ordenes', '0091_exhibicion_vendida'),
    ]

    operations = [
        migrations.AddField(
            model_name='recibocaja',
            name='creado_por',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL),
        ),
        migrations.AddField(
            model_name='recibocaja',
            name='origen',
            field=models.CharField(blank=True, choices=[('digital', 'Digital'), ('impreso', 'Impreso'), ('papel', 'Talonario de papel')], default='', max_length=10),
        ),
        # Permite volver al código anterior sin impedirle crear recibos. atomic=False: en MySQL
        # Django envuelve cada RunPython en una transacción y ahí no admite cambios de estructura
        # (en producción, el 2026-12-07, falló aquí y este paso se completó a mano).
        migrations.RunPython(
            solo_mysql("ALTER TABLE ordenes_recibocaja ALTER COLUMN origen SET DEFAULT ''"),
            solo_mysql('ALTER TABLE ordenes_recibocaja ALTER COLUMN origen DROP DEFAULT'),
            atomic=False,
        ),
        migrations.RunPython(origen_de_los_existentes, migrations.RunPython.noop),
        migrations.CreateModel(
            name='ReciboImpreso',
            fields=[
                ('numero', models.PositiveIntegerField(primary_key=True, serialize=False)),
                ('creado_en', models.DateTimeField(db_index=True, default=django.utils.timezone.now)),
                ('estado', models.CharField(choices=[('pendiente', 'Por digitalizar'), ('digitalizado', 'Digitalizado'), ('anulado', 'Anulado')], db_index=True, default='pendiente', max_length=15)),
                ('digitalizado_en', models.DateTimeField(blank=True, null=True)),
                ('motivo_anulacion', models.TextField(blank=True, default='')),
                ('anulado_en', models.DateTimeField(blank=True, null=True)),
                ('anulado_por', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
                ('digitalizado_por', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
                ('recibo', models.OneToOneField(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='impreso', to='ordenes.recibocaja')),
                ('usuario', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='recibos_impresos', to=settings.AUTH_USER_MODEL)),
            ],
            options={
                'ordering': ['-numero'],
            },
        ),
    ]

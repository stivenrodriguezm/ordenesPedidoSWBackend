# Exhibición vendida (2026-12-03): cada unidad dice con qué producto de la venta se entrega sin
# pedirlo al proveedor (varias por producto). Copia el vínculo anterior de una sola unidad
# (ordenes.LineaVenta.inventario_origen) y agrega los movimientos de venta de exhibición.
# Solo agrega: la columna anterior se conserva.
import django.db.models.deletion
from django.db import migrations, models


def copiar_vinculos(apps, schema_editor):
    LineaVenta = apps.get_model('ordenes', 'LineaVenta')
    Inventario = apps.get_model('suministros', 'Inventario')
    alias = schema_editor.connection.alias
    for linea_id, item_id in LineaVenta.objects.using(alias).filter(inventario_origen__isnull=False).values_list('pk', 'inventario_origen_id'):
        Inventario.objects.using(alias).filter(pk=item_id, linea_venta__isnull=True).update(linea_venta_id=linea_id)


class Migration(migrations.Migration):

    dependencies = [
        ('ordenes', '0091_exhibicion_vendida'),
        ('suministros', '0042_por_modulos_salas'),
    ]

    operations = [
        migrations.AddField(
            model_name='inventario',
            name='linea_venta',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='unidades_stock', to='ordenes.lineaventa'),
        ),
        migrations.AlterField(
            model_name='movimientoinventario',
            name='tipo',
            field=models.CharField(choices=[('ingreso', 'Ingreso'), ('edicion', 'Edición'), ('traslado', 'Traslado'), ('reserva', 'Reservado en remisión'), ('despacho', 'Despachado'), ('entrega', 'Entregado'), ('liberacion', 'Vuelve a bodega'), ('devolucion_proveedor', 'Devuelto al proveedor'), ('venta_exhibicion', 'Vendida de exhibición'), ('libre_exhibicion', 'Vuelve a estar libre en exhibición')], max_length=30),
        ),
        migrations.RunPython(copiar_vinculos, migrations.RunPython.noop),
    ]

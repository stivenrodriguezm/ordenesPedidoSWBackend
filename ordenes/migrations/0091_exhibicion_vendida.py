# Exhibición vendida (2026-12-03): el producto de la venta dice si la sala se repone (no, sí o más
# adelante), con qué tela o color, y guarda la línea de la orden de exhibición con que se pidió.
# Solo agrega columnas. Las unidades que se entregan van en suministros.Inventario.linea_venta.
import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('ordenes', '0090_permiso_reabrir_gestion_venta'),
    ]

    operations = [
        migrations.AddField(
            model_name='lineaventa',
            name='reposicion',
            field=models.CharField(blank=True, choices=[('', 'Sin definir'), ('no', 'No se repone'), ('pedir', 'Se repone'), ('despues', 'Se repone más adelante')], default='', max_length=10),
        ),
        migrations.AddField(
            model_name='lineaventa',
            name='reposicion_texto',
            field=models.CharField(blank=True, default='', max_length=500),
        ),
        migrations.AddField(
            model_name='lineaventa',
            name='reposicion_detalle',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to='ordenes.detallepedido'),
        ),
    ]

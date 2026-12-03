from django.db import models
from django.utils import timezone
import uuid
from ordenes.models import Proveedor, CustomUser, Venta, OrdenPedido, Referencia

from suministros.subcategorias import SubcategoriaDeSuReferencia  # noqa: E402  (2026-11-10)

class Categoria(models.Model):
    nombre = models.CharField(max_length=100, unique=True)

    def __str__(self):
        return self.nombre

class Subcategoria(models.Model):
    categoria = models.ForeignKey(Categoria, on_delete=models.CASCADE, related_name='subcategorias')
    nombre = models.CharField(max_length=100)

    def __str__(self):
        return f"{self.nombre} ({self.categoria.nombre})"


class GrupoInventario(models.Model):
    nombre = models.CharField(max_length=150)  # "Comedor 6 puestos"
    descripcion = models.TextField(blank=True)
    activo = models.BooleanField(default=True, db_index=True)
    categoria = models.ForeignKey(Categoria, on_delete=models.SET_NULL, null=True, blank=True)
    subcategoria = models.ForeignKey(Subcategoria, on_delete=models.SET_NULL, null=True, blank=True)
    observacion = models.TextField(blank=True)
    venta = models.ForeignKey(Venta, on_delete=models.SET_NULL, null=True, blank=True, related_name='grupos_inventario')

    def __str__(self):
        return self.nombre


class GrupoInventarioComponente(SubcategoriaDeSuReferencia, models.Model):
    grupo = models.ForeignKey(GrupoInventario, on_delete=models.CASCADE, related_name='componentes')
    referencia = models.ForeignKey(Referencia, on_delete=models.CASCADE)
    categoria = models.ForeignKey(Categoria, on_delete=models.SET_NULL, null=True, blank=True)
    subcategoria = models.ForeignKey(Subcategoria, on_delete=models.SET_NULL, null=True, blank=True)
    variacion = models.CharField(max_length=255, blank=True)
    cantidad = models.PositiveIntegerField(default=1)

    def __str__(self):
        return f"{self.cantidad}x {self.referencia.nombre} en {self.grupo.nombre}"


class Sede(models.Model):
    nombre = models.CharField(max_length=100, unique=True)
    descripcion = models.TextField(blank=True, null=True)

    def __str__(self):
        return self.nombre

class Zona(models.Model):
    sede = models.ForeignKey(Sede, on_delete=models.CASCADE, related_name='zonas')
    nombre = models.CharField(max_length=100) # e.g., 'Piso 1', 'Bodega 1'
    descripcion = models.TextField(blank=True, null=True)

    def __str__(self):
        return f"{self.nombre} ({self.sede.nombre})"

class Inventario(SubcategoriaDeSuReferencia, models.Model):
    DISPONIBILIDAD_CHOICES = [
        ('exhibicion', 'Exhibición'),
        ('cliente', 'Cliente'),
        ('por_despachar', 'Por Despachar'),
        ('despachado', 'Despachado'),
        ('entregado', 'Entregado'),
        ('por_reparar', 'Por Reparar'),
        ('consignacion', 'Consignación'),
        ('no_venta', 'No a la venta'),
        ('devuelto_proveedor', 'Devuelto al proveedor'),
    ]
    ESTADO_FISICO_CHOICES = [
        ('buen_estado', 'Buen estado'),
        ('por_reparar', 'Por reparar'),
        ('por_modificar', 'Por modificar'),
    ]
    id_referencia = models.CharField(max_length=50, primary_key=True)
    referencia = models.ForeignKey(Referencia, on_delete=models.PROTECT, related_name='items_inventario_sum', null=True)
    categoria = models.ForeignKey(Categoria, on_delete=models.SET_NULL, null=True, blank=True)
    subcategoria = models.ForeignKey(Subcategoria, on_delete=models.SET_NULL, null=True, blank=True)
    variacion = models.CharField(max_length=255, blank=True)
    costo_especifico = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    observacion = models.TextField(blank=True, null=True)
    disponibilidad = models.CharField(max_length=50, choices=DISPONIBILIDAD_CHOICES, default='cliente', db_index=True)
    estado_fisico = models.CharField(max_length=50, choices=ESTADO_FISICO_CHOICES, default='buen_estado')
    zona = models.ForeignKey(Zona, on_delete=models.SET_NULL, null=True, blank=True, related_name='items_inventario')
    qr_uuid = models.UUIDField(default=uuid.uuid4, editable=False, unique=True, null=True)
    
    venta = models.ForeignKey(Venta, on_delete=models.SET_NULL, null=True, blank=True, related_name='items_inventario')
    pedido = models.ForeignKey(OrdenPedido, on_delete=models.SET_NULL, null=True, blank=True, related_name='items_inventario')
    factura = models.ForeignKey('FacturaProveedor', on_delete=models.SET_NULL, null=True, blank=True, related_name='items_inventario')
    detalle_factura = models.ForeignKey('DetalleFactura', on_delete=models.SET_NULL, null=True, blank=True, related_name='items_inventario')
    factura_manual = models.CharField(max_length=50, blank=True, null=True)
    # Línea de la orden de pedido que atiende esta unidad (P11-01, D04): la
    # factura es la recepción, así se sabe cuánto falta por llegar de cada línea.
    detalle_pedido = models.ForeignKey('ordenes.DetallePedido', on_delete=models.PROTECT, null=True, blank=True,
                                       related_name='unidades_recibidas')
    grupo =models.ForeignKey('GrupoInventario', on_delete=models.SET_NULL, null=True, blank=True, related_name='items_inventario')
    # (2026-12-03) Producto de la venta que se entrega con esta unidad sin pedirlo al proveedor: la
    # exhibición que se vende. Un producto puede llevar varias (p. ej. 6 sillas de exhibición).
    linea_venta = models.ForeignKey('ordenes.LineaVenta', on_delete=models.SET_NULL, null=True, blank=True, related_name='unidades_stock')

    fecha_ingreso = models.DateField(default=timezone.localdate)
    imagen = models.URLField(max_length=500, blank=True, null=True)

    # Tracking de tela (legacy)
    lleva_tela = models.BooleanField(default=False)
    tela_referencia = models.CharField(max_length=100, blank=True, null=True)
    tela_color = models.CharField(max_length=50, blank=True, null=True)
    tela_costo_metro = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    tela_cantidad_metros = models.DecimalField(max_digits=8, decimal_places=2, default=0)

    def __str__(self):
        if self.referencia:
            return f"{self.id_referencia} - {self.referencia.nombre}"
        return self.id_referencia


class ItemInventarioTelaCuero(models.Model):
    """Soporta múltiples telas y/o cueros por ítem de inventario con metraje (m) o decimetraje (dm)."""
    TIPO_CHOICES = [
        ('tela', 'Tela'),
        ('cuero', 'Cuero'),
    ]
    UNIDAD_CHOICES = [
        ('metro', 'Metro (m)'),
        ('decimetro', 'Decímetro (dm)'),
    ]
    inventario = models.ForeignKey(
        Inventario, on_delete=models.CASCADE, related_name='telas_cueros'
    )
    tipo = models.CharField(max_length=20, choices=TIPO_CHOICES, default='tela')
    referencia = models.CharField(max_length=100, blank=True, null=True)
    color = models.CharField(max_length=50, blank=True, null=True)
    unidad_medida = models.CharField(max_length=20, choices=UNIDAD_CHOICES, default='metro')
    costo_unidad = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    cantidad = models.DecimalField(max_digits=10, decimal_places=2, default=0)

    class Meta:
        ordering = ['id']

    @property
    def costo_total(self):
        return float(self.costo_unidad or 0) * float(self.cantidad or 0)

    def __str__(self):
        return f"[{self.get_tipo_display()}] {self.referencia or 'Sin ref'} ({self.color or 'Sin color'}) — {self.cantidad}{self.unidad_medida}"


class CostoAdicionalInventario(models.Model):
    """Costos adicionales por ítem (tela, mano de obra, herrajes, etc.)
    No altera el costo_especifico original proveniente de la factura del proveedor."""
    inventario = models.ForeignKey(
        Inventario, on_delete=models.CASCADE, related_name='costos_adicionales'
    )
    descripcion = models.CharField(max_length=200)  # Ej: "Tela microfibra", "Mano de obra tapizado"
    valor = models.DecimalField(max_digits=12, decimal_places=2)
    fecha = models.DateField(default=timezone.localdate)

    class Meta:
        ordering = ['fecha', 'id']

    def __str__(self):
        return f"{self.descripcion} (${self.valor}) — {self.inventario.id_referencia}"


class FacturaProveedor(models.Model):
    ESTADO_CHOICES = [
        ('pagada', 'Pagada'),
        ('pendiente', 'Pendiente'),
        ('atrasada', 'Atrasada'),
        ('pago_en_proceso', 'Pago en proceso'),
        ('anulada', 'Anulada'),
    ]
    # No es unique=True a nivel global: distintos proveedores numeran sus propias
    # facturas de forma independiente, así que es normal y esperado que el mismo
    # número aparezca para dos proveedores distintos. Lo que sí debe evitarse es
    # repetir el mismo número para el MISMO proveedor — ver Meta.constraints.
    id_manual = models.CharField(max_length=50)
    valor = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    fecha_factura = models.DateTimeField(default=timezone.now, db_index=True)
    fecha_pago = models.DateField(null=True, blank=True)
    # fecha_pago conserva el contrato histórico: fecha límite acordada.
    fecha_pago_real = models.DateField(null=True, blank=True, editable=False)
    estado = models.CharField(max_length=50, choices=ESTADO_CHOICES, default='pendiente', db_index=True)
    proveedor = models.ForeignKey(Proveedor, on_delete=models.PROTECT, related_name='facturas_suministros', null=True, blank=True)
    observaciones = models.TextField(blank=True, null=True)
    comprobante_egreso = models.ForeignKey(
        'ordenes.ComprobanteEgreso',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='facturas',
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['id_manual', 'proveedor'], name='unique_id_manual_por_proveedor'),
        ]

    def __str__(self):
        return f"Factura {self.id_manual}"

class AjusteFactura(models.Model):
    """Adicional de una factura de proveedor (2026-10-28): un concepto que suma o resta un valor
    al total (p. ej. un transporte que cobra el proveedor o un descuento acordado)."""
    SUMA, RESTA = 'suma', 'resta'
    factura = models.ForeignKey(FacturaProveedor, on_delete=models.CASCADE, related_name='ajustes')
    concepto = models.CharField(max_length=200)
    tipo = models.CharField(max_length=5, choices=[(SUMA, 'Suma'), (RESTA, 'Resta')], default=SUMA)
    valor = models.DecimalField(max_digits=12, decimal_places=2)
    orden = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ['orden', 'id']

    @property
    def importe(self):
        return self.valor if self.tipo == self.SUMA else -self.valor


class DetalleFactura(SubcategoriaDeSuReferencia, models.Model):
    factura = models.ForeignKey(FacturaProveedor, on_delete=models.CASCADE, related_name='productos')
    referencia = models.ForeignKey(Referencia, on_delete=models.PROTECT, null=True)
    categoria = models.ForeignKey(Categoria, on_delete=models.SET_NULL, null=True, blank=True)
    subcategoria = models.ForeignKey(Subcategoria, on_delete=models.SET_NULL, null=True, blank=True)
    variacion = models.CharField(max_length=255, blank=True)
    costo = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    observacion = models.TextField(blank=True, null=True)
    disponibilidad = models.CharField(max_length=50, blank=True, null=True)
    estado_fisico = models.CharField(max_length=50, blank=True, null=True, default='nuevo')
    zona = models.ForeignKey(Zona, on_delete=models.SET_NULL, null=True, blank=True)
    venta_id = models.CharField(max_length=50, blank=True, null=True)
    imagen = models.URLField(max_length=500, blank=True, null=True)

    # Tracking de tela
    lleva_tela = models.BooleanField(default=False)
    tela_referencia = models.CharField(max_length=100, blank=True, null=True)
    tela_color = models.CharField(max_length=50, blank=True, null=True)
    tela_costo_metro = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    tela_cantidad_metros = models.DecimalField(max_digits=8, decimal_places=2, default=0)

    def __str__(self):
        return f"Detalle de Factura {self.factura.id_manual}"

class HistorialTraslado(models.Model):
    item_inventario = models.ForeignKey(Inventario, on_delete=models.PROTECT, related_name='historial_traslados')
    zona_origen = models.ForeignKey(Zona, on_delete=models.SET_NULL, null=True, blank=True, related_name='traslados_origen')
    zona_destino = models.ForeignKey(Zona, on_delete=models.SET_NULL, null=True, blank=True, related_name='traslados_destino')
    usuario = models.ForeignKey(CustomUser, on_delete=models.SET_NULL, null=True, blank=True)
    fecha = models.DateTimeField(default=timezone.now, db_index=True)
    observacion = models.TextField(blank=True, null=True)

    def __str__(self):
        return f"Traslado de {self.item_inventario.id_referencia} a {self.zona_destino}"

class RemisionSuministro(models.Model):
    ESTADO_CHOICES = [
        ('creada', 'Creada'),
        ('despachada', 'Despachada'),
        ('finalizada', 'Finalizada'),
        ('anulada', 'Anulada'),
        ('devuelta', 'Devuelta'),
    ]
    fecha_creacion = models.DateTimeField(auto_now_add=True, db_index=True)
    fecha_entrega = models.DateField(null=True, blank=True)
    hora_desde = models.TimeField(null=True, blank=True)
    hora_hasta = models.TimeField(null=True, blank=True)
    direccion_entrega = models.CharField(max_length=255, blank=True)
    ciudad = models.CharField(max_length=100, blank=True)
    barrio = models.CharField(max_length=100, blank=True)
    
    # Venta "principal" (la primera elegida). Se conserva para compatibilidad con el
    # listado, el calendario y el PDF; el conjunto completo de ventas entregadas en esta
    # remisión vive en `ventas` (casi siempre es una sola).
    orden_asociada = models.ForeignKey(Venta, on_delete=models.SET_NULL, null=True, blank=True, related_name='remisiones_suministros')
    ventas = models.ManyToManyField(Venta, related_name='remisiones_suministros_multi', blank=True)
    estado = models.CharField(max_length=50, choices=ESTADO_CHOICES, default='creada', db_index=True)

    # Datos del cliente propios de la remisión: se autocompletan desde la venta pero el
    # vendedor puede corregirlos (p. ej. quien recibe o un teléfono distinto).
    cliente_nombre = models.CharField(max_length=255, blank=True)
    cliente_documento = models.CharField(max_length=30, blank=True)
    cliente_telefono1 = models.CharField(max_length=30, blank=True)
    cliente_telefono2 = models.CharField(max_length=30, blank=True)
    creado_por = models.ForeignKey(CustomUser, on_delete=models.SET_NULL, null=True, blank=True, related_name='remisiones_creadas')
    
    sin_saldo = models.BooleanField(default=False)
    saldo = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    metodo_pago = models.CharField(max_length=100, blank=True)
    transportador_usuario = models.ForeignKey(CustomUser, on_delete=models.SET_NULL, null=True, blank=True, related_name='remisiones_transportadas')
    transportador = models.CharField(max_length=100, blank=True) # Fallback para "Otro" o nombres externos
    vendedor = models.ForeignKey(CustomUser, on_delete=models.SET_NULL, null=True, blank=True, related_name='remisiones_suministros')
    observacion = models.TextField(blank=True, null=True)
    # Novedades conocidas al crear la remisión (faltantes, entregas parciales, detalles
    # aceptados por el cliente…). Se imprimen en el recuadro "Novedades en la entrega".
    novedades = models.TextField(blank=True, default='')
    
    inventario_items = models.ManyToManyField(Inventario, related_name='remisiones_suministros', blank=True)
    nota_transportador = models.TextField(blank=True, null=True)
    costo_entrega = models.DecimalField(max_digits=10, decimal_places=2, default=0)

    def __str__(self):
        return f"Remisión Suministro {self.id}"


class RemisionItemManual(models.Model):
    """Producto a entregar que no sale del inventario: una línea de orden de pedido de la
    venta (`detalle_pedido`) o un producto escrito a mano (el inventario todavía no está
    completo). Categoría, subcategoría y referencia se sugieren desde el inventario; la
    descripción es la que ve el cliente y siempre se puede editar, porque el texto del
    pedido está escrito para el proveedor. `detalle_pedido` permite saber qué líneas ya se
    remisionaron para no volver a sugerirlas."""
    remision = models.ForeignKey(RemisionSuministro, on_delete=models.CASCADE, related_name='items_manuales')
    categoria = models.ForeignKey(Categoria, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    subcategoria = models.ForeignKey(Subcategoria, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    referencia = models.CharField(max_length=255, blank=True)
    descripcion = models.TextField(blank=True)
    # Tapizado para el cliente (material, referencia y color), tomado de la línea de venta.
    # Sin proveedor, precio ni metraje.
    tela = models.CharField(max_length=200, blank=True, default='')
    cantidad = models.PositiveIntegerField(default=1)
    venta = models.ForeignKey(Venta, on_delete=models.SET_NULL, null=True, blank=True, related_name='items_remision_manuales')
    detalle_pedido = models.ForeignKey('ordenes.DetallePedido', on_delete=models.SET_NULL, null=True, blank=True, related_name='items_remision_manuales')

    class Meta:
        ordering = ['id']

    def __str__(self):
        return f"{self.cantidad}x {self.referencia or self.descripcion[:40]} (Remisión {self.remision_id})"


class RemisionInventarioTexto(models.Model):
    """Descripción que ve el cliente para un producto de inventario, solo en esta remisión.
    Sin fila se imprime la del inventario (variación y observación); el inventario nunca
    se modifica."""
    remision = models.ForeignKey(RemisionSuministro, on_delete=models.CASCADE, related_name='textos_inventario')
    inventario = models.ForeignKey(Inventario, on_delete=models.CASCADE, related_name='+')
    # Vacía = la del inventario (la fila puede existir solo por la tela).
    descripcion = models.TextField(blank=True, default='')
    tela = models.CharField(max_length=200, blank=True, default='')

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['remision', 'inventario'], name='unique_texto_inventario_por_remision'),
        ]

    def __str__(self):
        return f"{self.inventario_id} en remisión {self.remision_id}"


class RemisionEvento(models.Model):
    """Historial de la remisión: quién la creó, reprogramó, despachó, entregó o anuló."""
    TIPO_CHOICES = [
        ('creada', 'Creada'),
        ('editada', 'Editada'),
        ('despachada', 'Despachada'),
        ('finalizada', 'Entregada'),
        ('devuelta', 'Devuelta'),
        ('anulada', 'Anulada'),
        ('reprogramada', 'Devuelta a programada'),
    ]
    remision = models.ForeignKey(RemisionSuministro, on_delete=models.CASCADE, related_name='eventos')
    tipo = models.CharField(max_length=20, choices=TIPO_CHOICES)
    detalle = models.TextField(blank=True)
    usuario = models.ForeignKey(CustomUser, on_delete=models.SET_NULL, null=True, blank=True, related_name='eventos_remision')
    fecha = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['fecha', 'id']

    def __str__(self):
        return f"Remisión {self.remision_id}: {self.tipo}"


class NovedadEntrega(models.Model):
    """Lo que NO se entregó al confirmar una remisión (P11-03, D04). La constancia
    de la entrega es la confirmación misma (evento 'finalizada' con usuario y
    fecha); aquí queda, por producto, qué volvió a bodega y por qué. Lo no
    entregado queda libre para otra remisión; nada se reabre por cambiar una
    etiqueta mientras la remisión sigue en ruta."""
    MOTIVO_CHOICES = [
        ('faltante', 'No iba en el viaje'),
        ('rechazado', 'El cliente no lo recibió'),
        ('danado', 'Llegó con daño'),
        ('otro', 'Otro'),
    ]
    remision = models.ForeignKey(RemisionSuministro, on_delete=models.CASCADE, related_name='novedades_entrega')
    inventario = models.ForeignKey(Inventario, on_delete=models.PROTECT, null=True, blank=True, related_name='novedades_entrega')
    item_manual = models.ForeignKey(RemisionItemManual, on_delete=models.CASCADE, null=True, blank=True, related_name='novedades_entrega')
    cantidad = models.PositiveIntegerField(default=1)
    motivo = models.CharField(max_length=20, choices=MOTIVO_CHOICES)
    detalle = models.TextField(blank=True)
    usuario = models.ForeignKey(CustomUser, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    fecha = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['id']
        constraints = [
            models.CheckConstraint(
                check=(models.Q(inventario__isnull=False, item_manual__isnull=True)
                       | models.Q(inventario__isnull=True, item_manual__isnull=False)),
                name='novedad_entrega_un_producto'),
            models.CheckConstraint(check=models.Q(cantidad__gte=1), name='novedad_entrega_cantidad_positiva'),
            models.UniqueConstraint(fields=['remision', 'inventario'], name='novedad_entrega_unica_inventario'),
            models.UniqueConstraint(fields=['remision', 'item_manual'], name='novedad_entrega_unica_manual'),
        ]

    def __str__(self):
        return f"No entregado en remisión {self.remision_id}: {self.inventario_id or self.item_manual_id}"


class MovimientoInventario(models.Model):
    """Bitácora de cada unidad (P11-02): qué cambió de su disponibilidad, zona,
    estado físico o venta, quién, por qué y con qué documento. `antes`/`despues`
    guardan solo los campos que cambiaron (ids para zona y venta). Disponibilidad
    = situación comercial/logística; estado físico = condición del mueble."""
    TIPO_CHOICES = [
        ('ingreso', 'Ingreso'),
        ('edicion', 'Edición'),
        ('traslado', 'Traslado'),
        ('reserva', 'Reservado en remisión'),
        ('despacho', 'Despachado'),
        ('entrega', 'Entregado'),
        ('liberacion', 'Vuelve a bodega'),
        ('devolucion_proveedor', 'Devuelto al proveedor'),
        ('venta_exhibicion', 'Vendida de exhibición'),
        ('libre_exhibicion', 'Vuelve a estar libre en exhibición'),
    ]
    item = models.ForeignKey(Inventario, on_delete=models.CASCADE, related_name='movimientos')
    tipo = models.CharField(max_length=30, choices=TIPO_CHOICES)
    fecha = models.DateTimeField(auto_now_add=True, db_index=True)
    usuario = models.ForeignKey(CustomUser, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    antes = models.JSONField(default=dict, blank=True)
    despues = models.JSONField(default=dict, blank=True)
    motivo = models.TextField(blank=True)
    # 'remision:12', 'factura:5'…
    documento = models.CharField(max_length=40, blank=True)

    class Meta:
        ordering = ['fecha', 'id']

    def __str__(self):
        return f"{self.item_id}: {self.tipo}"


class RechazoRecepcion(models.Model):
    """Mercancía que llegó y no se aceptó (P11-01). No se factura ni crea unidades:
    la línea de la orden sigue pendiente para la reposición; aquí queda cuánto,
    por qué y quién lo rechazó."""
    detalle_pedido = models.ForeignKey('ordenes.DetallePedido', on_delete=models.PROTECT, related_name='rechazos')
    cantidad = models.PositiveIntegerField()
    motivo = models.TextField()
    usuario = models.ForeignKey(CustomUser, on_delete=models.SET_NULL, null=True, related_name='+')
    fecha = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['fecha', 'id']
        constraints = [models.CheckConstraint(check=models.Q(cantidad__gte=1), name='rechazo_recepcion_cantidad_positiva')]

"""Productos de la venta ya pedidos y datos pendientes (2026-12-03).

- Lo ya pedido avisa, no bloquea: cambiar la cantidad, el grupo, la referencia o la tela de un
  producto con OP o pedido de tela se guarda con un aviso (la OP no cambia). Un producto sin
  cambios nunca avisa, y el cálculo del precio en vivo (que manda cantidad 1) no falla.
- Lo incompleto (tela, textos) no impide guardar: se pide lo que esté listo.
- «Agregar cojines incluidos»: el buscador del catálogo filtra los decorativos.
"""
from decimal import Decimal

from django.core.cache import cache

from listaprecios.models import GrupoTela, LineaProducto, VarianteProducto
from ordenes.models import DetallePedido, DireccionEntrega, OrdenPedido, ProveedorTela, Venta
from ordenes.tests import test_productos_venta as base
from ordenes.tests.utils import LottusTestCase


class YaPedidosYDatosPendientesTests(LottusTestCase):
    fila = base.ProductosVentaTests.fila
    guardar = base.ProductosVentaTests.guardar
    pedir = base.ProductosVentaTests.pedir

    def setUp(self):
        base.ProductosVentaTests.setUp(self)
        self.ariatex = ProveedorTela.objects.create(nombre_empresa='Ariatex ficticia')
        DireccionEntrega.objects.create(nombre=self.prov.nombre_empresa, detalles='Calle ficticia 1')

    def pedido(self):
        """Venta guardada con sus 2 unidades pedidas; devuelve los datos al día."""
        d = self.guardar()
        self.assertEqual(self.pedir(d).status_code, 201)
        return self.api_asesor.get(self.url).data

    def reenviar(self, d, **cambios):
        r = self.api_asesor.post(self.url, {'revision': d['revision'], 'lineas': [self.fila(id=d['lineas'][0]['id'], **cambios)]}, format='json')
        self.assertEqual(r.status_code, 200, r.data)
        return r.data

    def test_el_precio_en_vivo_no_falla_en_un_producto_con_varias_unidades_pedidas(self):
        # La pantalla calcula el precio por unidad (cantidad 1); antes respondía «Ya se pidieron 2
        # unidades…», el producto quedaba en rojo y no dejaba guardar aunque nadie lo tocara.
        d = self.pedido()
        r = self.api_asesor.post(self.url + 'calcular/', {**self.fila(id=d['lineas'][0]['id']), 'cantidad': 1, 'sin_texto_proveedor': True}, format='json')
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual(Decimal(r.data['precio_lista_unitario']), Decimal(230))

    def test_guardar_sin_cambios_un_producto_pedido_no_avisa(self):
        d = self.reenviar(self.pedido())
        self.assertEqual(d['avisos'], [])

    def test_cambiar_lo_ya_pedido_se_guarda_con_un_aviso(self):
        d = self.pedido()
        grupo2 = GrupoTela.objects.create(nombre='Grupo 2', precio_por_metro=20)
        d = self.reenviar(d, grupo_catalogo=grupo2.pk)
        self.assertEqual(d['lineas'][0]['grupo_catalogo'], grupo2.pk)
        [aviso] = d['avisos']
        self.assertIn('Sofá: ya se pidió en la OP', aviso)
        self.assertIn('grupo de tela', aviso)
        otra = self.referencia(self.proveedor('Proveedor ficticio B'), 'Otra referencia')
        d = self.reenviar(d, grupo_catalogo=grupo2.pk, referencia=otra.pk)
        self.assertEqual(d['lineas'][0]['referencia'], otra.pk)
        self.assertIn('anúlala para poder pedir el nuevo', d['avisos'][0])
        # Con la OP anulada, el producto vuelve a quedar por pedir y se puede quitar.
        OrdenPedido.objects.filter(venta=self.v).update(estado='anulado')
        d = self.api_asesor.get(self.url).data
        self.assertEqual(d['lineas'][0]['por_pedir'], 2)
        r = self.api_asesor.post(self.url, {'revision': d['revision'], 'lineas': []}, format='json')
        self.assertEqual(r.status_code, 200, r.data)
        self.assertIsNone(DetallePedido.objects.get().linea_venta_id)

    def test_tela_pedida_sin_color_se_completa_con_aviso(self):
        # «Pedir telas» no exige el color: antes el producto quedaba sin color, la pantalla lo
        # pedía en rojo y al escribirlo respondía «La tela de este producto ya se pidió».
        d = self.guardar([self.fila(tela_modo='aparte', tela_color='', tela_proveedor=self.ariatex.pk)])
        r = self.api_admin.post('/api/pedidos-telas/', {
            'proveedor': self.ariatex.pk, 'direccion_entrega': 'Lottus', 'estado': 'Pendiente', 'venta': self.v.pk,
            'detalles': [{'tela': 'Lino', 'cantidad': '4', 'linea_venta': d['lineas'][0]['id']}]}, format='json')
        self.assertEqual(r.status_code, 201, r.data)
        d = self.api_asesor.get(self.url).data
        self.assertEqual((d['lineas'][0]['tela_color'], d['lineas'][0]['tela_cantidad']), ('', '4.00'))
        tela = dict(tela_modo='aparte', tela_proveedor=self.ariatex.pk, tela_cantidad='4.00')
        self.assertEqual(self.reenviar(d, tela_color='', **tela)['avisos'], [])  # sin cambios, sin aviso
        d = self.reenviar(self.api_asesor.get(self.url).data, tela_color='Arena 03', **tela)
        self.assertEqual(d['lineas'][0]['tela_color'], 'Arena 03')
        [aviso] = d['avisos']
        self.assertIn(f'su tela ya se pidió (PT {r.data["id"]})', aviso)

    def test_se_pide_lo_listo_aunque_otro_producto_este_incompleto(self):
        d = self.guardar([self.fila(cantidad=1), self.fila(cantidad=1, tela_modo='', tela_referencia='', tela_color='', texto_proveedor='')])
        listo, incompleto = d['lineas']
        self.assertTrue(any('Producto 2' in p and 'indica si lleva tela' in p for p in d['gestion']['pendientes']))
        r = self.api_asesor.post(self.url + 'pedidos/', {'revision': d['revision'], 'fecha_esperada': '2026-10-20',
                                                         'lineas': [{'linea': listo['id'], 'cantidad': 1}]}, format='json')
        self.assertEqual(r.status_code, 201, r.data)
        d = self.api_asesor.get(self.url).data
        self.assertEqual([l['por_pedir'] for l in d['lineas']], [0, 1])
        # La gestión no se finaliza mientras falten datos o pedidos.
        r = self.api_asesor.post(f'/api/ventas/{self.v.pk}/gestion/', {'revision': d['revision'], 'accion': 'finalizar'}, format='json')
        self.assertEqual(r.status_code, 409, r.data)

    def test_una_venta_anulada_no_genera_pedidos(self):
        d = self.guardar()
        Venta.objects.filter(pk=self.v.pk).update(estado=Venta.ESTADO_ANULADA)
        r = self.pedir(d)
        self.assertEqual(r.status_code, 409, r.data)
        self.assertIn('anulada', str(r.data))

    def test_el_buscador_puede_mostrar_solo_los_cojines(self):
        cojines = LineaProducto.objects.create(nombre='Cojines', slug='cojines', es_decorativo=True, activo=True)
        VarianteProducto.objects.create(linea=cojines, categoria=self.variante.categoria, nombre='Cojín 45', costo_base=20,
                                        metraje_tela=1, costo_confirmado=True)
        self.variante.linea.activo = True
        self.variante.linea.save()
        VarianteProducto.objects.filter(pk=self.variante.pk).update(costo_confirmado=True)
        for linea in (cojines, self.variante.linea):
            self.vincular_subcategorias_catalogo(linea)
        cache.clear()
        nombres = lambda **p: [x['nombre'] for x in self.api_asesor.get('/api/productos-venta/catalogo/', p).data['results']]
        self.assertEqual(len(nombres()), 2)
        [cojin] = nombres(decorativos=1)
        self.assertIn('Cojín 45', cojin)
        self.assertEqual(nombres(decorativos=1, q='sofá'), [])

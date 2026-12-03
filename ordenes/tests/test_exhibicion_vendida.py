"""Exhibición vendida (2026-12-03).

Al vender la pieza de exhibición, el producto de la venta la lleva (una o varias unidades) y no se
pide al proveedor; lo que falte de la cantidad sí. La unidad queda de la venta y sigue en
exhibición hasta su remisión. La sala no se repone, se repone (igual o en otra tela o color, con una
orden de exhibición sin venta) o se repone más adelante.
"""
from datetime import date

from ordenes.models import DetallePedido, OrdenPedido
from ordenes.tests import test_productos_venta as base
from ordenes.tests.utils import LottusTestCase
from suministros.models import Inventario, ItemInventarioTelaCuero, MovimientoInventario


class ExhibicionVendidaTests(LottusTestCase):
    fila = base.ProductosVentaTests.fila
    guardar = base.ProductosVentaTests.guardar
    pedir = base.ProductosVentaTests.pedir

    def setUp(self):
        base.ProductosVentaTests.setUp(self)
        self.sala = Inventario.objects.create(id_referencia='SA1001', referencia=self.ref, disponibilidad='exhibicion')
        ItemInventarioTelaCuero.objects.create(inventario=self.sala, referencia='Rossi', color='Esmeralda')

    def vender(self, cantidad=1, **extra):
        return self.guardar([self.fila(cantidad=cantidad, exhibicion=[self.sala.pk], **extra)])

    def test_la_exhibicion_vendida_no_se_pide_y_queda_de_la_venta(self):
        d = self.vender()
        linea = d['lineas'][0]
        self.assertEqual((linea['por_pedir'], [u['id'] for u in linea['exhibicion']]), (0, ['SA1001']))
        self.assertEqual(linea['exhibicion'][0]['tela'], 'Rossi Esmeralda')
        self.sala.refresh_from_db()
        # Sigue en exhibición (la pieza está en la sala) hasta que sale en su remisión.
        self.assertEqual((self.sala.venta_id, self.sala.linea_venta_id, self.sala.disponibilidad), (self.v.pk, linea['id'], 'exhibicion'))
        mov = MovimientoInventario.objects.get(item=self.sala, tipo='venta_exhibicion')
        self.assertEqual((mov.despues, mov.documento), ({'venta': self.v.pk}, f'venta:{self.v.pk}'))
        self.assertIn('indica si se repone la exhibición', ' '.join(d['gestion']['pendientes']))
        self.assertEqual(self.pedir(d, 1).status_code, 409)  # no hay nada que pedir al proveedor

    def test_lo_que_no_sale_de_exhibicion_se_pide(self):
        d = self.vender(cantidad=2, reposicion='no')
        self.assertEqual(d['lineas'][0]['por_pedir'], 1)
        self.assertEqual(self.pedir(d, 2).status_code, 409)
        self.assertEqual(self.pedir(d, 1).status_code, 201)
        d = self.api_asesor.get(self.url).data
        self.assertEqual((d['lineas'][0]['por_pedir'], d['gestion']['pendientes']), (0, []))

    def test_solo_se_vende_una_unidad_libre_y_no_mas_de_lo_vendido(self):
        otra_venta = self.venta(self.asesor, valor='100', fecha=date(2026, 10, 1))
        ajena = Inventario.objects.create(id_referencia='SA1002', referencia=self.ref, disponibilidad='exhibicion', venta=otra_venta)
        r = self.api_asesor.post(self.url, {'revision': 0, 'lineas': [self.fila(cantidad=1, exhibicion=[ajena.pk])]}, format='json')
        self.assertEqual(r.status_code, 400, r.data)
        self.assertIn('ya no está libre', str(r.data['lineas'][0]['exhibicion']))
        segunda = Inventario.objects.create(id_referencia='SA1003', referencia=self.ref, disponibilidad='exhibicion')
        r = self.api_asesor.post(self.url, {'revision': 0, 'lineas': [self.fila(cantidad=1, exhibicion=[self.sala.pk, segunda.pk])]}, format='json')
        self.assertEqual(r.status_code, 400, r.data)
        self.assertIn('se venden 1', str(r.data))
        self.assertFalse(Inventario.objects.filter(venta=self.v).exists())

    def test_reponer_la_sala_en_otra_tela_crea_una_orden_de_exhibicion(self):
        d = self.vender(reposicion='pedir', reposicion_texto='Lino gris 04')
        self.assertEqual(d['lineas'][0]['reposicion_por_pedir'], 1)
        self.assertIn('falta pedir la reposición de la exhibición', ' '.join(d['gestion']['pendientes']))
        r = self.api_asesor.post(self.url + 'pedidos/', {'revision': d['revision'], 'fecha_esperada': '2026-12-20',
                                                         'reposiciones': [{'linea': d['lineas'][0]['id']}],
                                                         'ordenes': [{'proveedor': self.prov.pk, 'exhibicion': True, 'observacion': 'Para Lottus 2'}]}, format='json')
        self.assertEqual(r.status_code, 201, r.data)
        orden = OrdenPedido.objects.get(pk=r.data['ordenes'][0])
        self.assertEqual((orden.es_exhibicion, orden.venta_id, orden.tela), (True, None, 'Sin tela'))
        self.assertEqual(orden.observacion, f'Reposición de exhibición: se vendió en la venta {self.v.pk}. Para Lottus 2')
        det = DetallePedido.objects.get(orden=orden)
        self.assertEqual((det.cantidad, det.linea_venta_id, det.especificaciones), (1, None, 'Reposición de exhibición: Lino gris 04'))
        d = self.api_asesor.get(self.url).data
        self.assertEqual((d['lineas'][0]['reposicion_op'], d['lineas'][0]['reposicion_por_pedir'], d['gestion']['pendientes']), (orden.pk, 0, []))
        r = self.api_asesor.post(self.url + 'pedidos/', {'revision': d['revision'], 'fecha_esperada': '2026-12-20',
                                                         'reposiciones': [{'linea': d['lineas'][0]['id']}]}, format='json')
        self.assertEqual(r.status_code, 409, r.data)
        # Ya pedida: cambiar de idea avisa (la OP no cambia sola).
        r = self.api_asesor.post(self.url, {'revision': d['revision'], 'lineas': [self.fila(id=d['lineas'][0]['id'], cantidad=1, reposicion='no')]}, format='json')
        self.assertEqual(r.status_code, 200, r.data)
        self.assertIn(f'ya se pidió en la OP {orden.pk}', r.data['avisos'][0])
        # Con la OP anulada, la reposición vuelve a quedar por pedir.
        orden.estado = 'anulado'
        orden.save()
        r = self.api_asesor.post(self.url, {'revision': r.data['revision'], 'lineas': [self.fila(id=d['lineas'][0]['id'], cantidad=1, reposicion='pedir')]}, format='json')
        self.assertEqual((r.data['lineas'][0]['reposicion_op'], r.data['lineas'][0]['reposicion_por_pedir']), (None, 1))

    def test_reponer_igual_y_mas_adelante(self):
        d = self.vender(reposicion='pedir')
        r = self.api_asesor.post(self.url + 'pedidos/', {'revision': d['revision'], 'fecha_esperada': '2026-12-20',
                                                         'reposiciones': [{'linea': d['lineas'][0]['id']}]}, format='json')
        self.assertEqual(r.status_code, 201, r.data)
        self.assertEqual(DetallePedido.objects.get().especificaciones, 'Reposición de exhibición, igual a la vendida (Rossi Esmeralda).')
        DetallePedido.objects.all().delete()
        # «Más adelante» no la pide ni frena la gestión.
        d = self.api_asesor.get(self.url).data
        d = self.guardar([self.fila(id=d['lineas'][0]['id'], cantidad=1, reposicion='despues')], revision=d['revision'])
        self.assertEqual((d['lineas'][0]['reposicion'], d['lineas'][0]['reposicion_por_pedir'], d['gestion']['pendientes']), ('despues', 0, []))

    def test_quitar_la_exhibicion_la_deja_libre_otra_vez(self):
        d = self.vender(reposicion='no')
        # Una pantalla anterior (sin la clave) conserva la unidad.
        d = self.guardar([self.fila(id=d['lineas'][0]['id'], cantidad=1)], revision=d['revision'])
        self.assertEqual(len(d['lineas'][0]['exhibicion']), 1)
        d = self.guardar([self.fila(id=d['lineas'][0]['id'], cantidad=1, exhibicion=[])], revision=d['revision'])
        self.assertEqual((d['lineas'][0]['exhibicion'], d['lineas'][0]['por_pedir'], d['lineas'][0]['reposicion']), ([], 1, ''))
        self.sala.refresh_from_db()
        self.assertEqual((self.sala.venta_id, self.sala.linea_venta_id, self.sala.disponibilidad), (None, None, 'exhibicion'))
        self.assertTrue(MovimientoInventario.objects.filter(item=self.sala, tipo='libre_exhibicion').exists())

    def test_quitar_el_producto_libera_la_unidad_salvo_si_ya_va_en_remision(self):
        d = self.vender(reposicion='no')
        Inventario.objects.filter(pk=self.sala.pk).update(disponibilidad='por_despachar')
        r = self.api_asesor.post(self.url, {'revision': d['revision'], 'lineas': []}, format='json')
        self.assertEqual(r.status_code, 400, r.data)
        self.assertIn('ya va en una remisión', str(r.data))
        Inventario.objects.filter(pk=self.sala.pk).update(disponibilidad='exhibicion')
        r = self.api_asesor.post(self.url, {'revision': d['revision'], 'lineas': []}, format='json')
        self.assertEqual(r.status_code, 200, r.data)
        self.sala.refresh_from_db()
        self.assertEqual((self.sala.venta_id, self.sala.linea_venta_id), (None, None))

    def test_todo_de_exhibicion_no_pide_tela_ni_texto(self):
        d = self.vender(reposicion='no', tela_modo='aparte', tela_referencia='', tela_color='', texto_proveedor='')
        self.assertEqual(d['gestion']['pendientes'], [])
        r = self.api_asesor.post(f'/api/ventas/{self.v.pk}/gestion/', {'revision': d['revision'], 'accion': 'finalizar'}, format='json')
        self.assertEqual(r.status_code, 200, r.data)

    def test_buscar_unidades_libres_en_exhibicion(self):
        otra_venta = self.venta(self.asesor, valor='100', fecha=date(2026, 10, 1))
        Inventario.objects.create(id_referencia='SA1002', referencia=self.ref, disponibilidad='exhibicion', venta=otra_venta)
        Inventario.objects.create(id_referencia='SA1003', referencia=self.ref, disponibilidad='entregado')
        Inventario.objects.create(id_referencia='ME2000', referencia=self.referencia(self.prov, 'Mesa Roble'), disponibilidad='exhibicion')
        url = self.url + 'exhibicion/'
        ids = lambda **p: [u['id'] for u in self.api_asesor.get(url, p).data['results']]
        self.assertEqual(ids(referencia=self.ref.pk), ['SA1001'])
        self.assertEqual(ids(q='roble'), ['ME2000'])
        self.assertEqual(sorted(ids()), ['ME2000', 'SA1001'])
        self.assertEqual(self.api(self.otro).get(url).status_code, 404)

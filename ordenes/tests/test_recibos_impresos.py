"""Recibos de caja digitales e impresos (2026-12-07): la hoja en blanco toma su número de la
serie de los digitales, queda a nombre de quien la pidió y se digitaliza con ese número."""
from ordenes.models import ReciboCaja, ReciboImpreso, RegistroAuditoria
from ordenes.recibos_impresos import MAX_PENDIENTES
from ordenes.tests.utils import LottusTestCase


class RecibosImpresosTests(LottusTestCase):
    def setUp(self):
        self.admin = self.crear_usuario('admin_ri', role='administrador')
        self.vendedor = self.crear_usuario('vend_ri', role='vendedor', first_name='Ana', last_name='Ruiz', telefono='300 123 4567')
        self.otro = self.crear_usuario('vend_ri_otro', role='vendedor')
        self.caja = self.crear_usuario('caja_ri', role='auxiliar')
        self.permisos('vendedor', ['VER_PROPIAS_VENTAS', 'ACCESO_RECIBOS', 'CREAR_RECIBO'])
        self.v = self.venta(self.vendedor)
        self.ajena = self.venta(self.otro)

    def imprimir(self, usuario, **headers):
        return self.api(usuario).post('/api/recibos-caja/impresos/crear/', {}, format='json', **headers)

    def crear_recibo(self, usuario, **datos):
        cuerpo = {'venta': self.v.id, 'pagos': [{'metodo_pago': 'Davivienda', 'valor': '100'}], **datos}
        return self.api(usuario).post('/api/recibos-caja/crear/', cuerpo, format='json')

    def anular(self, usuario, numero, motivo='La hoja se dañó'):
        return self.api(usuario).put(f'/api/recibos-caja/impresos/{numero}/anular/', {'motivo': motivo}, format='json')

    def test_la_hoja_toma_la_serie_de_los_digitales_y_queda_a_nombre_del_asesor(self):
        r = self.imprimir(self.vendedor)
        self.assertEqual(r.status_code, 201, r.data)
        self.assertEqual((r.data['numero'], r.data['estado']), (10100, 'pendiente'))
        self.assertEqual((r.data['usuario_nombre'], r.data['usuario_telefono']), ('Ana Ruiz', '300 123 4567'))
        self.assertTrue(RegistroAuditoria.objects.filter(accion='recibo_impreso.crear', objeto_id='10100').exists())
        # El siguiente digital no repite el número de la hoja, y la vista previa tampoco.
        self.assertEqual(self.api(self.admin).get('/api/recibos-caja/siguiente-numero/').data['numero'], 10101)
        digital = self.crear_recibo(self.vendedor, numero_automatico=True)
        self.assertEqual((digital.data['id'], digital.data['origen'], digital.data['creado_por_nombre']), (10101, 'digital', 'Ana Ruiz'))
        self.assertEqual(self.imprimir(self.vendedor).data['numero'], 10102)

    def test_digitalizar_la_hoja_crea_el_recibo_con_su_numero(self):
        numero = self.imprimir(self.vendedor).data['numero']
        pagos = [{'metodo_pago': 'Efectivo', 'valor': '50'}, {'metodo_pago': 'Bold', 'valor': '30'}]
        # El asesor que la llenó no la digitaliza: solo administrador o auxiliar.
        r = self.crear_recibo(self.vendedor, id=numero, pagos=pagos)
        self.assertEqual(r.status_code, 403)
        self.assertIn('Solo administrador o auxiliar', r.data['error'])
        self.assertEqual(ReciboImpreso.objects.get(pk=numero).estado, 'pendiente')
        r = self.crear_recibo(self.caja, id=numero, pagos=pagos)
        self.assertEqual(r.status_code, 201, r.data)
        self.assertEqual((r.data['id'], r.data['origen'], r.data['estado']), (numero, 'impreso', 'Parcial'))
        hoja = ReciboImpreso.objects.get(pk=numero)
        self.assertEqual((hoja.estado, hoja.recibo_id, hoja.digitalizado_por), ('digitalizado', numero, self.caja))
        self.assertIsNotNone(hoja.digitalizado_en)
        # Ya digitalizada: el número no se repite y la hoja no se anula.
        self.assertEqual(self.crear_recibo(self.caja, id=numero).status_code, 400)
        self.assertEqual(self.anular(self.vendedor, numero).status_code, 400)

    def test_numero_de_la_serie_mal_digitado_o_anulado_se_rechaza(self):
        r = self.crear_recibo(self.caja, id=10150)
        self.assertEqual(r.status_code, 400)
        self.assertIn('no es de un recibo impreso', r.data['error'])
        self.assertFalse(ReciboCaja.objects.filter(pk=10150).exists())
        numero = self.imprimir(self.vendedor).data['numero']
        self.assertEqual(self.anular(self.vendedor, numero).status_code, 200)
        r = self.crear_recibo(self.caja, id=numero)
        self.assertEqual(r.status_code, 400)
        self.assertIn('fue anulado', r.data['error'])
        # Los talonarios de papel (antes de la serie) siguen con su número, también solo por caja.
        self.assertEqual(self.crear_recibo(self.vendedor, id=4950).status_code, 403)
        r = self.crear_recibo(self.caja, id=4950)
        self.assertEqual((r.status_code, r.data['origen']), (201, 'papel'))

    def test_si_la_venta_no_sirve_la_hoja_sigue_por_digitalizar(self):
        numero = self.imprimir(self.vendedor).data['numero']
        self.assertEqual(self.crear_recibo(self.caja, id=numero, venta=999999).status_code, 404)
        self.assertEqual(ReciboImpreso.objects.get(pk=numero).estado, 'pendiente')
        # Administrador y auxiliar digitalizan en cualquier venta, aunque sea ajena y ya entregada.
        self.ajena.estado = 'entregado'
        self.ajena.save(update_fields=['estado'])
        r = self.crear_recibo(self.admin, id=numero, venta=self.ajena.id)
        self.assertEqual(r.status_code, 201, r.data)
        self.assertEqual(ReciboImpreso.objects.get(pk=numero).digitalizado_por, self.admin)

    def test_cada_asesor_ve_sus_hojas_y_el_administrador_todas(self):
        mia = self.imprimir(self.vendedor).data['numero']
        ajena = self.imprimir(self.otro).data['numero']
        usada = self.imprimir(self.vendedor).data['numero']
        self.crear_recibo(self.caja, id=usada)
        listar = lambda u, q='': [x['numero'] for x in self.api(u).get(f'/api/recibos-caja/impresos/{q}').data]
        self.assertEqual(listar(self.vendedor), [mia])
        self.assertEqual(listar(self.vendedor, '?estado=todos'), [usada, mia])
        self.assertEqual(listar(self.admin), [ajena, mia])
        self.assertEqual(listar(self.admin, '?estado=digitalizado'), [usada])
        self.assertEqual(self.api(self.admin).get('/api/recibos-caja/impresos/?estado=otro').status_code, 400)

    def test_anular_exige_motivo_y_ser_de_quien_la_pidio_o_editar_recibos(self):
        numero = self.imprimir(self.vendedor).data['numero']
        self.assertEqual(self.anular(self.vendedor, numero, motivo='  ').status_code, 400)
        self.assertEqual(self.anular(self.otro, numero).status_code, 404)  # no la ve
        r = self.anular(self.admin, numero, motivo='Se imprimió torcida')
        self.assertEqual((r.status_code, r.data['estado'], r.data['motivo_anulacion']), (200, 'anulado', 'Se imprimió torcida'))
        self.assertEqual(self.anular(self.vendedor, numero).status_code, 400)  # ya anulada
        self.assertTrue(RegistroAuditoria.objects.filter(accion='recibo_impreso.anular', objeto_id=str(numero)).exists())
        # Quien ve todas las ventas pero no edita recibos no anula hojas ajenas.
        self.permisos('auxiliar', ['VER_TODAS_VENTAS', 'ACCESO_RECIBOS', 'CREAR_RECIBO'])
        auxiliar = self.crear_usuario('aux_ri', role='auxiliar')
        otra = self.imprimir(self.vendedor).data['numero']
        self.assertEqual(self.anular(auxiliar, otra).status_code, 403)

    def test_tope_de_hojas_sin_digitalizar_por_asesor(self):
        numeros = [self.imprimir(self.vendedor).data['numero'] for _ in range(MAX_PENDIENTES)]
        r = self.imprimir(self.vendedor)
        self.assertEqual(r.status_code, 400)
        self.assertIn('sin digitalizar', r.data['error'])
        self.assertEqual(self.imprimir(self.otro).status_code, 201)  # el tope es por asesor
        self.anular(self.vendedor, numeros[0])
        self.assertEqual(self.imprimir(self.vendedor).status_code, 201)

    def test_reintento_no_toma_otro_numero_y_sin_permiso_no_imprime(self):
        r1 = self.imprimir(self.vendedor, HTTP_IDEMPOTENCY_KEY='clave-1')
        r2 = self.imprimir(self.vendedor, HTTP_IDEMPOTENCY_KEY='clave-1')
        self.assertEqual((r1.data['numero'], r2.data['numero']), (10100, 10100))
        self.assertEqual(ReciboImpreso.objects.count(), 1)
        # Fuera del rol vendedor, imprimir exige «Crear recibo».
        self.permisos('marketing', ['VER_TODAS_VENTAS', 'ACCESO_RECIBOS'])
        marketing = self.crear_usuario('mkt_imp', role='marketing')
        self.assertEqual(self.imprimir(marketing).status_code, 403)
        self.permisos('marketing', ['CREAR_RECIBO'])
        self.assertEqual(self.imprimir(marketing).status_code, 201)
        self.assertEqual(self.api(self.vendedor).get('/api/recibos-caja/impresos/').status_code, 200)

    def test_el_rol_vendedor_imprime_y_anula_sus_hojas_sin_permisos(self):
        self.permisos('vendedor', [])
        r = self.imprimir(self.vendedor)
        self.assertEqual((r.status_code, r.data['usuario_nombre']), (201, 'Ana Ruiz'))
        self.assertEqual([h['numero'] for h in self.api(self.vendedor).get('/api/recibos-caja/impresos/').data], [r.data['numero']])
        self.assertEqual(self.anular(self.otro, r.data['numero']).status_code, 404)  # no es suya
        self.assertEqual(self.anular(self.vendedor, r.data['numero']).status_code, 200)
        # Sin «Acceso a Recibos» cada quien ve solo sus hojas, aunque su rol vea todas las ventas.
        marketing = self.crear_usuario('mkt_ri', role='marketing')
        self.assertEqual(self.api(marketing).get('/api/recibos-caja/impresos/').data, [])

    def test_la_migracion_marca_digitales_solo_los_que_dio_la_serie(self):
        import importlib
        from django.apps import apps
        from ordenes.models import ConsecutivoDocumento
        migracion = importlib.import_module('ordenes.migrations.0092_recibos_impresos')
        ConsecutivoDocumento.objects.create(serie='recibo_caja_automatico', ultimo=10101)
        for numero in (4998, 10100, 10101, 32831):
            ReciboCaja.objects.create(id=numero, venta=self.v)
        migracion.origen_de_los_existentes(apps, None)
        origenes = dict(ReciboCaja.objects.values_list('id', 'origen'))
        self.assertEqual(origenes, {4998: 'papel', 10100: 'digital', 10101: 'digital', 32831: 'papel'})
        ConsecutivoDocumento.objects.all().delete()
        ReciboCaja.objects.update(origen='')
        migracion.origen_de_los_existentes(apps, None)  # sin serie: ninguno es digital
        self.assertEqual(set(ReciboCaja.objects.values_list('origen', flat=True)), {'papel'})

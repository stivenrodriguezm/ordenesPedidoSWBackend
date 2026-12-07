"""Quién agrega recibos de caja (2026-12-07):

- Cualquier usuario agrega recibos digitales a sus ventas (principal o compartida), sin permiso
  especial, y nunca a ventas ajenas, aunque su rol vea todas las ventas.
- Solo administrador y auxiliar digitalizan recibos en papel (hoja impresa o talonario), en
  cualquier venta.
- Administrador y auxiliar agregan recibos digitales a ventas ajenas, salvo si ya están entregadas.
"""
from ordenes.models import ReciboCaja
from ordenes.tests.utils import LottusTestCase


class PermisosRecibosTests(LottusTestCase):
    def setUp(self):
        self.vendedor = self.crear_usuario('vend_pr')
        self.otro = self.crear_usuario('vend_pr_otro')
        self.aux = self.crear_usuario('aux_pr', role='auxiliar')
        self.admin = self.crear_usuario('admin_pr', role='administrador')
        self.permisos('vendedor', [])  # sin ningún permiso configurado
        self.propia = self.venta(self.vendedor)
        self.compartida = self.venta(self.otro)
        self.compartida.vendedores_compartidos.add(self.vendedor)
        self.ajena = self.venta(self.otro)
        self.entregada = self.venta(self.otro, estado='entregado')

    def crear(self, usuario, venta, **datos):
        cuerpo = {'numero_automatico': True, 'venta': venta.pk, 'pagos': [{'metodo_pago': 'Bold', 'valor': '100'}], **datos}
        return self.api(usuario).post('/api/recibos-caja/crear/', cuerpo, format='json')

    def test_cualquier_usuario_agrega_recibos_digitales_solo_a_sus_ventas(self):
        r = self.crear(self.vendedor, self.propia)
        self.assertEqual((r.status_code, r.data['origen'], r.data['creado_por_nombre']), (201, 'digital', 'vend_pr'))
        self.assertEqual(self.crear(self.vendedor, self.compartida).status_code, 201)
        self.assertEqual(self.crear(self.vendedor, self.ajena).status_code, 404)
        # Ver todas las ventas no lo deja agregar recibos a las ajenas.
        self.permisos('vendedor', ['VER_TODAS_VENTAS', 'ACCESO_RECIBOS', 'CREAR_RECIBO'])
        self.assertEqual(self.crear(self.vendedor, self.ajena).status_code, 404)
        # Un rol sin ventas (ni permisos) no agrega recibos a ninguna.
        marketing = self.crear_usuario('mkt_pr', role='marketing')
        self.assertEqual(self.crear(marketing, self.ajena).status_code, 404)
        self.assertEqual(ReciboCaja.objects.count(), 2)

    def test_solo_administrador_y_auxiliar_digitalizan_recibos_en_papel(self):
        r = self.crear(self.vendedor, self.propia, numero_automatico=False, id=4950)
        self.assertEqual(r.status_code, 403)
        self.permisos('vendedor', ['VER_TODAS_VENTAS', 'ACCESO_RECIBOS', 'CREAR_RECIBO', 'EDITAR_RECIBO', 'APROBAR_RECIBO'])
        self.assertEqual(self.crear(self.vendedor, self.propia, numero_automatico=False, id=4950).status_code, 403)
        # Auxiliar y administrador: en cualquier venta, también ajena y ya entregada.
        r = self.crear(self.aux, self.entregada, numero_automatico=False, id=4950)
        self.assertEqual((r.status_code, r.data['origen']), (201, 'papel'))
        self.assertEqual(self.crear(self.admin, self.ajena, numero_automatico=False, id=4951).status_code, 201)
        self.assertFalse(ReciboCaja.objects.filter(origen='digital').exists())

    def test_administrador_y_auxiliar_no_agregan_digitales_a_ventas_ajenas_entregadas(self):
        self.assertEqual(self.crear(self.aux, self.ajena).status_code, 201)
        self.assertEqual(self.crear(self.admin, self.ajena).status_code, 201)
        for usuario in (self.aux, self.admin):
            r = self.crear(usuario, self.entregada)
            self.assertEqual(r.status_code, 400)
            self.assertIn('ya fue entregada', r.data['error'])
        # En su propia venta entregada sí, como cualquier asesor.
        suya = self.venta(self.aux, estado='entregado')
        self.assertEqual(self.crear(self.aux, suya).status_code, 201)
        self.assertEqual(self.crear(self.vendedor, self.venta(self.vendedor, estado='entregado')).status_code, 201)

    def test_sin_acceso_a_recibos_ve_solo_los_de_sus_ventas(self):
        mio = self.crear(self.vendedor, self.propia).data['id']
        ReciboCaja.objects.create(id=4990, venta=self.ajena)
        listar = lambda u: [x['id'] for x in self.api(u).get('/api/recibos-caja/').data['results']]
        self.assertEqual(listar(self.vendedor), [mio])
        self.assertEqual(self.api(self.vendedor).get('/api/recibos-caja/siguiente-numero/').status_code, 200)
        # Un rol que ve todas las ventas pero no tiene «Acceso a Recibos» no ve recibos ajenos.
        marketing = self.crear_usuario('mkt_pr', role='marketing')
        self.assertEqual(listar(marketing), [])
        self.assertEqual(set(listar(self.aux)), {mio, 4990})

    def test_la_lista_de_ventas_del_formulario_sigue_las_mismas_reglas(self):
        ids = lambda u: set(self.api(u).get('/api/get-pendientes-ids/?para=recibos').data)
        self.assertEqual(ids(self.vendedor), {self.propia.pk, self.compartida.pk})
        self.permisos('vendedor', ['VER_TODAS_VENTAS'])
        self.assertEqual(ids(self.vendedor), {self.propia.pk, self.compartida.pk})
        # Administrador y auxiliar: todas las pendientes; las entregadas no salen.
        for usuario in (self.aux, self.admin):
            self.assertEqual(ids(usuario), {self.propia.pk, self.compartida.pk, self.ajena.pk})

"""Duplicar una referencia (2026-12-03): p. ej. Santorini pasa de T&C a Gerardo Urrea sin que lo
anterior (pedidos, facturas, inventario, ventas y precios de T&C) cambie."""
from datetime import date
from decimal import Decimal

from django.core.cache import cache

from listaprecios.models import (
    CargoVariante, ComponenteJuego, DisposicionReferenciaPrecio, EspecialLinea, GrupoTela, LineaProducto, Multiplicador,
    PrecioVariante, VarianteProducto,
)
from ordenes.models import DetallePedido, OrdenPedido, Referencia, RegistroAuditoria
from suministros.models import Categoria, Subcategoria
from .utils import LottusTestCase


class DuplicarReferenciaTests(LottusTestCase):
    def setUp(self):
        cache.clear()
        Multiplicador.objects.all().delete()
        Multiplicador.objects.create(nombre='General', valor=2, es_general=True)
        self.admin = self.crear_usuario('admin_duplicar', 'administrador')
        self.c = self.api(self.admin)
        self.tyc, self.gerardo = self.proveedor('T&C ficticio'), self.proveedor('Gerardo ficticio')
        self.ref = self.referencia(self.tyc, 'Santorini')
        self.sala = Categoria.objects.create(nombre='Sala duplicar')
        self.sofa = Subcategoria.objects.create(categoria=self.sala, nombre='Sofá 3 puestos')
        self.poltrona = Subcategoria.objects.create(categoria=self.sala, nombre='Poltrona')
        self.ref.categorias.add(self.sala)
        self.ref.subcategorias.add(self.sofa, self.poltrona)
        self.grupo = GrupoTela.objects.create(nombre='Grupo duplicar', precio_por_metro=10000)

    def con_precios(self):
        r = self.c.post('/api/listaprecios/lineas/', {'referencia': self.ref.pk}, format='json')
        self.assertEqual(r.status_code, 201, r.data)
        linea = LineaProducto.objects.get(pk=r.data['id'])
        sofa = linea.variantes.get(subcategoria=self.sofa)
        r = self.c.patch(f'/api/listaprecios/variantes/{sofa.pk}/', {'costo_base': 900000, 'metraje_tela': '8.5'}, format='json')
        self.assertEqual(r.status_code, 200, r.data)
        r = self.c.patch(f'/api/listaprecios/variantes/{sofa.pk}/', {'publicado': True}, format='json')
        self.assertEqual(r.status_code, 200, r.data)
        reclino = EspecialLinea.objects.create(linea=linea, nombre='Reclinable', valor=150000)
        CargoVariante.objects.create(variante=sofa, descripcion='Reclinable', valor=150000, opcional=True, especial=reclino)
        CargoVariante.objects.create(variante=sofa, descripcion='Transporte', valor=120000, tipo='transporte', unidades_por_transporte=1)
        PrecioVariante.objects.create(variante=sofa, grupo=self.grupo, precio_manual=Decimal('2500000'))
        return linea, sofa

    def duplicar(self, **datos):
        return self.c.post(f'/api/referencias/{self.ref.pk}/duplicar/', {'proveedor': self.gerardo.pk, **datos}, format='json')

    def test_copia_con_otro_proveedor_y_sus_propias_subcategorias_sin_tocar_la_original(self):
        orden = OrdenPedido.objects.create(proveedor=self.tyc, usuario=self.admin, fecha_esperada=date.today())
        DetallePedido.objects.create(orden=orden, referencia=self.ref, subcategoria=self.sofa, cantidad=1, especificaciones='Gris')
        r = self.duplicar()
        self.assertEqual(r.status_code, 201, r.data)
        nueva = Referencia.objects.get(pk=r.data['referencia']['id'])
        self.assertEqual((nueva.nombre, nueva.proveedor_id), ('Santorini', self.gerardo.pk))
        self.assertEqual(list(nueva.categorias.all()), [self.sala])
        subs = list(nueva.subcategorias.all())
        self.assertEqual(sorted(s.nombre for s in subs), ['Poltrona', 'Sofá 3 puestos'])
        self.assertFalse({s.pk for s in subs} & {self.sofa.pk, self.poltrona.pk}, 'Cada referencia tiene sus propias subcategorías')
        self.assertEqual(r.data['subcategorias'], 2)
        # La original y lo pedido a T&C siguen igual.
        self.ref.refresh_from_db()
        self.assertEqual(self.ref.proveedor_id, self.tyc.pk)
        self.assertEqual(set(self.ref.subcategorias.values_list('pk', flat=True)), {self.sofa.pk, self.poltrona.pk})
        detalle = DetallePedido.objects.get(orden=orden)
        self.assertEqual((detalle.orden.proveedor_id, detalle.referencia_id, detalle.subcategoria_id), (self.tyc.pk, self.ref.pk, self.sofa.pk))
        registro = RegistroAuditoria.objects.get(accion='referencia.duplicada')
        self.assertEqual((registro.objeto_id, registro.detalle['origen'], registro.detalle['proveedor']), (str(nueva.pk), self.ref.pk, 'Gerardo ficticio'))

    def test_la_lista_de_precios_se_copia_identica_con_costos_y_publicacion(self):
        # «Duplicar es poner todo igual hasta precios» (2026-12-03): antes quedaba en borrador con el costo en blanco.
        linea, sofa = self.con_precios()
        r = self.duplicar()
        self.assertEqual(r.status_code, 201, r.data)
        self.assertEqual(r.data['fichas'], 2)
        copia = LineaProducto.objects.get(referencia_id=r.data['referencia']['id'])
        self.assertEqual(copia.activo, linea.activo)
        nuevo = copia.variantes.get(nombre='Sofá 3 puestos')
        self.assertEqual((nuevo.costo_base, nuevo.costo_confirmado, nuevo.publicado, nuevo.metraje_tela), (Decimal('900000'), True, True, Decimal('8.50')))
        sin_costo = copia.variantes.get(nombre='Poltrona')
        self.assertEqual((sin_costo.costo_confirmado, sin_costo.publicado), (False, False), 'Lo que no tenía costo sigue igual')
        self.assertNotEqual(nuevo.subcategoria_id, self.sofa.pk)
        cargos = {c.descripcion: c for c in nuevo.cargos.all()}
        self.assertEqual(set(cargos), {'Reclinable', 'Transporte'})
        self.assertEqual(cargos['Reclinable'].especial.linea_id, copia.pk, 'El especial también se copia')
        self.assertEqual((cargos['Transporte'].tipo, cargos['Transporte'].unidades_por_transporte), ('transporte', 1))
        self.assertEqual(nuevo.precios.get(grupo=self.grupo).precio_manual, Decimal('2500000'))
        # La de T&C sigue publicada con su costo.
        sofa.refresh_from_db()
        self.assertEqual((sofa.costo_base, sofa.costo_confirmado, sofa.publicado), (Decimal('900000'), True, True))
        self.assertEqual(EspecialLinea.objects.filter(linea=linea).count(), 1)
        # La copia da el mismo precio de venta que la original y su costo se cambia sin tocar la de T&C.
        precio = lambda v: self.c.get(f'/api/listaprecios/variantes/{v.pk}/').data
        self.assertTrue(precio(sofa)['precios_venta'])
        self.assertEqual(precio(nuevo)['precios_venta'], precio(sofa)['precios_venta'])
        r = self.c.patch(f'/api/listaprecios/variantes/{nuevo.pk}/', {'costo_base': 950000}, format='json')
        self.assertEqual(r.status_code, 200, r.data)
        sofa.refresh_from_db()
        self.assertEqual(sofa.costo_base, Decimal('900000'))

    def test_queda_en_el_mismo_lugar_de_la_lista_y_retirada_igual(self):
        DisposicionReferenciaPrecio.objects.create(clave='santorini', orden=[self.poltrona.pk, self.sofa.pk], retiradas=[self.sofa.pk], revision=3)
        r = self.duplicar()
        nueva = Referencia.objects.get(pk=r.data['referencia']['id'])
        sofa, poltrona = (nueva.subcategorias.get(nombre=n).pk for n in ('Sofá 3 puestos', 'Poltrona'))
        d = DisposicionReferenciaPrecio.objects.get(clave='santorini')
        self.assertEqual((d.orden, d.retiradas, d.revision), ([self.poltrona.pk, poltrona, self.sofa.pk, sofa], [self.sofa.pk, sofa], 4))

    def test_con_otro_nombre_es_otra_referencia_con_su_propio_orden(self):
        DisposicionReferenciaPrecio.objects.create(clave='santorini', orden=[self.poltrona.pk, self.sofa.pk], retiradas=[])
        r = self.duplicar(nombre='  Santorini   Plus ', proveedor=self.tyc.pk)
        self.assertEqual(r.status_code, 201, r.data)
        nueva = Referencia.objects.get(pk=r.data['referencia']['id'])
        self.assertEqual((nueva.nombre, nueva.proveedor_id), ('Santorini Plus', self.tyc.pk))
        orden = DisposicionReferenciaPrecio.objects.get(clave='santorini plus').orden
        self.assertEqual(orden, [nueva.subcategorias.get(nombre='Poltrona').pk, nueva.subcategorias.get(nombre='Sofá 3 puestos').pk])
        self.assertEqual(DisposicionReferenciaPrecio.objects.get(clave='santorini').orden, [self.poltrona.pk, self.sofa.pk])

    def test_no_se_repite_la_referencia_en_el_mismo_proveedor(self):
        for datos in ({'proveedor': self.tyc.pk}, {'proveedor': self.tyc.pk, 'nombre': 'SANTORÍNI'}):
            r = self.duplicar(**datos)
            self.assertEqual(r.status_code, 400)
            self.assertIn('ya tiene la referencia', str(r.data['proveedor']))
        self.duplicar()
        r = self.duplicar()
        self.assertEqual(r.status_code, 400, 'Gerardo ya tiene su Santorini')
        self.assertEqual(self.duplicar(proveedor='').status_code, 400)
        self.assertEqual(Referencia.objects.filter(nombre='Santorini').count(), 2)

    def test_agrupaciones_con_el_mismo_nombre_no_se_copian_y_con_otro_si(self):
        linea, sofa = self.con_precios()
        poltrona = linea.variantes.get(subcategoria=self.poltrona)
        juego_sub = Subcategoria.objects.create(categoria=self.sala, nombre='Juego de sala')
        self.ref.subcategorias.add(juego_sub)
        juego = VarianteProducto.objects.create(linea=linea, subcategoria=juego_sub, categoria_referencia=self.sala, nombre='Juego de sala',
                                                costo_confirmado=True, publicado=True)
        ComponenteJuego.objects.create(juego=juego, variante=sofa, cantidad=1, orden=0)
        ComponenteJuego.objects.create(juego=juego, variante=poltrona, cantidad=2, orden=1)
        self.assertEqual(self.c.get(f'/api/referencias/{self.ref.pk}/duplicar/').data,
                         {'subcategorias': 3, 'fichas': 3, 'agrupaciones': ['Juego de sala'], 'copia_precios': True})

        r = self.duplicar()
        self.assertEqual(r.status_code, 201, r.data)
        self.assertEqual((r.data['subcategorias'], r.data['fichas']), (2, 2))
        self.assertIn('«Juego de sala» son de toda la referencia', r.data['avisos'][0])
        self.assertFalse(Referencia.objects.get(pk=r.data['referencia']['id']).subcategorias.filter(nombre='Juego de sala').exists())

        r = self.duplicar(nombre='Santorini II')
        self.assertEqual((r.data['subcategorias'], r.data['fichas'], r.data['avisos']), (3, 3, []))
        copia = LineaProducto.objects.get(referencia_id=r.data['referencia']['id'])
        nuevo = copia.variantes.get(nombre='Juego de sala')
        self.assertEqual([(c.variante.linea_id, c.variante.nombre, c.cantidad) for c in nuevo.componentes.all()],
                         [(copia.pk, 'Sofá 3 puestos', 1), (copia.pk, 'Poltrona', 2)])
        self.assertEqual((nuevo.costo_confirmado, nuevo.publicado), (True, True), 'Igual que la original')

    def test_permisos(self):
        self.con_precios()
        vendedor = self.api(self.crear_usuario('vendedor_duplicar', 'vendedor'))
        self.permisos('vendedor', ['VER_LISTA_PRECIOS'])
        self.assertEqual(vendedor.post(f'/api/referencias/{self.ref.pk}/duplicar/', {'proveedor': self.gerardo.pk}, format='json').status_code, 403)
        # Quien administra referencias sin editar la lista de precios copia la referencia sin precios.
        self.permisos('auxiliar', ['ADMINISTRAR_REFERENCIAS'])
        auxiliar = self.api(self.crear_usuario('auxiliar_duplicar', 'auxiliar'))
        self.assertFalse(auxiliar.get(f'/api/referencias/{self.ref.pk}/duplicar/').data['copia_precios'])
        r = auxiliar.post(f'/api/referencias/{self.ref.pk}/duplicar/', {'proveedor': self.gerardo.pk}, format='json')
        self.assertEqual((r.status_code, r.data['subcategorias'], r.data['fichas']), (201, 2, 0))
        self.assertFalse(LineaProducto.objects.filter(referencia_id=r.data['referencia']['id']).exists())

    def test_una_referencia_con_historia_no_cambia_de_proveedor(self):
        datos = {'nombre': 'Santorini', 'proveedor': self.gerardo.pk, 'categorias': [self.sala.pk], 'subcategorias': [self.sofa.pk, self.poltrona.pk]}
        orden = OrdenPedido.objects.create(proveedor=self.tyc, usuario=self.admin, fecha_esperada=date.today())
        DetallePedido.objects.create(orden=orden, referencia=self.ref, cantidad=1, especificaciones='Gris')
        r = self.c.put(f'/api/referencias/{self.ref.pk}/', datos, format='json')
        self.assertEqual(r.status_code, 400)
        self.assertIn('usa «Duplicar»', str(r.data['proveedor']))
        self.ref.refresh_from_db()
        self.assertEqual(self.ref.proveedor_id, self.tyc.pk)
        # Lo demás sí se edita, y una referencia sin historia sí cambia de proveedor.
        r = self.c.put(f'/api/referencias/{self.ref.pk}/', {**datos, 'proveedor': self.tyc.pk, 'nombre': 'Santorini nueva'}, format='json')
        self.assertEqual(r.status_code, 200, r.data)
        sin_historia = self.referencia(self.tyc, 'Recién creada')
        r = self.c.patch(f'/api/referencias/{sin_historia.pk}/', {'proveedor': self.gerardo.pk}, format='json')
        self.assertEqual(r.status_code, 200, r.data)

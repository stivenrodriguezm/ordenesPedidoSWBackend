"""Regresiones de recibos de caja (H03, H09, H15 · P03-01, P03-04 · anexo A)."""
from decimal import Decimal

from ordenes.models import Caja, PagoReciboCaja, ReciboCaja
from ordenes.tests.utils import LottusTestCase


class ConfirmacionPagoTests(LottusTestCase):
    def setUp(self):
        self.admin = self.crear_usuario('admin', role='administrador')
        self.dueno = self.crear_usuario('owner', role='vendedor')
        self.v = self.venta(self.dueno)
        self.rc = ReciboCaja.objects.create(id=9900, venta=self.v)
        self.pago = PagoReciboCaja.objects.create(recibo=self.rc, metodo_pago='Davivienda', valor='50', estado='Pendiente')

    def test_transfer_changed_to_cash_missing_cash_movement(self):
        c = self.api(self.admin)
        r1 = c.put('/api/recibos-caja/9900/editar/', {
            'pagos_pendientes': [{'id': self.pago.pk, 'metodo_pago': 'Efectivo', 'valor': '50'}],
        }, format='json')
        self.assertEqual(r1.status_code, 200, r1.data)
        r2 = c.patch(f'/api/recibos-caja/pagos/{self.pago.pk}/confirmar/', {}, format='json')
        self.assertIn(r2.status_code, (200, 400))
        self.v.refresh_from_db(); self.pago.refresh_from_db()
        # Exactamente un abono y un movimiento de caja, sin importar el camino.
        self.assertEqual(self.v.abono, Decimal('50'))
        self.assertEqual(self.v.saldo, Decimal('950'))
        self.assertEqual(self.pago.estado, 'Confirmado')
        self.assertEqual(Caja.objects.filter(tipo='ingreso').count(), 1)
        self.assertEqual(self.saldo_caja(), Decimal('50'))

    def test_doble_confirmacion_abona_una_vez(self):
        c = self.api(self.admin)
        self.assertEqual(c.patch(f'/api/recibos-caja/pagos/{self.pago.pk}/confirmar/', {}, format='json').status_code, 200)
        self.assertEqual(c.patch(f'/api/recibos-caja/pagos/{self.pago.pk}/confirmar/', {}, format='json').status_code, 200)
        self.v.refresh_from_db()
        self.assertEqual(self.v.abono, Decimal('50'))
        self.assertEqual(Caja.objects.count(), 0)  # transferencia no toca caja

    def test_confirmar_efectivo_pendiente_crea_movimiento(self):
        """Un pago en efectivo pendiente (datos heredados) se confirma con su ingreso de caja."""
        p = PagoReciboCaja.objects.create(recibo=self.rc, metodo_pago='Efectivo', valor='30', estado='Pendiente')
        r = self.api(self.admin).patch(f'/api/recibos-caja/pagos/{p.pk}/confirmar/', {}, format='json')
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.saldo_caja(), Decimal('30'))
        self.v.refresh_from_db()
        self.assertEqual(self.v.abono, Decimal('30'))


class CrearReciboTests(LottusTestCase):
    def setUp(self):
        self.admin = self.crear_usuario('admin', role='administrador')
        self.v = self.venta(self.crear_usuario('owner'))

    def test_recibo_efectivo_aplica_abono_y_caja(self):
        r = self.api(self.admin).post('/api/recibos-caja/crear/', {
            'id': 501, 'venta': self.v.id, 'pagos': [{'metodo_pago': 'Efectivo', 'valor': '100'}],
        }, format='json')
        self.assertEqual(r.status_code, 201, r.data)
        self.v.refresh_from_db()
        self.assertEqual(self.v.abono, Decimal('100'))
        self.assertEqual(self.saldo_caja(), Decimal('100'))

    def test_fallo_en_segunda_linea_no_deja_nada(self):
        r = self.api(self.admin).post('/api/recibos-caja/crear/', {
            'id': 502, 'venta': self.v.id,
            'pagos': [{'metodo_pago': 'Efectivo', 'valor': '100'}, {'metodo_pago': 'Inventado', 'valor': '5'}],
        }, format='json')
        self.assertEqual(r.status_code, 400)
        self.assertFalse(ReciboCaja.objects.filter(id=502).exists())
        self.v.refresh_from_db()
        self.assertEqual(self.v.abono, Decimal('0'))
        self.assertEqual(Caja.objects.count(), 0)

    def test_editar_recibo_invalido_no_guarda_cabecera(self):
        rc = ReciboCaja.objects.create(id=503, venta=self.v, nota='original')
        PagoReciboCaja.objects.create(recibo=rc, metodo_pago='Davivienda', valor='10')
        r = self.api(self.admin).put('/api/recibos-caja/503/editar/', {
            'nota': 'cambiada', 'pagos_pendientes': [{'metodo_pago': 'Inventado', 'valor': '5'}],
        }, format='json')
        self.assertEqual(r.status_code, 400)
        rc.refresh_from_db()
        self.assertEqual(rc.nota, 'original')
        self.assertEqual(rc.pagos.count(), 1)

    def test_recibo_de_venta_ajena_para_vendedor(self):
        vendedor = self.crear_usuario('seller')
        self.permisos('vendedor', ['CREAR_RECIBO'])
        r = self.api(vendedor).post('/api/recibos-caja/crear/', {
            'id': 504, 'venta': self.v.id, 'pagos': [{'metodo_pago': 'Davivienda', 'valor': '10'}],
        }, format='json')
        self.assertIn(r.status_code, (403, 404))
        self.assertFalse(ReciboCaja.objects.filter(id=504).exists())

class TotalesRecibosTests(LottusTestCase):
    def setUp(self):
        self.admin = self.crear_usuario('admin', role='administrador')
        self.dueno = self.crear_usuario('owner', role='vendedor')
        self.v = self.venta(self.dueno)
        self.rc = ReciboCaja.objects.create(id=9901, venta=self.v)
        PagoReciboCaja.objects.create(recibo=self.rc, metodo_pago='Efectivo', valor='50', estado='Confirmado')
        PagoReciboCaja.objects.create(recibo=self.rc, metodo_pago='Davivienda', valor='70', estado='Pendiente')

    def test_total_filtrado_suma_pagos_del_conjunto(self):
        c = self.api(self.admin)
        r = c.get('/api/recibos-caja/')
        self.assertEqual(r.status_code, 200)
        self.assertEqual(Decimal(str(r.data['totales_filtrados']['valor'])), Decimal('120'))
        # Con filtro de medio, el total es el de los pagos de ese medio.
        r = c.get('/api/recibos-caja/', {'medio_pago': 'Efectivo'})
        self.assertEqual(Decimal(str(r.data['totales_filtrados']['valor'])), Decimal('50'))


class DesconfirmarPagoTests(LottusTestCase):
    """(2026-11-26) Un administrador deshace la confirmación de un pago para corregir el recibo
    (p. ej. quedó en la venta equivocada) y lo vuelve a confirmar; caja no se edita."""
    def setUp(self):
        self.admin = self.crear_usuario('admin', role='administrador')
        self.aux = self.crear_usuario('aux', role='auxiliar')
        self.permisos('auxiliar', ['EDITAR_RECIBO', 'APROBAR_RECIBO', 'VER_RECIBOS'])
        self.v = self.venta(self.crear_usuario('owner'))
        self.otra = self.venta(self.crear_usuario('otro'))
        self.c = self.api(self.admin)

    def recibo(self, metodo, valor='300'):
        r = self.c.post('/api/recibos-caja/crear/', {'id': 4843, 'venta': self.v.id, 'pagos': [{'metodo_pago': metodo, 'valor': valor}]}, format='json')
        self.assertEqual(r.status_code, 201, r.data)
        pago = PagoReciboCaja.objects.get(recibo_id=4843)
        if pago.estado == 'Pendiente':
            self.assertEqual(self.c.patch(f'/api/recibos-caja/pagos/{pago.pk}/confirmar/', {}, format='json').status_code, 200)
        return PagoReciboCaja.objects.get(pk=pago.pk)

    def mover(self, pago):
        """Desconfirmar → cambiar la venta → confirmar otra vez."""
        r = self.c.patch(f'/api/recibos-caja/pagos/{pago.pk}/desconfirmar/', {'motivo': 'Quedó en la venta equivocada'}, format='json')
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual(r.data['recibo']['pagos'][0]['estado'], 'Pendiente')
        r = self.c.put('/api/recibos-caja/4843/editar/', {'venta': self.otra.id, 'pagos_pendientes': [
            {'id': pago.pk, 'metodo_pago': pago.metodo_pago, 'valor': str(pago.valor)}]}, format='json')
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual(self.c.patch(f'/api/recibos-caja/pagos/{pago.pk}/confirmar/', {}, format='json').status_code, 200)
        self.v.refresh_from_db(); self.otra.refresh_from_db(); pago.refresh_from_db()
        self.assertEqual((self.v.abono, self.v.saldo), (Decimal('0'), Decimal('1000')))
        self.assertEqual((self.otra.abono, self.otra.saldo), (Decimal('300'), Decimal('700')))
        self.assertEqual(pago.estado, 'Confirmado')
        self.assertIn('Desconfirmado', pago.confirmacion)
        self.assertIn('Quedó en la venta equivocada', pago.confirmacion)

    def test_efectivo_sale_y_vuelve_a_entrar_a_caja_con_la_venta_correcta(self):
        pago = self.recibo('Efectivo')
        self.mover(pago)
        movs = list(Caja.objects.order_by('id').values_list('tipo', 'valor', 'concepto', 'reversa_de_id'))
        primero = Caja.objects.order_by('id').first()
        self.assertEqual([(t, v, c) for t, v, c, _ in movs], [
            ('ingreso', Decimal('300'), f'OC. {self.v.id}, RC. 4843'),
            ('egreso', Decimal('300'), 'Reversión RC. 4843 (desconfirmado)'),
            ('ingreso', Decimal('300'), f'OC. {self.otra.id}, RC. 4843')])
        self.assertEqual(movs[1][3], primero.pk)
        self.assertEqual(self.saldo_caja(), Decimal('300'))
        # Si después se anula, se revierte el ingreso vigente (el segundo), no el ya revertido.
        self.assertEqual(self.c.put('/api/recibos-caja/4843/anular/', {}, format='json').status_code, 200)
        ultimo = Caja.objects.order_by('-id').first()
        self.assertEqual((ultimo.tipo, ultimo.reversa_de_id), ('egreso', Caja.objects.filter(tipo='ingreso').order_by('-id').first().pk))
        self.assertEqual(self.saldo_caja(), Decimal('0'))

    def test_transferencia_mueve_el_abono_sin_tocar_caja(self):
        self.mover(self.recibo('Bancolombia'))
        self.assertEqual(Caja.objects.count(), 0)

    def test_solo_administrador_y_con_motivo(self):
        pago = self.recibo('Bancolombia')
        r = self.api(self.aux).patch(f'/api/recibos-caja/pagos/{pago.pk}/desconfirmar/', {'motivo': 'x'}, format='json')
        self.assertEqual(r.status_code, 403)
        self.assertEqual(self.c.patch(f'/api/recibos-caja/pagos/{pago.pk}/desconfirmar/', {'motivo': ' '}, format='json').status_code, 400)
        pago.refresh_from_db(); self.v.refresh_from_db()
        self.assertEqual((pago.estado, self.v.abono), ('Confirmado', Decimal('300')))

    def test_sin_efectivo_en_caja_no_cambia_nada(self):
        pago = self.recibo('Efectivo')
        from ordenes.servicios import registrar_movimiento_caja
        from django.db import transaction
        with transaction.atomic():
            registrar_movimiento_caja(self.admin, 'egreso', Decimal('250'), 'Pago a proveedor')
        r = self.c.patch(f'/api/recibos-caja/pagos/{pago.pk}/desconfirmar/', {'motivo': 'Error'}, format='json')
        self.assertEqual(r.status_code, 400, r.data)
        self.assertIn('Saldo insuficiente', str(r.data))
        pago.refresh_from_db(); self.v.refresh_from_db()
        self.assertEqual((pago.estado, self.v.abono, self.saldo_caja()), ('Confirmado', Decimal('300'), Decimal('50')))

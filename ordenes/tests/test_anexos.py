"""Anexo a compra (2026-12-05): la hoja para llenar a mano con el número de la venta, en esta
computadora (PDF) o en la Ricoh de la oficina, y la marca «Anexo impreso» de la venta. Datos ficticios."""
import base64
from io import BytesIO

from django.core.cache import cache
from pypdf import PdfReader

from impresion import servicios as s
from impresion.models import Impresora, TrabajoImpresion
from ordenes.models import RegistroAuditoria
from .utils import LottusTestCase


class AnexoVentaTests(LottusTestCase):
    def setUp(self):
        cache.clear()
        self.permisos('vendedor', ['VER_VENTAS'])
        self.vendedor = self.crear_usuario('vend_anexo')
        self.c = self.api(self.vendedor)
        self.v = self.venta(self.vendedor, valor='2000000')
        _, h = s.nuevo_token()
        self.imp = Impresora.objects.create(nombre='Ricoh ficticia', ubicacion='Oficina principal', token_hash=h)

    def test_en_esta_computadora_entrega_el_pdf_y_marca_la_venta(self):
        self.assertIs(self.c.get(f'/api/ventas/{self.v.pk}/').data['tiene_anexo'], False)
        r = self.c.post(f'/api/ventas/{self.v.pk}/anexo/')
        self.assertEqual((r.status_code, r.data['id'], r.data['tiene_anexo']), (200, self.v.pk, True))
        pdf = PdfReader(BytesIO(base64.b64decode(r.data['pdf'])))
        self.assertEqual(len(pdf.pages), 4, 'Dos copias, cada una con su frente y su respaldo')
        self.assertIn(f'No. {self.v.pk}', pdf.pages[0].extract_text())
        self.assertIs(self.c.get(f'/api/ventas/{self.v.pk}/').data['tiene_anexo'], True)
        # Volver a imprimirlo no repite la bitácora.
        self.c.post(f'/api/ventas/{self.v.pk}/anexo/')
        self.assertEqual(RegistroAuditoria.objects.filter(accion='venta.anexo_registrado', objeto_id=str(self.v.pk)).count(), 1)

    def test_en_la_oficina_dos_copias_a_doble_cara(self):
        url = f'/api/ventas/{self.v.pk}/anexo/imprimir/'
        r = self.c.post(url, {'impresora': self.imp.pk}, format='json')
        self.assertEqual(r.status_code, 409, 'Un agente que no imprime PDF a doble cara no recibe anexos')
        self.assertIn('Actualiza el agente', r.data['error'])
        self.assertEqual(self.c.post(url, {'impresora': 999}, format='json').status_code, 400)

        s.registrar_capacidades(self.imp.pk, admite_pdf=True, doble_cara=True)
        with self.captureOnCommitCallbacks(execute=True):
            r = self.c.post(url, {'impresora': self.imp.pk}, format='json')
        self.assertEqual((r.status_code, r.data['estado'], r.data['copias']), (201, 'pendiente', 2))
        t = TrabajoImpresion.objects.get(pk=r.data['id'])
        self.assertEqual((t.titulo, t.copias, t.doble_cara, t.html), (f'Anexo a compra No. {self.v.pk}', 2, True, ''))
        self.assertEqual(len(PdfReader(BytesIO(base64.b64decode(t.pdf))).pages), 2, 'Una copia en el PDF; la Ricoh saca dos')
        self.assertIs(self.c.get(f'/api/ventas/{self.v.pk}/').data['tiene_anexo'], True)

    def test_solo_de_las_ventas_que_se_ven(self):
        otra = self.venta(self.crear_usuario('vend_otro'))
        self.assertEqual(self.c.post(f'/api/ventas/{otra.pk}/anexo/').status_code, 404)
        self.permisos('vendedor', [])
        self.assertEqual(self.c.post(f'/api/ventas/{self.v.pk}/anexo/').status_code, 403)
        self.v.refresh_from_db()
        self.assertFalse(self.v.tiene_anexo)

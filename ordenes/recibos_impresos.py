"""Recibos de caja impresos (2026-12-07): se acabaron los talonarios de papel.

Un asesor pide una hoja de recibo en blanco: la plataforma le da el siguiente número de la
serie de recibos (la misma de los digitales, desde 10100) y la deja a su nombre. La hoja
(carta, con el recibo dos veces: original para el cliente y copia para Lottus) se imprime,
se llena a mano y luego se digitaliza creando el recibo de caja con ese mismo número. Digitalizar
lo hacen solo los roles administrador y auxiliar (`crear_recibo_caja`).

- Un número desde 10100 escrito a mano solo se acepta si es de una hoja impresa por
  digitalizar; así un número mal digitado no se roba uno de la serie.
- La hoja no se borra: si se daña o no se usa, se anula con motivo (quien la pidió o quien
  edita recibos).
- Imprimen el rol vendedor siempre y los demás roles con «Crear recibo» (2026-12-07).
- Cada asesor tiene como máximo MAX_PENDIENTES hojas sin digitalizar.
"""
from django.db import transaction
from django.utils import timezone
from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import BasePermission, IsAuthenticated
from rest_framework.response import Response

from .models import CustomUser, ReciboImpreso
from .permissions import tiene_permiso_codigo, ve_todas_las_ventas
from .recibos_comprobantes import PRIMER_NUMERO_AUTOMATICO, siguiente_numero_automatico
from .serializers import ReciboImpresoSerializer
from .servicios import ErrorNegocio, auditar, idempotente

MAX_PENDIENTES = 10
MAX_LISTADO = 200


def impresos_visibles(request):
    """Quien ve los recibos de todas las ventas ve todas las hojas; los demás, solo las suyas."""
    qs = ReciboImpreso.objects.select_related('usuario', 'anulado_por')
    if tiene_permiso_codigo(request, 'VER_RECIBOS') and ve_todas_las_ventas(request):
        return qs
    return qs.filter(usuario=request.user)


def impreso_para_digitalizar(numero):
    """Con el número escrito a mano en un recibo nuevo: None si es de talonario (menor a la
    serie); la hoja impresa, bloqueada, si se puede digitalizar; ErrorNegocio si no."""
    if numero < PRIMER_NUMERO_AUTOMATICO:
        return None
    impreso = ReciboImpreso.objects.select_for_update().filter(pk=numero).first()
    if impreso is None:
        raise ErrorNegocio(
            f'El No. {numero} no es de un recibo impreso desde la plataforma. Los números desde '
            f'{PRIMER_NUMERO_AUTOMATICO} los asigna la plataforma: revisa el número escrito en el recibo '
            'o crea el recibo como digital.', campo='error')
    if impreso.estado == ReciboImpreso.ANULADO:
        raise ErrorNegocio(f'El recibo impreso No. {numero} fue anulado: no se puede digitalizar.', campo='error')
    if impreso.estado != ReciboImpreso.PENDIENTE:
        raise ErrorNegocio(f'El recibo impreso No. {numero} ya se digitalizó.', campo='error')
    return impreso


def marcar_digitalizado(impreso, recibo, usuario):
    impreso.estado, impreso.recibo = ReciboImpreso.DIGITALIZADO, recibo
    impreso.digitalizado_por, impreso.digitalizado_en = usuario, timezone.now()
    impreso.save(update_fields=['estado', 'recibo', 'digitalizado_por', 'digitalizado_en'])


class _PuedeImprimir(BasePermission):
    """(2026-12-07) El asesor llena la hoja con el cliente: el rol vendedor siempre imprime,
    aunque su rol no tenga «Crear recibo»; los demás roles necesitan ese permiso."""
    def has_permission(self, request, view):
        return request.user.role == 'vendedor' or tiene_permiso_codigo(request, 'CREAR_RECIBO')


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def listar_recibos_impresos(request):
    """GET /api/recibos-caja/impresos/?estado=pendiente|digitalizado|anulado|todos (por defecto, pendiente)."""
    estado = request.query_params.get('estado') or ReciboImpreso.PENDIENTE
    qs = impresos_visibles(request)
    if estado != 'todos':
        if estado not in dict(ReciboImpreso.ESTADO_CHOICES):
            return Response({'error': 'Estado inválido.'}, status=status.HTTP_400_BAD_REQUEST)
        qs = qs.filter(estado=estado)
    return Response(ReciboImpresoSerializer(qs.order_by('-numero')[:MAX_LISTADO], many=True).data)


@api_view(['POST'])
@permission_classes([IsAuthenticated, _PuedeImprimir])
@idempotente('recibo_impreso.crear')
@transaction.atomic
def crear_recibo_impreso(request):
    """POST /api/recibos-caja/impresos/crear/ — toma el siguiente número para una hoja en blanco."""
    # Bloquear al usuario serializa sus pedidos simultáneos y hace exacto el tope.
    CustomUser.objects.select_for_update().filter(pk=request.user.pk).exists()
    pendientes = ReciboImpreso.objects.filter(usuario=request.user, estado=ReciboImpreso.PENDIENTE).count()
    if pendientes >= MAX_PENDIENTES:
        return Response({'error': f'Tienes {pendientes} recibos impresos sin digitalizar. Digitaliza o anula '
                                  'alguno antes de imprimir otro.'}, status=status.HTTP_400_BAD_REQUEST)
    impreso = ReciboImpreso.objects.create(numero=siguiente_numero_automatico(), usuario=request.user)
    auditar(request.user, 'recibo_impreso.crear', impreso)
    return Response(ReciboImpresoSerializer(impreso).data, status=status.HTTP_201_CREATED)


@api_view(['PUT'])
@permission_classes([IsAuthenticated])  # quien la pidió o quien edita recibos (se revisa abajo)
@transaction.atomic
def anular_recibo_impreso(request, numero):
    """PUT /api/recibos-caja/impresos/{numero}/anular/ {motivo} — la hoja no se usará."""
    motivo = str(request.data.get('motivo') or '').strip()
    if not motivo:
        return Response({'error': 'Escribe el motivo de la anulación.'}, status=status.HTTP_400_BAD_REQUEST)
    if not impresos_visibles(request).filter(pk=numero).exists():
        return Response({'error': 'Recibo impreso no encontrado.'}, status=status.HTTP_404_NOT_FOUND)
    impreso = ReciboImpreso.objects.select_for_update().get(pk=numero)
    if impreso.usuario_id != request.user.pk and not tiene_permiso_codigo(request, 'EDITAR_RECIBO'):
        return Response({'error': 'Solo quien lo imprimió o quien edita recibos puede anularlo.'}, status=status.HTTP_403_FORBIDDEN)
    if impreso.estado == ReciboImpreso.DIGITALIZADO:
        return Response({'error': f'Ya se digitalizó: si hay que deshacerlo, anula el recibo de caja No. {impreso.recibo_id}.'},
                        status=status.HTTP_400_BAD_REQUEST)
    if impreso.estado == ReciboImpreso.ANULADO:
        return Response({'error': 'Este recibo impreso ya está anulado.'}, status=status.HTTP_400_BAD_REQUEST)
    impreso.estado, impreso.motivo_anulacion = ReciboImpreso.ANULADO, motivo[:1000]
    impreso.anulado_por, impreso.anulado_en = request.user, timezone.now()
    impreso.save(update_fields=['estado', 'motivo_anulacion', 'anulado_por', 'anulado_en'])
    auditar(request.user, 'recibo_impreso.anular', impreso, {'motivo': impreso.motivo_anulacion})
    return Response(ReciboImpresoSerializer(impreso).data)

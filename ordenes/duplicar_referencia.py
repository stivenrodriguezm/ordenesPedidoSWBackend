"""Duplicar una referencia (2026-12-03), p. ej. para pasarla a otro proveedor (Santorini de T&C →
Santorini de Gerardo Urrea) sin tocar lo anterior.

La original no cambia: sus pedidos, facturas, inventario, ventas y precios siguen con su proveedor.
La copia nace con el proveedor y el nombre elegidos, sus categorías y una subcategoría propia por
cada una de la original (mismo orden en la lista y retiradas igual). Si la original tiene lista de
precios, se copia idéntica (2026-12-03, lo pidió el usuario: «duplicar es poner todo igual hasta
precios»): costos, su confirmación y publicación, consumos, cargos, opcionales, especiales y precios
manuales. Antes la copia quedaba en borrador con el costo en blanco.

Las agrupaciones (conjuntos) no tienen proveedor: con el mismo nombre la copia queda en el mismo
grupo y la agrupación sigue siendo de todos (se cambian sus piezas a las del nuevo proveedor), así
que no se copia. Con otro nombre sí, con las piezas de la copia.
"""
from django.db import transaction
from rest_framework.exceptions import ValidationError

from listaprecios.disposicion import clave_referencia
from listaprecios.models import (
    CargoVariante, ComponenteJuego, DisposicionReferenciaPrecio, EspecialLinea, LineaProducto, PrecioVariante, VarianteProducto,
)
from suministros.models import Subcategoria
from .models import Referencia


def agrupaciones(referencia):
    """Subcategorías de la referencia que en su lista de precios son agrupaciones."""
    return {v.subcategoria_id: v.nombre_catalogo for v in VarianteProducto.objects.filter(
        linea__referencia=referencia, componentes__isnull=False).select_related('linea', 'subcategoria').distinct()}


def resumen(referencia):
    """Lo que se copiaría, para mostrarlo antes de duplicar."""
    linea = LineaProducto.objects.filter(referencia=referencia).first()
    return {
        'subcategorias': referencia.subcategorias.count(),
        'fichas': linea.variantes.count() if linea else 0,
        'agrupaciones': sorted(agrupaciones(referencia).values()),
    }


def _validar(original, proveedor, nombre):
    nombre = ' '.join((nombre or original.nombre).split())
    if not nombre or len(nombre) > 255:
        raise ValidationError({'nombre': 'Escribe un nombre de 1 a 255 caracteres.'})
    clave = clave_referencia(nombre)
    if any(clave_referencia(n) == clave for n in Referencia.objects.filter(proveedor=proveedor).values_list('nombre', flat=True)):
        raise ValidationError({'proveedor': f'{proveedor.nombre_empresa} ya tiene la referencia «{nombre}».'})
    return nombre


def _copiar_disposicion(original, nueva, mapa):
    """La copia ocupa en la lista el lugar de la original y queda retirada donde ella lo esté."""
    origen = DisposicionReferenciaPrecio.objects.select_for_update().filter(clave=clave_referencia(original.nombre)).first()
    if origen is None:
        return
    if clave_referencia(nueva.nombre) == origen.clave:
        def junto(lista):
            return [x for pk in lista for x in ([pk, mapa[pk]] if pk in mapa else [pk])]
        destino, orden, retiradas = origen, junto(origen.orden), junto(origen.retiradas)
    else:
        destino = DisposicionReferenciaPrecio.objects.select_for_update().filter(clave=clave_referencia(nueva.nombre)).first()
        if destino is None:
            destino = DisposicionReferenciaPrecio(clave=clave_referencia(nueva.nombre), orden=[], retiradas=[], revision=0)
        orden = destino.orden + [mapa[pk] for pk in origen.orden if pk in mapa]
        retiradas = destino.retiradas + [mapa[pk] for pk in origen.retiradas if pk in mapa]
    if (orden, retiradas) != (destino.orden, destino.retiradas):
        destino.orden, destino.retiradas, destino.revision = orden, retiradas, destino.revision + 1
        destino.save()


def _copiar_precios(original, nueva, subs, avisos):
    """Copia idéntica la lista de precios de la original. Devuelve cuántas fichas copió."""
    linea = LineaProducto.objects.filter(referencia=original).first()
    if linea is None:
        return 0
    copia = LineaProducto.objects.create(
        referencia=nueva, nombre=nueva.nombre[:150], slug=f'referencia-{nueva.pk}', es_decorativo=linea.es_decorativo,
        notas=linea.notas, fotos=list(linea.fotos or []), activo=linea.activo, orden=linea.orden)
    especiales = {e.pk: EspecialLinea.objects.create(linea=copia, nombre=e.nombre, descripcion=e.descripcion, valor=e.valor,
                                                     orden=e.orden, configuracion=e.configuracion)
                  for e in linea.especiales.all()}
    variantes = [v for v in linea.variantes.prefetch_related('cargos', 'precios', 'componentes__variante__subcategoria', 'componentes__variante__linea')
                 if v.subcategoria_id in subs]
    fichas = {}
    for v in variantes:
        fichas[v.pk] = VarianteProducto.objects.create(
            linea=copia, categoria_id=v.categoria_id, categoria_referencia_id=v.categoria_referencia_id, subcategoria_id=subs[v.subcategoria_id],
            nombre=v.nombre, orden=v.orden, costo_base=v.costo_base, costo_confirmado=v.costo_confirmado, publicado=v.publicado,
            metraje_tela=v.metraje_tela, decimetraje_cuero=v.decimetraje_cuero, notas=list(v.notas or []), multiplicador_id=v.multiplicador_id,
            descuento_maximo=v.descuento_maximo, variacion_cuero_tipo=v.variacion_cuero_tipo, variacion_cuero_valor=v.variacion_cuero_valor)
    CargoVariante.objects.bulk_create([CargoVariante(
        variante=fichas[v.pk], descripcion=c.descripcion, valor=c.valor, opcional=c.opcional, preseleccionado=c.preseleccionado,
        especial=especiales.get(c.especial_id), tipo=c.tipo, configuracion_especial=c.configuracion_especial,
        unidades_por_transporte=c.unidades_por_transporte, orden=c.orden, modo_valor=c.modo_valor, metraje_tela=c.metraje_tela,
        decimetraje_cuero=c.decimetraje_cuero, en_agrupacion=c.en_agrupacion, cantidad_maxima=c.cantidad_maxima)
        for v in variantes for c in v.cargos.all()])
    PrecioVariante.objects.bulk_create([PrecioVariante(variante=fichas[v.pk], grupo_id=p.grupo_id, precio_manual=p.precio_manual)
                                        for v in variantes for p in v.precios.all()])
    # Agrupaciones (solo con otro nombre): las piezas de la original pasan a las de la copia. Una
    # pieza de otro proveedor ya no es de la misma referencia: se quita y la agrupación queda por
    # revisar, sin confirmar ni publicar.
    for v in variantes:
        piezas = list(v.componentes.all())
        if not piezas:
            continue
        juego, faltan, nuevas = fichas[v.pk], [], []
        for c in piezas:
            pieza = fichas.get(c.variante_id)
            if pieza is None:
                faltan.append(c.variante.nombre_catalogo)
                continue
            nuevas.append(ComponenteJuego(juego=juego, variante=pieza, cantidad=c.cantidad, orden=c.orden, costo_unitario=c.costo_unitario,
                                          multiplicador=c.multiplicador, adicionales=c.adicionales))
        ComponenteJuego.objects.bulk_create(nuevas)
        if not nuevas or faltan:
            juego.costo_confirmado = juego.publicado = False
            juego.save(update_fields=['costo_confirmado', 'publicado'])
        if faltan:
            avisos.append(f'La agrupación «{v.nombre_catalogo}» quedó sin {", ".join(faltan)} (de otro proveedor): revísala en Administrar lista.')
    from listaprecios.cache_catalogo import invalidar
    invalidar()
    return len(fichas)


@transaction.atomic
def duplicar(original, proveedor, nombre=None, con_precios=True):
    """Crea la copia y devuelve (nueva, resumen de lo copiado)."""
    claves = {clave_referencia(original.nombre), clave_referencia(nombre or original.nombre)}
    # Mismo orden de bloqueo que la disposición de la lista: las referencias de los grupos tocados.
    ids = [pk for pk, n in Referencia.objects.values_list('pk', 'nombre') if clave_referencia(n) in claves]
    list(Referencia.objects.select_for_update().filter(pk__in=ids).order_by('pk'))
    nombre = _validar(original, proveedor, nombre)
    mismo_grupo = clave_referencia(nombre) == clave_referencia(original.nombre)
    conjuntos = agrupaciones(original) if mismo_grupo else {}
    nueva = Referencia.objects.create(proveedor=proveedor, nombre=nombre)
    nueva.categorias.add(*original.categorias.all())
    subs = {}
    for s in original.subcategorias.order_by('pk'):
        if s.pk not in conjuntos:
            subs[s.pk] = Subcategoria.objects.create(categoria_id=s.categoria_id, nombre=s.nombre).pk
    nueva.subcategorias.add(*subs.values())
    _copiar_disposicion(original, nueva, subs)
    avisos = []
    if conjuntos:
        nombres = ', '.join(f'«{n}»' for n in sorted(conjuntos.values()))
        avisos.append(f'Las agrupaciones {nombres} son de toda la referencia: no se copian. Cambia sus piezas a las de {proveedor.nombre_empresa} en Administrar lista.')
    fichas = _copiar_precios(original, nueva, subs, avisos) if con_precios else 0
    return nueva, {'subcategorias': len(subs), 'fichas': fichas, 'avisos': avisos}


def tiene_historia(referencia):
    """¿Ya se pidió, facturó, inventarió o vendió con su proveedor? Entonces no cambia de proveedor."""
    from suministros.models import DetalleFactura, Inventario
    from .models import DetallePedido, LineaVenta
    return any(m.objects.filter(referencia=referencia).exists() for m in (DetallePedido, DetalleFactura, Inventario, LineaVenta))

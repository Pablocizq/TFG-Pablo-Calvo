from django.shortcuts import render, redirect, get_object_or_404
from django.views.decorators.http import require_GET, require_POST
from django.db import DatabaseError
from django.http import HttpResponse, JsonResponse
from django.utils.text import slugify
from ..models import Dataset, Fichero, Usuario
from ..parsers.metadata_extraction import MetadataParseError, extract_metadata_fields
import json
import ipaddress
import re
import socket
import time
import requests
from datetime import date
from urllib.parse import unquote, urljoin, urlsplit
from ..services.ckan_service import CkanClient
from .ckan import _normalize_temporal_endpoint, _temporal_extent_extras, _temporal_xsd_datatype, _valid_temporal_endpoint

MAX_METADATA_URL_LENGTH = 2048


MAX_METADATA_RESPONSE_BYTES = 2 * 1024 * 1024


MAX_METADATA_REDIRECTS = 4


MAX_METADATA_FETCH_SECONDS = 20


METADATA_FETCH_TIMEOUT = (3.05, 10)


REDIRECT_STATUS_CODES = {301, 302, 303, 307, 308}


class MetadataFetchError(Exception):
    """Error seguro y presentable al usuario al cargar metadatos remotos."""


def _validate_http_url(value):
    url = (value or '').strip()
    if not url or len(url) > MAX_METADATA_URL_LENGTH:
        raise ValueError('Introduce una URL válida de hasta 2048 caracteres.')

    try:
        parts = urlsplit(url)
        hostname = parts.hostname
        port = parts.port
    except ValueError as exc:
        raise ValueError('La URL no tiene un formato válido.') from exc

    if (
        parts.scheme.lower() not in {'http', 'https'}
        or not hostname
        or parts.username is not None
        or parts.password is not None
    ):
        raise ValueError('La URL debe usar HTTP o HTTPS y no incluir credenciales.')

    return url, parts, hostname, port


def _validate_public_metadata_url(value):
    url, parts, hostname, port = _validate_http_url(value)
    expected_port = 443 if parts.scheme.lower() == 'https' else 80
    if port not in {None, expected_port} or '%' in hostname:
        raise MetadataFetchError('La URL de metadatos usa un puerto o nombre de host no permitido.')

    try:
        address = ipaddress.ip_address(hostname)
        addresses = [address]
    except ValueError:
        try:
            resolved = socket.getaddrinfo(
                hostname,
                expected_port,
                type=socket.SOCK_STREAM,
            )
        except OSError as exc:
            raise MetadataFetchError('No se pudo resolver el servidor de metadatos.') from exc
        addresses = [
            ipaddress.ip_address(result[4][0].split('%', 1)[0])
            for result in resolved
        ]

    if not addresses or any(not address.is_global for address in addresses):
        raise MetadataFetchError('La URL de metadatos debe apuntar a un servidor público.')

    return url


def _fetch_remote_metadata(value):
    current_url = _validate_public_metadata_url(value)
    session = requests.Session()
    session.trust_env = False
    deadline = time.monotonic() + MAX_METADATA_FETCH_SECONDS

    try:
        for redirect_count in range(MAX_METADATA_REDIRECTS + 1):
            if time.monotonic() >= deadline:
                raise MetadataFetchError('La descarga de metadatos ha superado el tiempo máximo.')
            current_url = _validate_public_metadata_url(current_url)
            response = session.get(
                current_url,
                allow_redirects=False,
                stream=True,
                timeout=METADATA_FETCH_TIMEOUT,
                headers={'Accept': 'application/json, application/xml, text/xml, text/turtle, text/csv, text/plain, */*'},
            )
            try:
                if response.status_code in REDIRECT_STATUS_CODES:
                    location = response.headers.get('Location')
                    if not location or redirect_count == MAX_METADATA_REDIRECTS:
                        raise MetadataFetchError('La URL de metadatos excede el límite de redirecciones.')
                    current_url = urljoin(current_url, location)
                    continue

                if response.status_code < 200 or response.status_code >= 300:
                    raise MetadataFetchError(
                        f'El servidor de metadatos respondió con el estado HTTP {response.status_code}.'
                    )

                content_length = response.headers.get('Content-Length')
                if content_length:
                    try:
                        if int(content_length) > MAX_METADATA_RESPONSE_BYTES:
                            raise MetadataFetchError('El archivo de metadatos supera el tamaño máximo de 2 MB.')
                    except ValueError:
                        raise MetadataFetchError('El servidor devolvió un tamaño de contenido no válido.')

                chunks = []
                total_size = 0
                for chunk in response.iter_content(chunk_size=64 * 1024):
                    if time.monotonic() >= deadline:
                        raise MetadataFetchError('La descarga de metadatos ha superado el tiempo máximo.')
                    if not chunk:
                        continue
                    total_size += len(chunk)
                    if total_size > MAX_METADATA_RESPONSE_BYTES:
                        raise MetadataFetchError('El archivo de metadatos supera el tamaño máximo de 2 MB.')
                    chunks.append(chunk)

                if not chunks:
                    raise MetadataFetchError('La URL de metadatos no contiene información.')

                encoding = response.encoding or 'utf-8-sig'
                try:
                    return b''.join(chunks).decode(encoding)
                except (LookupError, UnicodeError) as exc:
                    raise MetadataFetchError('El contenido de metadatos no tiene una codificación de texto válida.') from exc
            finally:
                response.close()
    except requests.RequestException as exc:
        raise MetadataFetchError('No se pudo descargar el contenido de la URL de metadatos.') from exc
    finally:
        session.close()

    raise MetadataFetchError('No se pudo cargar el contenido de metadatos.')


def metadatos(request):
    """Muestra el formulario para ingresar metadatos de un conjunto de datos."""
    name = request.GET.get('name', '') if request.method == 'GET' else ''
    formato = request.GET.get('formato', '') if request.method == 'GET' else ''
    metadata_url = request.GET.get('metadata_url', '') if request.method == 'GET' else ''
    data_url = request.GET.get('data_url', '') if request.method == 'GET' else ''
    metadata_source = request.GET.get('metadata_source', '') if request.method == 'GET' else ''
    metadata_content = ''
    error = ''

    if metadata_url and metadata_source == 'file':
        error = 'Selecciona un fichero de metadatos o introduce una URL, pero no ambas opciones.'
    elif metadata_url:
        try:
            metadata_content = _fetch_remote_metadata(metadata_url)
        except (MetadataFetchError, ValueError) as exc:
            error = str(exc)

    return render(request, 'metadatos.html', {
        'name': name,
        'formato': formato,
        'metadata_url': metadata_url,
        'data_url': data_url,
        'metadata_source': metadata_source,
        'metadata_content': metadata_content,
        'error': error,
    })


@require_POST
def extract_metadata_api(request):
    try:
        payload = json.loads(request.body)
    except (json.JSONDecodeError, UnicodeDecodeError):
        return JsonResponse({'error': 'La solicitud de extracción no contiene JSON válido.'}, status=400)

    content = payload.get('content') if isinstance(payload, dict) else None
    if not isinstance(content, str):
        return JsonResponse({'error': 'El contenido de metadatos no es válido.'}, status=400)
    if len(content.encode('utf-8')) > MAX_METADATA_RESPONSE_BYTES:
        return JsonResponse({'error': 'El archivo de metadatos supera el tamaño máximo de 2 MB.'}, status=400)

    try:
        fields = extract_metadata_fields(content)
    except MetadataParseError as exc:
        return JsonResponse({'error': str(exc)}, status=400)

    return JsonResponse({'fields': fields})


def editar_metadatos(request, pk):
    """Muestra el formulario de edición de metadatos y procesa las actualizaciones."""
    dataset = get_object_or_404(Dataset, pk=pk)
    
    if request.method == 'POST':
        # Procesar actualización
        try:
            dataset.update_metadata(request.POST)
            dataset_data = _get_dataset_data(pk)
            return render(request, 'editar_metadatos.html', {
                'success': 'Metadatos actualizados correctamente.',
                'dataset': dataset,
                **dataset_data
            })
        except DatabaseError as e:
            dataset_data = _get_dataset_data(pk)
            return render(request, 'editar_metadatos.html', {
                'error': f'Error al actualizar en la base de datos: {str(e)}',
                'dataset': dataset,
                **dataset_data
            })
    
    # GET - Cargar datos existentes
    dataset_data = _get_dataset_data(pk)
    context = {'dataset': dataset, **dataset_data}
    ckan_status = request.GET.get('ckan_status')
    if ckan_status == 'updated':
        context['success'] = 'Metadatos actualizados correctamente en CKAN.'
    elif ckan_status == 'published':
        context['success'] = 'Conjunto publicado correctamente en CKAN.'
    return render(request, 'editar_metadatos.html', context)


@require_GET
def descargar_dcat_ckan(request, pk):
    user_id = request.session.get('user_id')
    if not user_id:
        return JsonResponse({'error': 'Authentication required'}, status=401)

    dataset_row = (
        Dataset.objects
        .filter(pk=pk, usuario_id=user_id)
        .values_list('identificador', 'titulo')
        .first()
    )

    if not dataset_row:
        return JsonResponse({'error': 'Dataset not found'}, status=404)

    ckan_id, title = dataset_row
    if not ckan_id:
        return JsonResponse(
            {'error': 'Este conjunto todavía no se ha publicado en CKAN.'},
            status=409,
        )

    try:
        turtle = CkanClient(user_id=user_id).get_dataset_dcat_turtle(ckan_id)
    except Exception as exc:
        return JsonResponse(
            {'error': f'No se pudo descargar el DCAT desde CKAN: {exc}'},
            status=502,
        )

    filename = slugify(title or ckan_id) or 'dataset'
    response = HttpResponse(turtle, content_type='text/turtle; charset=utf-8')
    disposition = 'attachment' if request.GET.get('download') == '1' else 'inline'
    response['Content-Disposition'] = f'{disposition}; filename="{filename}.ttl"'
    response['Cache-Control'] = 'private, no-store'
    return response


def _get_dataset_data(pk):
    """Obtiene todos los datos del dataset desde la BD."""
    dataset = Dataset.objects.filter(pk=pk).first()
    return dataset.metadata_form_data() if dataset else {}


def _escape_literal(value: str) -> str:
    """Escapa caracteres especiales para usarlos en literales Turtle."""
    return (
        value.replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("\r", "\\r")
        .replace("\n", "\\n")
    )


@require_POST
def generar_turtle(request):
    """Genera un archivo Turtle con los metadatos proporcionados."""
    fields = {
        'name': request.POST.get('name', '').strip(),
        'identificador': request.POST.get('identificador', '').strip(),
        'titulo': request.POST.get('titulo', '').strip(),
        'descripcion': request.POST.get('descripcion', '').strip(),
        'dcat_type': request.POST.get('dcat_type', '').strip(),
        'idioma': request.POST.get('idioma', '').strip(),
        'tema': request.POST.get('tema', '').strip(),
        'palabras_clave': request.POST.get('palabras_clave', '').strip(),
        'extension_temporal': request.POST.get('extension_temporal', '').strip(),
        'extension_espacial': request.POST.get('extension_espacial', '').strip(),
        'url_descarga': request.POST.get('url_descarga', '').strip(),
        'issued': request.POST.get('issued', '').strip(),
        'modificado': request.POST.get('modificado', '').strip(),
        'publisher_name': request.POST.get('publisher_name', '').strip(),
        'url_acceso': request.POST.get('url_acceso', '').strip(),
        'formato': request.POST.get('formato', '').strip(),
        'licencia': request.POST.get('licencia', '').strip(),
        'derechos': request.POST.get('derechos', '').strip(),
        'descripcion_distribucion': request.POST.get('descripcion_distribucion', '').strip(),
        'url_metadatos': request.POST.get('url_metadatos', '').strip(),
    }

    dataset_identifier = fields['identificador'] or fields['name'] or 'dataset'
    slug = slugify(dataset_identifier) or 'dataset'
    dataset_uri = f"<urn:dataset:{slug}>"

    prefixes = (
        "@prefix dct: <http://purl.org/dc/terms/> .\n"
        "@prefix dcat: <http://www.w3.org/ns/dcat#> .\n"
        "@prefix foaf: <http://xmlns.com/foaf/0.1/> .\n"
        "@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .\n"
        "@prefix skos: <http://www.w3.org/2004/02/skos/core#> .\n\n"
    )

    statements = []

    def add_literal(predicate, value, lang=None, datatype=None):
        if not value:
            return
        literal = _escape_literal(value)
        if datatype:
            statements.append([f'{predicate} "{literal}"^^{datatype}'])
        elif lang:
            statements.append([f'{predicate} "{literal}"@{lang}'])
        else:
            statements.append([f'{predicate} "{literal}"'])

    def add_uri(predicate, value):
        if not value:
            return
        statements.append([f'{predicate} <{value}>'])

    add_literal('dct:identifier', fields['identificador'])
    add_literal('dct:title', fields['titulo'], lang='es')
    add_literal('dct:description', fields['descripcion'], lang='es')
    add_literal('dct:type', fields['dcat_type'])
    add_literal('dct:language', fields['idioma'])
    add_literal('dcat:theme', fields['tema'])
    if fields['palabras_clave']:
        keywords = [k.strip() for k in fields['palabras_clave'].split(',') if k.strip()]
        if keywords:
            kw_lines = []
            for i, kw in enumerate(keywords):
                prefix = 'dcat:keyword ' if i == 0 else '             '
                suffix = ' ,' if i < len(keywords) - 1 else ''
                kw_lines.append(f'{prefix}"{_escape_literal(kw)}"@es{suffix}')
            statements.append(kw_lines)
    temp_ext = fields['extension_temporal']
    temporal_extent = _temporal_extent_extras(temp_ext)
    if temporal_extent:
        start = temporal_extent.get('temporal_start')
        end = temporal_extent.get('temporal_end')
        temporal_lines = ['dct:temporal [', '        a dct:PeriodOfTime']
        for predicate, value in (('dcat:startDate', start), ('dcat:endDate', end)):
            if value:
                temporal_lines[-1] += ' ;'
                temporal_lines.append(
                    f'        {predicate} "{value}"^^{_temporal_xsd_datatype(value)}'
                )
        statements.append(temporal_lines + ['    ]'])
    else:
        add_literal('dct:temporal', temp_ext)
    if fields['extension_espacial']:
        statements.append([
            'dct:spatial [',
            '        a dct:Location ;',
            f'        skos:prefLabel "{_escape_literal(fields["extension_espacial"])}"@es',
            '    ]'
        ])
    add_literal('dct:issued', fields['issued'], datatype='xsd:date')
    add_literal('dct:modified', fields['modificado'], datatype='xsd:date')
    add_literal('dct:format', fields['formato'])
    add_literal('dct:license', fields['licencia'])
    add_literal('dct:rights', fields['derechos'])
    add_uri('dcat:landingPage', fields['url_metadatos'])
    add_uri('dcat:downloadURL', fields['url_descarga'])
    add_uri('dcat:accessURL', fields['url_acceso'])

    if fields['publisher_name']:
        statements.append([
            'dct:publisher [',
            f'        foaf:name "{_escape_literal(fields["publisher_name"])}"@es',
            '    ]'
        ])

    distribution_parts = []
    if fields['descripcion_distribucion']:
        distribution_parts.append(f'dct:description "{_escape_literal(fields["descripcion_distribucion"])}"@es')
    if fields['url_descarga']:
        distribution_parts.append(f'dcat:downloadURL <{fields["url_descarga"]}>')
    if fields['url_acceso']:
        distribution_parts.append(f'dcat:accessURL <{fields["url_acceso"]}>')
    if fields['formato']:
        distribution_parts.append(f'dct:format "{_escape_literal(fields["formato"])}"')

    if distribution_parts:
        statements.append(
            ['dcat:distribution ['] +
            [f'        {part}' for part in distribution_parts] +
            ['    ]']
        )

    lines = [prefixes, f"{dataset_uri} a dcat:Dataset"]
    if statements:
        lines[-1] += " ;"
        for idx, stmt_lines in enumerate(statements):
            terminator = " ;" if idx < len(statements) - 1 else " ."
            for line_idx, content in enumerate(stmt_lines):
                if line_idx == len(stmt_lines) - 1:
                    lines.append(f"    {content}{terminator}")
                else:
                    lines.append(f"    {content}")
    else:
        lines[-1] += " ."

    turtle_content = "\n".join(lines) + "\n"
    filename = f"metadatos_{slug}.ttl"
    response = HttpResponse(turtle_content, content_type="text/turtle; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    return response

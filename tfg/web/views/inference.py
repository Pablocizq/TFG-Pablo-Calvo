from django.shortcuts import render, redirect, get_object_or_404
from django.conf import settings
from django.http import HttpResponse, JsonResponse
from cryptography.fernet import Fernet, InvalidToken
from ..models import Dataset, Fichero, Usuario
from ..parsers.property_extraction_strategy import (
    CSVExtractionStrategy,
    JSONExtractionStrategy,
    RDFXMLExtractionStrategy,
    RDFTurtleExtractionStrategy
)
import json
import base64
import hashlib
import ipaddress
import os
import socket
import time
import requests
from urllib.parse import unquote, urljoin, urlsplit
from google import genai
from .accounts import GeminiApiKeyDecryptionError, _decrypt_gemini_api_key, _gemini_fernet, _get_gemini_api_key
from .datasets import DATASET_FILE_FORMATS, _dataset_file_format
from .metadata import MAX_METADATA_FETCH_SECONDS, MAX_METADATA_REDIRECTS, MAX_METADATA_RESPONSE_BYTES, MAX_METADATA_URL_LENGTH, METADATA_FETCH_TIMEOUT, MetadataFetchError, REDIRECT_STATUS_CODES, _fetch_remote_metadata, _validate_http_url, _validate_public_metadata_url

ALLOWED_AI_MODELS = {
    'gemini-3.5-flash-lite',
    'gemini-3.1-flash-lite',
    'gemini-2.5-flash-lite',
    'gemini-2.5-flash',
}


DEFAULT_AI_MODEL = 'gemini-3.5-flash-lite'
AI_CONTENT_CHAR_LIMIT = 10_000

AI_MODEL_FALLBACK_ORDER = (
    'gemini-3.5-flash-lite',
    'gemini-3.1-flash-lite',
    'gemini-2.5-flash-lite',
    'gemini-2.5-flash',
)


INFERENCIA_CAMPOS = [
    {
        'id': 'titulo',
        'nombre': 'Título',
        'descripcion': 'Nombre representativo que resuma el contenido del dataset.',
    },
    {
        'id': 'descripcion',
        'nombre': 'Descripción',
        'descripcion': 'Texto breve que explique qué contiene y para qué sirve.',
    },
    {
        'id': 'tema',
        'nombre': 'Tema',
        'descripcion': 'Categoría principal o materia a la que pertenecen los datos.',
    },
    {
        'id': 'palabras_clave',
        'nombre': 'Palabras clave',
        'descripcion': 'Términos que facilitan la búsqueda y el etiquetado.',
    },
    {
        'id': 'extension_temporal',
        'nombre': 'Extensión temporal',
        'descripcion': 'Periodo de tiempo cubierto por la información.',
    },
    {
        'id': 'extension_espacial',
        'nombre': 'Extensión espacial',
        'descripcion': 'Área geográfica a la que aplica el dataset.',
    },
]


def _is_gemini_quota_error(error):
    status_code = getattr(error, 'code', None)
    status = str(getattr(error, 'status', '')).upper()
    message = str(error).upper()
    return (
        status_code == 429
        or status == 'RESOURCE_EXHAUSTED'
        or 'RESOURCE_EXHAUSTED' in message
    )


def _generate_content_with_fallback(client, model, contents):
    models_to_try = [model] + [
        fallback_model
        for fallback_model in AI_MODEL_FALLBACK_ORDER
        if fallback_model != model
    ]
    last_quota_error = None
    for candidate_model in models_to_try:
        try:
            response = client.models.generate_content(
                model=candidate_model,
                contents=contents,
            )
            return response, candidate_model
        except Exception as error:
            if not _is_gemini_quota_error(error):
                raise
            last_quota_error = error
    raise last_quota_error


def inferir(request):
    """Interfaz para configurar y lanzar la inferencia de metadatos."""
    query_params = request.GET.urlencode()
    return render(request, 'inferir.html', {
        'campos_inferencia': INFERENCIA_CAMPOS,
        'query_params': query_params,
    })


def extract_properties_api(request):
    """API endpoint to extract properties with type detection from uploaded files."""
    if request.method != 'POST':
        return JsonResponse({'error': 'Only POST requests allowed'}, status=405)
    
    try:
        data = json.loads(request.body)
        files = data.get('files', [])
        source_file = None
        raw_data_url = data.get('data_url', '')
        if raw_data_url and not isinstance(raw_data_url, str):
            return JsonResponse({'error': 'La URL de datos no es válida.'}, status=400)
        data_url = raw_data_url.strip()

        if data_url:
            if files:
                return JsonResponse(
                    {'error': 'Envía ficheros o una URL de datos, no ambas opciones.'},
                    status=400,
                )

            try:
                data_url = _validate_public_metadata_url(data_url)
                content = _fetch_remote_metadata(data_url)
            except (MetadataFetchError, ValueError) as exc:
                return JsonResponse({'error': str(exc)}, status=400)

            raw_format = data.get('format', '')
            requested_format = raw_format.strip().upper() if isinstance(raw_format, str) else ''
            if requested_format not in DATASET_FILE_FORMATS:
                url_path = urlsplit(data_url).path
                requested_format = _dataset_file_format('', url_path)
            if requested_format not in DATASET_FILE_FORMATS:
                content_start = content.lstrip()
                if content_start.startswith(('{', '[')):
                    requested_format = 'JSON'
                elif content_start.startswith('<'):
                    requested_format = 'RDF-XML'
                elif content_start.startswith('@prefix'):
                    requested_format = 'RDF-TURTLE'
                else:
                    requested_format = 'CSV'

            extension, mime_type = {
                'CSV': ('.csv', 'text/csv'),
                'JSON': ('.json', 'application/json'),
                'RDF-XML': ('.rdf', 'application/rdf+xml'),
                'RDF-TURTLE': ('.ttl', 'text/turtle'),
            }[requested_format]
            url_path = urlsplit(data_url).path
            filename = os.path.basename(unquote(url_path))
            if os.path.splitext(filename)[1].lower() != extension:
                filename = f'datos{extension}'

            encoded_content = base64.b64encode(content.encode('utf-8')).decode('ascii')
            source_file = {
                'name': filename,
                'type': mime_type,
                'content': f'data:{mime_type};base64,{encoded_content}',
            }
            files = [source_file]
        
        if not files:
            return JsonResponse({'error': 'No se proporcionaron ficheros ni URL de datos.'}, status=400)
        
        all_properties = {}
        
        for file_info in files:
            content = file_info.get('content', '')
            file_type = file_info.get('type', '').lower()
            file_name = file_info.get('name', '').lower()
            
            try:
                content_text = _decode_file_content(content)
            except Exception as e:
                continue
            
            strategy = _get_extraction_strategy(file_type, file_name)
            
            if strategy:
                properties = strategy.extract_properties(content_text)
                
                for prop in properties:
                    prop_dict = prop.to_dict()
                    if prop_dict['name'] not in all_properties:
                        all_properties[prop_dict['name']] = prop_dict
        
        grouped = {
            'text': [],
            'numeric': [],
            'date': [],
            'coordinates': [],
            'boolean': []
        }
        
        for prop_name, prop_data in all_properties.items():
            prop_type = prop_data['type']
            if prop_type in grouped:
                grouped[prop_type].append(prop_name)
        
        auto_assignments = {
            'titulo': grouped['text'][:3],
            'descripcion': grouped['text'][:3],
            'tema': grouped['text'][:3],
            'palabras_clave': grouped['text'][:5],
            'extension_temporal': grouped['date'],
            'extension_espacial': grouped['coordinates']
        }
        
        result = {
            'properties': list(all_properties.values()),
            'grouped': grouped,
            'auto_assignments': auto_assignments
        }
        if source_file:
            result['source_file'] = source_file
        return JsonResponse(result)
        
    except Exception as e:
        return JsonResponse({'error': str(e)}, status=500)


def _decode_file_content(data_url: str) -> str:
    if not data_url:
        return ''
    
    base64_index = data_url.find('base64,')
    if base64_index == -1:
        return ''
    
    base64_str = data_url[base64_index + 7:]
    try:
        binary = base64.b64decode(base64_str)
        return binary.decode('utf-8', errors='ignore')
    except Exception:
        return ''


def _sample_files_for_ai(files, content_limit: int) -> str:
    file_contents = [
        _decode_file_content(file.get('content', ''))
        for file in files
    ]
    non_empty_indexes = [
        index for index, content in enumerate(file_contents)
        if content
    ]
    if not non_empty_indexes:
        return ''
    if len(non_empty_indexes) > content_limit:
        raise ValueError(
            'Hay demasiados archivos para incluir una muestra de cada uno en la petición a Gemini.'
        )
    if len(file_contents) == 1:
        return file_contents[0][:content_limit]

    allocations = [0] * len(file_contents)
    remaining = content_limit
    active_indexes = non_empty_indexes
    while active_indexes and remaining:
        share = max(1, remaining // len(active_indexes))
        round_remaining = remaining
        next_active_indexes = []
        for index in active_indexes:
            available = len(file_contents[index]) - allocations[index]
            allocated = min(share, available, round_remaining)
            allocations[index] += allocated
            round_remaining -= allocated
            if allocations[index] < len(file_contents[index]):
                next_active_indexes.append(index)

        if round_remaining == remaining:
            break
        remaining = round_remaining
        active_indexes = next_active_indexes

    return '\n\n'.join(
        f'Archivo {index + 1}:\n{content[:allocations[index]]}'
        if content
        else f'Archivo {index + 1}: sin contenido textual disponible.'
        for index, content in enumerate(file_contents)
    )


def _get_extraction_strategy(file_type: str, file_name: str):
    if 'turtle' in file_type or file_name.endswith('.ttl') or file_name.endswith('.turtle'):
        return RDFTurtleExtractionStrategy()
    
    elif 'json' in file_type or file_name.endswith('.json'):
        return JSONExtractionStrategy()
    
    elif 'xml' in file_type or 'rdf' in file_type or file_name.endswith('.xml') or file_name.endswith('.rdf'):
        return RDFXMLExtractionStrategy()
    
    elif 'csv' in file_type or file_name.endswith('.csv'):
        return CSVExtractionStrategy()
    
    return JSONExtractionStrategy()


def generate_title_with_ai(request):
    if request.method != 'POST':
        return JsonResponse({'error': 'Only POST requests allowed'}, status=405)
    
    try:
        data = json.loads(request.body)
        files = data.get('files', [])
        custom_prompt = data.get('custom_prompt', None)
        ai_model = data.get('ai_model', DEFAULT_AI_MODEL)
        
        # Validar modelo permitido
        if ai_model not in ALLOWED_AI_MODELS:
            return JsonResponse({'error': f'Modelo no permitido: {ai_model}'}, status=400)
        
        if not files:
            return JsonResponse({'error': 'No se proporcionaron archivos'}, status=400)
        
        try:
            file_content = _sample_files_for_ai(files, AI_CONTENT_CHAR_LIMIT)
        except ValueError as error:
            return JsonResponse({'error': str(error)}, status=400)
        if not file_content:
            return JsonResponse({'error': 'No se pudo decodificar el contenido del archivo'}, status=400)
        
        file_content_truncated = file_content
        
        # Si hay un prompt personalizado, usarlo y reemplazar {file_content}
        if custom_prompt and custom_prompt.strip():
            prompt = custom_prompt.replace('{file_content}', file_content_truncated)
        else:
            # Prompt por defecto
            prompt = f'''Analiza el siguiente contenido de datos y genera un título descriptivo y conciso (máximo 20 palabras) que resuma de qué trata este conjunto de datos.

Responde SOLO con el título, sin explicaciones adicionales, sin comillas, sin puntos finales.

Contenido del archivo:
{file_content_truncated}'''
        prompt += '\n\nEl título no debe superar los 100 caracteres, contando espacios.'
        
        user_id = request.session.get('user_id')
        if not user_id:
            return JsonResponse({'error': 'Inicia sesión para utilizar Gemini.'}, status=401)
        try:
            api_key = _get_gemini_api_key(user_id)
        except GeminiApiKeyDecryptionError:
            return JsonResponse({
                'error': 'No se pudo descifrar tu clave de Gemini. Vuelve a guardarla desde tu perfil.'
            }, status=500)
        if not api_key:
            return JsonResponse({
                'error': 'Configura tu clave API de Gemini en tu perfil para continuar.'
            }, status=400)
        
        try:
            client = genai.Client(api_key=api_key)
            response, model_used = _generate_content_with_fallback(
                client,
                ai_model,
                prompt,
            )
            
            generated_title = response.text.strip()
            generated_title = generated_title.strip('"\'')
            
            return JsonResponse({
                'title': generated_title,
                'model_used': model_used,
                'success': True
            })
        except Exception as ge:
            error_message = str(ge).replace(api_key, '[oculta]')
            status_code = 429 if _is_gemini_quota_error(ge) else 500
            return JsonResponse(
                {'error': f'Error al llamar a Gemini: {error_message}'},
                status=status_code,
            )
        
    except json.JSONDecodeError as je:
        return JsonResponse({'error': f'Error al parsear datos JSON: {str(je)}'}, status=400)
    except Exception as e:
        return JsonResponse({'error': f'Error inesperado: {str(e)}'}, status=500)


def generate_metadata_with_ai(request):
    """API endpoint to generate any metadata field using AI."""
    if request.method != 'POST':
        return JsonResponse({'error': 'Only POST requests allowed'}, status=405)
    
    try:
        data = json.loads(request.body)
        files = data.get('files', [])
        field_id = data.get('field_id', '')
        custom_prompt = data.get('custom_prompt', None)
        ai_model = data.get('ai_model', DEFAULT_AI_MODEL)
        
        # Validar modelo permitido
        if ai_model not in ALLOWED_AI_MODELS:
            return JsonResponse({'error': f'Modelo no permitido: {ai_model}'}, status=400)
        
        if not files:
            return JsonResponse({'error': 'No se proporcionaron archivos'}, status=400)
        
        if not field_id:
            return JsonResponse({'error': 'No se proporcionó field_id'}, status=400)
        
        try:
            file_content = _sample_files_for_ai(files, AI_CONTENT_CHAR_LIMIT)
        except ValueError as error:
            return JsonResponse({'error': str(error)}, status=400)
        if not file_content:
            return JsonResponse({'error': 'No se pudo decodificar el contenido del archivo'}, status=400)
        
        file_content_truncated = file_content
        
        # Prompts por defecto para cada campo
        DEFAULT_PROMPTS = {
            'titulo': '''Analiza el siguiente contenido de datos y genera un título descriptivo y conciso (máximo 20 palabras) que resuma de qué trata este conjunto de datos.

El título no debe superar los 100 caracteres, contando espacios.

Responde SOLO con el título, sin explicaciones adicionales, sin comillas, sin puntos finales.

Contenido del archivo:
{file_content}''',
            
            'descripcion': '''Analiza el siguiente contenido de datos y genera una descripción detallada (60 palabras) que explique de qué trata este conjunto de datos.

Responde SOLO con la descripción, sin comillas ni puntos finales.

Contenido del archivo:
{file_content}''',
            
            'tema': '''Analiza el siguiente contenido de datos y selecciona EXACTAMENTE UNO de estos temas que mejor lo describa. También te dejo las definiciones de los temas para ayudarte.

1. Agricultura, pesca, silvicultura y alimentación: tema de un conjunto de datos que abarca los ámbitos de la agricultura, relacionada con el cultivo de plantas y el ganado; la pesca, que se centra en la recolección de peces salvajes o de piscifactoría; la silvicultura, que comprende la gestión y conservación de los bosques y de las superficies forestales arboladas; y los alimentos, que incluyen las sustancias que proporcionan apoyo nutricional a los organismos
2. Economía y finanzas: tema de un conjunto de datos que abarca los ámbitos de la actividad económica, que comprende la producción, la distribución, el comercio y el consumo de bienes y servicios, y la actividad financiera, centrada en la gestión del dinero a nivel particular, empresarial o gubernamental.
3. Educación, cultura y deportes: tema de un conjunto de datos que abarca los ámbitos de la educación, que facilita el aprendizaje y la adquisición de conocimientos, capacidades, valores, creencias y hábitos; la cultura, que incluye el comportamiento social, las normas, el conocimiento, las creencias, las artes, las leyes, las costumbres, las capacidades y los hábitos de las sociedades humanas; y el deporte, que comprende las actividades físicas o los juegos de competición que mejoran la aptitud física y las capacidades, y con las que los participantes disfrutan y los espectadores se entretienen.
4. Energía: tema de un conjunto de datos que abarca el ámbito de la energía, definida como la propiedad cuantitativa necesaria para efectuar trabajos sobre objetos o para aumentar la temperatura de estos, y como un elemento vital para los organismos vivos y para el funcionamiento de la civilización humana.
5. Medio ambiente: tema de un conjunto de datos que abarca el ámbito del medio ambiente, definido como la interacción entre el conjunto de las especies vivas, el clima, las condiciones meteorológicas y los recursos naturales que inciden sobre la supervivencia humana y la actividad económica.
6. Gobierno y sector público: tema de un conjunto de datos que abarca los ámbitos de la Administración pública, que es el sistema o grupo de personas que rigen una comunidad organizada —normalmente un Estado—, y el sector público, definido como el segmento de la economía en el que participan los servicios y empresas públicos, que pueden ser gestionados por las autoridades centrales, regionales o locales.
7. Salud: tema de un conjunto de datos que abarca el ámbito de la salud, que comprende las enfermedades, los tratamientos, los servicios de atención sanitaria y las políticas sanitarias.
8. Asuntos internacionales: tema de un conjunto de datos que abarca el ámbito de las cuestiones internacionales, que tiene que ver con temas o problemas significativos, objeto de debate o diálogo, que afectan a participantes de al menos dos países distintos.
9. Justicia, sistema judicial y seguridad pública: tema de un conjunto de datos que abarca los ámbitos de la justicia, que se entiende como la equidad procesal en la aplicación del Derecho; el sistema jurídico, que comprende diversos marcos, entre ellos el Derecho civil, consuetudinario, positivo o religioso; y la seguridad pública, que denota la responsabilidad gubernamental de proteger a las personas, las organizaciones y las instituciones contra las amenazas que afectan a su bienestar y a la prosperidad de la comunidad.
10. Regiones y ciudades: tema de un conjunto de datos que abarca los ámbitos de las regiones, definidas como unidades geográficas políticas —por ejemplo, los Estados soberanos, las zonas administrativas subnacionales y las agrupaciones multinacionales—, y las ciudades, que se caracterizan como grandes asentamientos humanos.
11. Población y sociedad: tema de un conjunto de datos que abarca los ámbitos de la población, que se refiere al número total de personas que residen en los distintos niveles geográficos —desde las ciudades hasta la escala mundial—, y la sociedad, que denota un colectivo de personas que participan en una interacción social continua dentro de un territorio común, a menudo con arreglo a las mismas normas políticas y culturales.
12. Ciencia y tecnología: tema de un conjunto de datos que abarca los ámbitos de la ciencia, que es la búsqueda sistemática del conocimiento a través de explicaciones y predicciones verificables en las disciplinas naturales, sociales y formales, y la tecnología, que comprende las técnicas, capacidades, métodos y procesos colectivos utilizados para producir bienes, prestar servicios o alcanzar objetivos, como la investigación científica.
13. Transportes: tema de un conjunto de datos que abarca el ámbito del transporte, que comprende el desplazamiento de personas, animales y mercancías de un lugar a otro mediante diversos modos de transporte; por ejemplo, el transporte aéreo, terrestre (por ferrocarril y por carretera), por vías navegables, por cable, por tubería o espacial.

Responde SOLO con el nombre del tema seleccionado (ej: "Medio ambiente"), sin explicaciones adicionales.

Contenido del archivo:
{file_content}''',
            
            'palabras_clave': '''Analiza el siguiente contenido de datos y genera entre 3 y 5 palabras clave relevantes que describan el contenido.

Responde SOLO con las palabras clave separadas por comas, sin numeración ni explicaciones.

Contenido del archivo:
{file_content}''',
            
            'extension_temporal': '''Analiza el siguiente contenido de datos e identifica el período temporal cubierto por la información.

El único formato válido es el siguiente: "dd-mm-aaaa / dd-mm-aaaa"
Siendo dd el día, mm el mes y aaaa el año.

Responde SOLO con el período temporal, sin explicaciones adicionales.

Contenido del archivo:
{file_content}''',
            
            'extension_espacial': '''Analiza el siguiente contenido de datos e identifica la zona geográfica cubierta por la información.

Formatos válidos: "España", "Europa", "Madrid", "Global", "América Latina", etc.

Responde SOLO con la ubicación geográfica, sin explicaciones adicionales.

Contenido del archivo:
{file_content}'''
        }
        
        # Si hay un prompt personalizado, usarlo; sino usar el por defecto
        if custom_prompt and custom_prompt.strip():
            prompt = custom_prompt.replace('{file_content}', file_content_truncated)
        else:
            default_prompt = DEFAULT_PROMPTS.get(field_id, DEFAULT_PROMPTS['titulo'])
            prompt = default_prompt.replace('{file_content}', file_content_truncated)

        if data.get('infer_without_properties') is True:
            prompt = (
                'No se detectaron propiedades, columnas ni campos estructurados que puedan asignarse a este '
                'metadato. Analiza directamente el contenido proporcionado y basa la respuesta en la '
                'estructura y los valores observables, sin asumir nombres de columnas ni propiedades concretas. '
                'No inventes información: si el contenido no aporta evidencias suficientes para este metadato, '
                'responde exactamente "No disponible".\n\n'
                + prompt
            )
        if field_id == 'titulo':
            prompt += '\n\nEl título no debe superar los 100 caracteres, contando espacios.'
        
        user_id = request.session.get('user_id')
        if not user_id:
            return JsonResponse({'error': 'Inicia sesión para utilizar Gemini.'}, status=401)
        try:
            api_key = _get_gemini_api_key(user_id)
        except GeminiApiKeyDecryptionError:
            return JsonResponse({
                'error': 'No se pudo descifrar tu clave de Gemini. Vuelve a guardarla desde tu perfil.'
            }, status=500)
        if not api_key:
            return JsonResponse({
                'error': 'Configura tu clave API de Gemini en tu perfil para continuar.'
            }, status=400)
        
        try:
            client = genai.Client(api_key=api_key)
            response, model_used = _generate_content_with_fallback(
                client,
                ai_model,
                prompt,
            )
            
            generated_value = response.text.strip()
            generated_value = generated_value.strip('"\'')
            
            return JsonResponse({
                'value': generated_value,
                'field_id': field_id,
                'model_used': model_used,
                'success': True
            })
        except Exception as ge:
            error_message = str(ge).replace(api_key, '[oculta]')
            status_code = 429 if _is_gemini_quota_error(ge) else 500
            return JsonResponse(
                {'error': f'Error al llamar a Gemini: {error_message}'},
                status=status_code,
            )
        
    except json.JSONDecodeError as je:
        return JsonResponse({'error': f'Error al parsear datos JSON: {str(je)}'}, status=400)
    except Exception as e:
        return JsonResponse({'error': f'Error inesperado: {str(e)}'}, status=500)

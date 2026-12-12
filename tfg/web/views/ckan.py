from django.http import HttpResponse, JsonResponse
from django.utils.text import slugify
from ..models import Dataset, Fichero, Usuario
import json
import base64
import re
import uuid
import io
from datetime import date
from urllib.parse import unquote, urljoin, urlsplit
from ..services.ckan_service import CkanClient

CKAN_DATASET_NAME_MAX_LENGTH = 100


def ckan_proxies(request):
    if request.method != 'POST':
        return JsonResponse({'error': 'Only POST allowed'}, status=405)
    
    # Authenticate user
    user_id = request.session.get('user_id')
    if not user_id:
        return JsonResponse({'error': 'Authentication required'}, status=401)

    try:
        data = json.loads(request.body)
        action = data.get('action')
        ckan = CkanClient(user_id=user_id)
        
        if action == 'get_organizations':
            response = ckan.get_user_organizations()
            return JsonResponse(response)
            
        elif action == 'create_organization':
            name = data.get('name')
            description = data.get('description')
            if not name:
                return JsonResponse({'error': 'Name is required'}, status=400)
            response = ckan.create_organization(name, description)
            return JsonResponse(response)

        elif action == 'delete_organization':
            org_id = data.get('id')
            if not org_id:
                return JsonResponse({'error': 'Org ID is required'}, status=400)
            response = ckan.delete_organization(org_id)
            return JsonResponse(response)
            
        else:
            return JsonResponse({'error': 'Invalid action'}, status=400)
            
    except Exception as e:
        return JsonResponse({'error': str(e)}, status=500)


def _valid_temporal_endpoint(value):
    if re.fullmatch(r'\d{4}', value):
        return True

    month_match = re.fullmatch(r'(\d{4})-(\d{2})', value)
    if month_match:
        return 1 <= int(month_match.group(2)) <= 12

    try:
        date.fromisoformat(value)
        return True
    except ValueError:
        return False


def _temporal_xsd_datatype(value):
    if re.fullmatch(r'\d{4}', value):
        return 'xsd:gYear'
    if re.fullmatch(r'\d{4}-\d{2}', value):
        return 'xsd:gYearMonth'
    return 'xsd:date'


def _normalize_temporal_endpoint(value):
    day_first_match = re.fullmatch(r'(\d{2})-(\d{2})-(\d{4})', value)
    if day_first_match:
        day, month, year = (int(part) for part in day_first_match.groups())
        try:
            return date(year, month, day).isoformat()
        except ValueError:
            return None
    return value


def _temporal_extent_extras(value):
    value = (value or '').strip()
    if not value:
        return {}

    patterns = (
        r'(\d{4}(?:-\d{2}(?:-\d{2})?)?)\s*/\s*(\d{4}(?:-\d{2}(?:-\d{2})?)?)',
        r'(\d{2}-\d{2}-\d{4})\s*/\s*(\d{2}-\d{2}-\d{4})',
        r'(\d{4}(?:-\d{2}(?:-\d{2})?)?)\s+[-–—]\s+(\d{4}(?:-\d{2}(?:-\d{2})?)?)',
        r'(\d{4})-(\d{4})',
    )
    match = None
    for pattern in patterns:
        match = re.fullmatch(pattern, value)
        if match:
            break
    if not match:
        return {}

    start, end = (
        _normalize_temporal_endpoint(endpoint)
        for endpoint in match.groups()
    )
    if not start or not end:
        return {}
    if not _valid_temporal_endpoint(start) or not _valid_temporal_endpoint(end):
        return {}

    return {'temporal_start': start, 'temporal_end': end}


def _build_ckan_dcat_extras(form_data):
    extras = {}
    for form_key, extra_key in (
        ('dcat_type', 'dcat_type'),
        ('issued', 'issued'),
        ('modificado', 'modified'),
        ('extension_espacial', 'spatial_text'),
        ('publisher_name', 'publisher_name'),
    ):
        value = (form_data.get(form_key) or '').strip()
        if value:
            extras[extra_key] = value

    for form_key, extra_key in (('idioma', 'language'), ('tema', 'theme')):
        values = [value.strip() for value in (form_data.get(form_key) or '').split(',') if value.strip()]
        if values:
            extras[extra_key] = json.dumps(values, ensure_ascii=False)

    extras.update(_temporal_extent_extras(form_data.get('extension_temporal')))
    return [{'key': key, 'value': value} for key, value in extras.items()]


def _ckan_dataset_name(title):
    suffix = uuid.uuid4().hex[:8]
    max_slug_length = CKAN_DATASET_NAME_MAX_LENGTH - len(suffix) - 1
    slug = (slugify(title or '') or 'dataset')[:max_slug_length].rstrip('-') or 'dataset'
    return f'{slug}-{suffix}'


def _is_http_url(value):
    parsed = urlsplit((value or '').strip())
    return parsed.scheme in {'http', 'https'} and bool(parsed.netloc)


def publish_to_ckan(request):
    if request.method != 'POST':
        return JsonResponse({'error': 'Only POST allowed'}, status=405)
    
    # Authenticate user
    user_id = request.session.get('user_id')
    if not user_id:
        return JsonResponse({'error': 'Authentication required'}, status=401)

    temporal_input = (request.POST.get('extension_temporal') or '').strip()
    if temporal_input and not _temporal_extent_extras(temporal_input):
        return JsonResponse(
            {
                'error': (
                    'La extensión temporal debe ser un rango como '
                    '"2020 - 2025" o "2020-01-01 / 2025-01-01".'
                )
            },
            status=400,
        )
        
    try:
        
        ckan = CkanClient(user_id=user_id)
        
        local_id = request.POST.get('id_dataset')
        ckan_id = (request.POST.get('identificador') or '').strip()

        is_local_update = bool(local_id)
        is_ckan_update = is_local_update and bool(ckan_id)
        
        files_list = []
        files_json = request.POST.get('dataset_files_data')
        if files_json:
            try:
                files_list = json.loads(files_json)
            except:
                pass

        download_url = (request.POST.get('url_descarga') or '').strip()
        if download_url and not _is_http_url(download_url):
            return JsonResponse(
                {'error': 'La URL de descarga debe empezar por http:// o https://.'},
                status=400,
            )

        title = request.POST.get('titulo')
        
        if not title and files_list:
            first_file_name = files_list[0].get('name', '')
            if first_file_name:
                title = first_file_name.rsplit('.', 1)[0]
        
        description = (request.POST.get('descripcion') or '').strip()
        
        tags_input = request.POST.get('palabras_clave', '')
        tags = [{'name': t.strip()} for t in tags_input.split(',') if t.strip()]
        
        license_id = request.POST.get('licencia', 'cc-by')
        
        organization_id = request.POST.get('organization_id')
        
        if not organization_id and not is_ckan_update:
             return JsonResponse({'error': 'Organization ID is required for new datasets'}, status=400)

        user_details = Usuario.objects.filter(pk=user_id).values_list('nombre', 'correo').first()
        author_name, author_email = user_details or ('', '')
            
        metadata = {
            'title': title or 'Nuevo Dataset',
            'notes': description,
            'tags': tags,
            'extras': _build_ckan_dcat_extras(request.POST),
            'license_id': license_id,
            'author': author_name,
            'author_email': author_email,
            'maintainer': author_name,
            'maintainer_email': author_email,
            'private': True 
        }
        
        if is_ckan_update:
            ckan_resp = ckan.update_dataset(ckan_id, metadata, organization_id)
        else:
            metadata['name'] = _ckan_dataset_name(title)
            
            ckan_resp = ckan.create_dataset(metadata, organization_id)
            
        ckan_dataset_id = ckan_resp['result']['id']
        
        for file_info in files_list:
            content_original = file_info.get('content', '')
            if not content_original: continue
            
            if 'base64,' in content_original:
                _, b64_data = content_original.split('base64,')
            else:
                b64_data = content_original
            
            try:
                file_bytes = base64.b64decode(b64_data)
                file_obj = io.BytesIO(file_bytes)
                filename = file_info.get('name', 'resource')
                file_fmt = file_info.get('type') or request.POST.get('formato', '')
                distribution_description = (
                    request.POST.get('descripcion_distribucion') or ''
                ).strip()
                
                ckan.resource_create(
                    ckan_dataset_id,
                    file_obj,
                    filename,
                    file_fmt,
                    distribution_description,
                )
            except Exception:
                continue

        if download_url:
            ckan.resource_upsert_url(
                ckan_dataset_id,
                download_url,
                request.POST.get('formato', '').strip(),
                (request.POST.get('descripcion_distribucion') or '').strip(),
            )
        
        dataset_metadata = Dataset.metadata_from_form(request.POST)
        dataset_metadata['identificador'] = ckan_dataset_id
        dataset_metadata['titulo'] = title
        name = request.POST.get('name') or title

        if is_local_update:
            Dataset.objects.filter(pk=local_id).update(
                nombre=name,
                **dataset_metadata,
            )
        else:
            dataset = Dataset.objects.create(
                usuario_id=user_id,
                nombre=name,
                **dataset_metadata,
            )
            local_id = dataset.id_dataset
                
        if local_id and files_list:
            for file_info in files_list:
                content_original = file_info.get('content', '')
                if not content_original:
                    continue
                
                if 'base64,' in content_original:
                        _, content_base64 = content_original.split('base64,')
                else:
                        content_base64 = content_original
                
                try:
                    file_bytes = base64.b64decode(content_base64)
                    if b'\x00' in file_bytes:
                        file_content = content_base64
                    else:
                        try:
                            file_content = file_bytes.decode('utf-8')
                        except UnicodeDecodeError:
                            file_content = file_bytes.decode('latin-1')
                except Exception:
                    continue

                file_name = file_info.get('name', '').lower()
                file_type = file_info.get('type', '').lower()
                formato_seleccionado = request.POST.get('formato', '')
                
                tipo_formato = None
                if formato_seleccionado:
                    tipo_formato = formato_seleccionado.upper()
                elif file_name.endswith('.csv') or 'csv' in file_type:
                    tipo_formato = 'CSV'
                elif file_name.endswith('.json') or 'json' in file_type:
                    tipo_formato = 'JSON'
                elif file_name.endswith('.ttl') or 'turtle' in file_type:
                    tipo_formato = 'RDF-TURTLE'
                elif file_name.endswith('.xml') or file_name.endswith('.rdf') or 'xml' in file_type or 'rdf' in file_type:
                    tipo_formato = 'RDF-XML'
                
                if not tipo_formato:
                    tipo_formato = formato_seleccionado.upper() if formato_seleccionado else 'CSV'
                
                if tipo_formato not in ['CSV', 'RDF-XML', 'RDF-TURTLE', 'JSON']:
                    tipo_formato = 'CSV'

                Fichero.objects.create(
                    dataset_id=local_id,
                    tipo_formato=tipo_formato,
                    contenido=file_content,
                    nombre_archivo=file_info.get('name', ''),
                )

        return JsonResponse({'success': True, 'dataset_id': local_id, 'ckan_id': ckan_dataset_id})
        
    except Exception as e:
        import traceback
        traceback.print_exc()
        return JsonResponse({'error': str(e)}, status=500)

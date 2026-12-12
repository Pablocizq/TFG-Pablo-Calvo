from django.shortcuts import render, redirect, get_object_or_404
from django.views.decorators.http import require_GET, require_POST
from django.db import DatabaseError
from ..models import Dataset, Fichero, Usuario
from ..parsers.property_extraction_strategy import (
    CSVExtractionStrategy,
    JSONExtractionStrategy,
    RDFXMLExtractionStrategy,
    RDFTurtleExtractionStrategy
)
import json
import base64
import re
import os
from urllib.parse import unquote, urljoin, urlsplit
from ..services.ckan_service import CkanClient
from .metadata import MAX_METADATA_URL_LENGTH, _validate_http_url

DATASET_FILE_FORMATS = {'CSV', 'RDF-XML', 'RDF-TURTLE', 'JSON'}


def _dataset_file_format(selected_format, filename):
    selected = (selected_format or '').strip().upper()
    if selected in DATASET_FILE_FORMATS:
        return selected

    extension = os.path.splitext(filename.lower())[1]
    return {
        '.csv': 'CSV',
        '.json': 'JSON',
        '.ttl': 'RDF-TURTLE',
        '.xml': 'RDF-XML',
        '.rdf': 'RDF-XML',
    }.get(extension)


def inicio(request):
    # Verificar autenticación
    user_id = request.session.get('user_id')
    if not user_id:
        return redirect('login')
    
    # Obtener nombre de usuario para mostrarlo
    user_name = request.session.get('user_name', 'Usuario')
    
    # Filtrar conjuntos por el usuario autenticado
    conjuntos = Dataset.objects.filter(usuario_id=user_id)
    return render(request, 'inicio.html', {
        'conjuntos': conjuntos,
        'user_name': user_name
    })


@require_POST
def dataset_delete(request, pk):
    """Eliminar un Dataset por su PK y redirigir a la página de inicio.

    Usamos POST para evitar borrados por GET y `get_object_or_404` para
    manejar el caso en que no exista.
    """
    dataset = get_object_or_404(Dataset, pk=pk)
    
    # Verificar si se solicitó borrar de CKAN
    delete_ckan = request.POST.get('delete_ckan') == 'true'
    
    # Si se solicitó borrar de CKAN y el dataset tiene identificador
    if delete_ckan and dataset.identificador:
        user_id = request.session.get('user_id')
        if user_id:
            try:
                ckan = CkanClient(user_id)
                ckan.delete_dataset(dataset.identificador)
            except Exception as e:
                # En un entorno real, usar logging. Por ahora imprimimos en consola
                print(f"Error borrando dataset {dataset.identificador} de CKAN: {e}")
    
    dataset.delete()

    return redirect('inicio')


def crear_conjunto(request):
    """Muestra el formulario y procesa el POST para crear un nuevo conjunto."""
    if request.method == 'POST':
        name = request.POST.get('name', '').strip()
        data_url = request.POST.get('data_url', '').strip()
        metadata_url = request.POST.get('url_metadatos', '').strip()
        metadata_source = request.POST.get('metadata_source', '')
        next_page = request.POST.get('next', '')
        if not name:
            # Si venimos desde metadatos, mostramos el error en esa plantilla
            if next_page == 'metadatos':
                return render(request, 'metadatos.html', {
                    'error': 'El nombre no puede estar vacío.',
                    'name': name,
                })
            return render(request, 'crear_conjunto.html', {
                'error': 'El nombre no puede estar vacío.',
                'name': name,
            })

        try:
            if data_url:
                data_url, _, _, _ = _validate_http_url(data_url)
            if metadata_url:
                metadata_url, _, _, _ = _validate_http_url(metadata_url)
        except ValueError as exc:
            return render(request, 'metadatos.html', {
                'error': str(exc),
                'name': name,
                'data_url': data_url,
                'metadata_url': metadata_url,
                'formato': request.POST.get('formato', ''),
                'metadata_content': request.POST.get('metadata_content', ''),
            })

        dataset_files_data = request.POST.get('dataset_files_data', '')
        if dataset_files_data:
            try:
                posted_files = json.loads(dataset_files_data)
            except json.JSONDecodeError:
                posted_files = None
            if not isinstance(posted_files, list):
                return render(request, 'metadatos.html', {
                    'error': 'No se pudieron leer los ficheros seleccionados. Vuelve a seleccionarlos.',
                    'name': name,
                    'data_url': data_url,
                    'metadata_url': metadata_url,
                    'formato': request.POST.get('formato', ''),
                })
            if any(
                not isinstance(file_info, dict)
                or not isinstance(file_info.get('name', ''), str)
                or not isinstance(file_info.get('type', ''), str)
                or not isinstance(file_info.get('content', ''), str)
                for file_info in posted_files
            ):
                return render(request, 'metadatos.html', {
                    'error': 'El formato de los ficheros seleccionados no es válido.',
                    'name': name,
                    'data_url': data_url,
                    'metadata_url': metadata_url,
                    'formato': request.POST.get('formato', ''),
                })
        else:
            posted_files = []

        if data_url and posted_files:
            return render(request, 'metadatos.html', {
                'error': 'Selecciona ficheros de datos o introduce una URL, pero no ambas opciones.',
                'name': name,
                'data_url': data_url,
                'metadata_url': metadata_url,
                'formato': request.POST.get('formato', ''),
                'metadata_content': request.POST.get('metadata_content', ''),
            })
        if metadata_url and metadata_source == 'file':
            return render(request, 'metadatos.html', {
                'error': 'Selecciona un fichero de metadatos o introduce una URL, pero no ambas opciones.',
                'name': name,
                'data_url': data_url,
                'metadata_url': metadata_url,
                'formato': request.POST.get('formato', ''),
            })

        try:
            dataset_metadata = Dataset.metadata_from_form(request.POST)
            dataset_metadata['identificador'] = None
            dataset_metadata['url_metadatos'] = metadata_url or None
            dataset = Dataset.objects.create(
                usuario_id=request.session.get('user_id', 1),
                nombre=name,
                **dataset_metadata,
            )
            id_dataset = dataset.id_dataset
            formato_seleccionado = dataset.formato or ''

            if data_url:
                try:
                    url_parts = urlsplit(data_url)
                except ValueError as exc:
                    raise ValueError('La URL de datos no tiene un formato válido.') from exc
                filename = os.path.basename(unquote(url_parts.path)) or url_parts.hostname or 'datos'
                Fichero.objects.create(
                    dataset_id=id_dataset,
                    tipo_formato=_dataset_file_format(formato_seleccionado, filename),
                    url_datos=data_url,
                    nombre_archivo=filename,
                )

            for file_info in posted_files:
                content_original = file_info.get('content', '')
                if not content_original:
                    continue

                match = re.search(r'base64,(.+)', content_original)
                content_base64 = match.group(1) if match else content_original
                try:
                    file_bytes = base64.b64decode(content_base64)
                    if b'\x00' in file_bytes:
                        file_content = content_base64
                    else:
                        try:
                            file_content = file_bytes.decode('utf-8')
                        except UnicodeDecodeError:
                            file_content = file_bytes.decode('latin-1')
                except (ValueError, TypeError):
                    continue

                file_name = file_info.get('name', '').lower()
                file_type = file_info.get('type', '').lower()
                tipo_formato = _dataset_file_format(formato_seleccionado, file_name)
                if not tipo_formato:
                    if 'csv' in file_type:
                        tipo_formato = 'CSV'
                    elif 'json' in file_type:
                        tipo_formato = 'JSON'
                    elif 'turtle' in file_type:
                        tipo_formato = 'RDF-TURTLE'
                    elif 'xml' in file_type or 'rdf' in file_type:
                        tipo_formato = 'RDF-XML'
                    else:
                        tipo_formato = 'CSV'

                Fichero.objects.create(
                    dataset_id=id_dataset,
                    tipo_formato=tipo_formato,
                    contenido=file_content,
                    nombre_archivo=file_info.get('name', ''),
                )
        except DatabaseError as e:
            # Devolver mensaje en plantilla para depuración
            err_msg = str(e)
            if next_page == 'metadatos':
                return render(request, 'metadatos.html', {
                    'error': f'Error al guardar en la base de datos: {err_msg}',
                    'name': name,
                })
            return render(request, 'crear_conjunto.html', {
                'error': f'Error al guardar en la base de datos: {err_msg}',
                'name': name,
            })

        # Insert OK
        if next_page == 'metadatos':
            # Redirigir a inicio.html como solicitó el usuario
            return redirect('inicio')
    # GET
    return render(request, 'crear_conjunto.html')


def visualizar(request, pk):
    """Muestra la página de visualización para un conjunto concreto."""
    conjunto = get_object_or_404(Dataset, pk=pk)
    
    ficheros_list = [
        {
            'id': fichero.id_fichero,
            'tipo_formato': fichero.tipo_formato,
            'nombre_archivo': fichero.nombre_archivo,
            'contenido': fichero.contenido,
        }
        for fichero in Fichero.objects.filter(dataset_id=pk).order_by('id_fichero')
    ]
    
    fichero_index = int(request.GET.get('fichero', 0))
    if fichero_index < 0:
        fichero_index = 0
    if fichero_index >= len(ficheros_list):
        fichero_index = max(0, len(ficheros_list) - 1)
    
    propiedades_lista = []
    extracto = 'No hay extractos para mostrar'
    fichero_actual = None
    csv_data = None  # Store CSV data here
    
    if ficheros_list and fichero_index < len(ficheros_list):
        fichero_actual = ficheros_list[fichero_index]
        contenido = fichero_actual['contenido']
        tipo_formato = fichero_actual['tipo_formato']
        nombre_archivo = fichero_actual['nombre_archivo'] or ''
        
        # Detect actual format from filename extension (more reliable than tipo_formato)
        actual_format = tipo_formato  # Default to DB value
        nombre_lower = nombre_archivo.lower()
        if nombre_lower.endswith('.csv'):
            actual_format = 'CSV'
        elif nombre_lower.endswith('.json'):
            actual_format = 'JSON'
        elif nombre_lower.endswith('.ttl'):
            actual_format = 'RDF-TURTLE'
        elif nombre_lower.endswith('.xml') or nombre_lower.endswith('.rdf'):
            actual_format = 'RDF-XML'
        
        if contenido:
            if _es_base64(contenido):
                propiedades_lista = ['Archivo binario codificado en base64']
                extracto = "Este archivo está codificado en base64. No se puede mostrar como texto."
            else:
                strategy = _get_extraction_strategy_by_format(actual_format)
                
                if strategy:
                    try:
                        properties = strategy.extract_properties(contenido)
                        propiedades_lista = [prop.name for prop in properties]
                    except Exception as e:
                        print(f"Error extracting properties: {e}")
                        propiedades_lista = [f'Error al extraer propiedades: {str(e)}']
                else:
                    propiedades_lista = [f'Formato no soportado: {actual_format}']
                
                # Logic for CSV Table Visualization
                if actual_format and actual_format.upper() == 'CSV':
                    try:
                        import csv
                        from io import StringIO
                        
                        # Use StringIO to treat string as file
                        f = StringIO(contenido)
                        
                        # Attempt to detect delimiter
                        try:
                            sample = contenido[:1024]
                            sniffer = csv.Sniffer()
                            dialect = sniffer.sniff(sample, delimiters=',;\t|')
                            delimiter = dialect.delimiter
                        except csv.Error:
                            # Fallback manual detection
                            delimiters = [',', ';', '\t', '|']
                            counts = {d: contenido.count(d) for d in delimiters}
                            delimiter = max(counts, key=counts.get) if counts else ','
                            
                        # Read CSV
                        reader = csv.reader(f, delimiter=delimiter)
                        
                        # Extract headers and rows (limit to 20 rows)
                        headers = next(reader, [])
                        rows = []
                        for i, row in enumerate(reader):
                            if i >= 20:
                                break
                            rows.append(row)
                            
                        csv_data = {
                            'headers': headers,
                            'rows': rows,
                            'delimiter': delimiter
                        }

                    except Exception as e:
                        pass  # Silently fail, csv_data will remain None
                        csv_data = None  # Ensure csv_data is None on error
                else:
                    # Not a CSV file - ensure csv_data remains None
                    csv_data = None
                
                # Format JSON for better readability
                if actual_format and actual_format.upper() == 'JSON':
                    try:
                        # Try to parse and pretty-print the JSON
                        json_obj = json.loads(contenido)
                        extracto = json.dumps(json_obj, indent=2, ensure_ascii=False)
                        # Limit to first 2000 chars after formatting
                        if len(extracto) > 2000:
                            extracto = extracto[:2000] + '\n... (contenido truncado)'
                    except (json.JSONDecodeError, Exception):
                        extracto = contenido[:2000] + ('...' if len(contenido) > 2000 else '')
                else:
                    extracto = contenido[:2000] + ('...' if len(contenido) > 2000 else '')
    
    prev_index = fichero_index - 1 if fichero_index > 0 else None
    next_index = fichero_index + 1 if fichero_index < len(ficheros_list) - 1 else None
    current_num = fichero_index + 1
    
    context = {
        'conjunto': conjunto,
        'ficheros': ficheros_list,
        'fichero_actual': fichero_actual,
        'fichero_index': fichero_index,
        'prev_index': prev_index,
        'next_index': next_index,
        'current_num': current_num,
        'total_ficheros': len(ficheros_list),
        'propiedades_lista': propiedades_lista,
        'extracto': extracto,
    }
    
    # Add CSV context if available
    if csv_data:
        context['csv_context'] = csv_data
    
    return render(request, 'visualizar.html', context)


def _get_extraction_strategy_by_format(tipo_formato: str):
    """Get appropriate extraction strategy based on format type."""
    if tipo_formato == 'CSV':
        return CSVExtractionStrategy()
    elif tipo_formato == 'JSON':
        return JSONExtractionStrategy()
    elif tipo_formato == 'RDF-XML':
        return RDFXMLExtractionStrategy()
    elif tipo_formato == 'RDF-TURTLE':
        return RDFTurtleExtractionStrategy()
    return None


def _es_base64(s):
    """Verifica si una cadena es base64 válido."""
    try:
        if isinstance(s, str) and len(s) > 0:
            # Intentar decodificar
            base64.b64decode(s, validate=True)
            # Verificar que no sea texto normal (base64 tiene caracteres específicos)
            import string
            base64_chars = string.ascii_letters + string.digits + '+/='
            if all(c in base64_chars or c.isspace() for c in s[:100]):
                return True
    except:
        pass
    return False


def _procesar_csv(contenido):
    """Procesa un archivo CSV y extrae propiedades y extracto."""
    lineas = contenido.split('\n')
    if not lineas:
        return 'No hay datos CSV', 'Archivo CSV vacío'
    
    # Primera línea como encabezados
    headers = [h.strip().strip('"') for h in lineas[0].split(',')]
    
    # Propiedades: número de columnas, número de filas
    num_filas = len([l for l in lineas if l.strip()])
    propiedades = f"Columnas: {len(headers)}\nFilas: {num_filas - 1}\n\nColumnas:\n"
    propiedades += '\n'.join([f"  - {h}" for h in headers])
    
    # Extracto: primeras 10 líneas
    extracto = '\n'.join(lineas[:10])
    if len(lineas) > 10:
        extracto += f"\n\n... ({len(lineas) - 10} líneas más)"
    
    return propiedades, extracto


def _procesar_json(contenido):
    """Procesa un archivo JSON y extrae propiedades y extracto."""
    try:
        data = json.loads(contenido)
        
        if isinstance(data, dict):
            # Propiedades: claves del objeto
            propiedades = f"Tipo: Objeto JSON\nClaves: {len(data)}\n\nPropiedades:\n"
            propiedades += '\n'.join([f"  - {k}: {type(v).__name__}" for k, v in list(data.items())[:20]])
            if len(data) > 20:
                propiedades += f"\n  ... ({len(data) - 20} propiedades más)"
            
            # Extracto: JSON formateado (primeros 50 caracteres de cada valor)
            extracto = json.dumps(data, indent=2, ensure_ascii=False)
            if len(extracto) > 2000:
                extracto = extracto[:2000] + '\n... (contenido truncado)'
        elif isinstance(data, list):
            propiedades = f"Tipo: Array JSON\nElementos: {len(data)}\n"
            if data and isinstance(data[0], dict):
                propiedades += f"\nPropiedades del primer elemento:\n"
                propiedades += '\n'.join([f"  - {k}: {type(v).__name__}" for k, v in list(data[0].items())[:10]])
            
            extracto = json.dumps(data[:5], indent=2, ensure_ascii=False)
            if len(data) > 5:
                extracto += f"\n... ({len(data) - 5} elementos más)"
        else:
            propiedades = f"Tipo: {type(data).__name__}"
            extracto = str(data)
        
        return propiedades, extracto
    except json.JSONDecodeError:
        return 'Error: JSON inválido', contenido[:1000]


def _procesar_rdf(contenido, tipo_formato):
    """Procesa un archivo RDF y extrae propiedades y extracto."""
    import re
    
    if tipo_formato == 'RDF-TURTLE':
        lineas = contenido.split('\n')
        propiedades_list = [f"Tipo: {tipo_formato}", f"Líneas totales: {len(lineas)}"]
        
        # Extraer prefijos
        prefixes = {}
        prefix_pattern = r'@prefix\s+(\w+):\s+<([^>]+)>'
        for match in re.finditer(prefix_pattern, contenido):
            prefixes[match.group(1)] = match.group(2)
        
        if prefixes:
            propiedades_list.append(f"\nPrefijos ({len(prefixes)}):")
            for prefix, uri in list(prefixes.items())[:10]:
                propiedades_list.append(f"  {prefix}: <{uri}>")
            if len(prefixes) > 10:
                propiedades_list.append(f"  ... ({len(prefixes) - 10} prefijos más)")
        
        # Extraer recursos (sujetos) - mejorado
        # En Turtle, los sujetos aparecen al inicio de las líneas o después de punto
        sujetos = set()
        # Patrón para sujetos al inicio de línea o después de punto
        sujeto_pattern = r'(?:^|\.\s*)(<[^>]+>|[\w]+:[\w-]+|_:[\w]+)'
        for match in re.finditer(sujeto_pattern, contenido, re.MULTILINE):
            sujeto = match.group(1)
            if not sujeto.startswith('@') and 'base64' not in sujeto.lower():
                sujetos.add(sujeto)
        
        if sujetos:
            propiedades_list.append(f"\nRecursos únicos encontrados: {len(sujetos)}")
            for sujeto in list(sujetos)[:10]:
                propiedades_list.append(f"  - {sujeto}")
            if len(sujetos) > 10:
                propiedades_list.append(f"  ... ({len(sujetos) - 10} recursos más)")
        
        # Extraer propiedades comunes (predicados)
        propiedades_comunes = {
            'dct:title': [],
            'dct:description': [],
            'dct:identifier': [],
            'dct:type': [],
            'dct:language': [],
            'dcat:theme': [],
            'dct:issued': [],
            'dct:modified': [],
            'dct:publisher': [],
            'dct:format': [],
            'dct:license': [],
            'dcat:downloadURL': [],
            'dcat:accessURL': [],
        }
        
        for prop in propiedades_comunes.keys():
            # Buscar triples con este predicado en Turtle
            # Formato: predicado "valor" o predicado 'valor'
            patterns = [
                rf'{re.escape(prop)}\s+["\']([^"\']+)["\']',  # Literales con comillas
                rf'{re.escape(prop)}\s+<([^>]+)>',  # URIs
                rf'{re.escape(prop)}\s+([\w]+:[\w-]+)',  # Prefijos
            ]
            matches = []
            for pattern in patterns:
                matches.extend(re.findall(pattern, contenido))
            if matches:
                propiedades_comunes[prop] = matches[:3]  # Primeros 3 valores
        
        propiedades_encontradas = {k: v for k, v in propiedades_comunes.items() if v}
        if propiedades_encontradas:
            propiedades_list.append(f"\nPropiedades principales encontradas ({len(propiedades_encontradas)}):")
            for prop, valores in list(propiedades_encontradas.items())[:15]:
                valores_str = ', '.join(valores) if len(valores) == 1 else f"{valores[0]} (+{len(valores)-1} más)"
                propiedades_list.append(f"  {prop}: {valores_str}")
        
        # Contar triples aproximados (líneas con predicado)
        triples_count = len(re.findall(r'\s+\w+:\w+\s+', contenido))
        if triples_count > 0:
            propiedades_list.append(f"\nTriples aproximados: {triples_count}")
        
        propiedades = '\n'.join(propiedades_list)
        extracto = contenido[:2000]
        if len(contenido) > 2000:
            extracto += '\n... (contenido truncado)'
    
    elif tipo_formato == 'RDF-XML':
        propiedades_list = [f"Tipo: {tipo_formato}"]
        
        # Extraer namespaces
        namespaces = {}
        ns_pattern = r'xmlns(?::(\w+))?="([^"]+)"'
        for match in re.finditer(ns_pattern, contenido):
            prefix = match.group(1) or 'default'
            uri = match.group(2)
            namespaces[prefix] = uri
        
        if namespaces:
            propiedades_list.append(f"\nNamespaces ({len(namespaces)}):")
            for prefix, uri in list(namespaces.items())[:10]:
                propiedades_list.append(f"  {prefix}: {uri}")
            if len(namespaces) > 10:
                propiedades_list.append(f"  ... ({len(namespaces) - 10} namespaces más)")
        
        # Extraer elementos principales
        # Buscar elementos RDF:Description o elementos con rdf:about
        descriptions = re.findall(r'<rdf:Description[^>]*rdf:about=["\']([^"\']+)["\'][^>]*>', contenido)
        if descriptions:
            propiedades_list.append(f"\nRecursos descritos: {len(descriptions)}")
            for desc in descriptions[:5]:
                propiedades_list.append(f"  - {desc}")
            if len(descriptions) > 5:
                propiedades_list.append(f"  ... ({len(descriptions) - 5} recursos más)")
        
        # Extraer propiedades comunes de elementos
        propiedades_comunes = {
            'dct:title': [],
            'dct:description': [],
            'dct:identifier': [],
            'dct:type': [],
            'dct:language': [],
            'dcat:theme': [],
            'dct:issued': [],
            'dct:modified': [],
            'dct:publisher': [],
            'dct:format': [],
            'dct:license': [],
            'dcat:downloadURL': [],
            'dcat:accessURL': [],
        }
        
        for prop in propiedades_comunes.keys():
            # Buscar elementos con este nombre en XML
            # Puede ser con namespace o sin él
            patterns = [
                rf'<{re.escape(prop)}[^>]*>([^<]+)</{re.escape(prop)}>',  # Con namespace completo
                rf'<{prop.split(":")[-1]}[^>]*>([^<]+)</{prop.split(":")[-1]}>',  # Sin namespace
                rf'<[^>]*{re.escape(prop)}[^>]*>([^<]+)</[^>]*>',  # Variación
            ]
            matches = []
            for pattern in patterns:
                matches.extend(re.findall(pattern, contenido))
            if matches:
                propiedades_comunes[prop] = [m.strip() for m in matches[:3] if m.strip()]
        
        propiedades_encontradas = {k: v for k, v in propiedades_comunes.items() if v}
        if propiedades_encontradas:
            propiedades_list.append(f"\nPropiedades principales encontradas ({len(propiedades_encontradas)}):")
            for prop, valores in list(propiedades_encontradas.items())[:15]:
                valores_str = ', '.join(valores) if len(valores) == 1 else f"{valores[0]} (+{len(valores)-1} más)"
                propiedades_list.append(f"  {prop}: {valores_str}")
        
        # Contar elementos XML
        elementos = re.findall(r'<[^/>]+>', contenido)
        propiedades_list.append(f"\nElementos XML totales: {len(elementos)}")
        
        # Buscar tipos de recursos (rdf:type)
        tipos = re.findall(r'rdf:type\s+rdf:resource=["\']([^"\']+)["\']', contenido)
        if tipos:
            tipos_unicos = list(set(tipos))
            propiedades_list.append(f"\nTipos de recursos encontrados ({len(tipos_unicos)}):")
            for tipo in tipos_unicos[:10]:
                propiedades_list.append(f"  - {tipo}")
            if len(tipos_unicos) > 10:
                propiedades_list.append(f"  ... ({len(tipos_unicos) - 10} tipos más)")
        
        propiedades = '\n'.join(propiedades_list)
        extracto = contenido[:2000]
        if len(contenido) > 2000:
            extracto += '\n... (contenido truncado)'
    
    else:
        propiedades = f"Tipo: {tipo_formato}"
        extracto = contenido[:2000] if len(contenido) > 2000 else contenido
    
    return propiedades, extracto

import json

from django.http import JsonResponse


class DeterministicGeminiMiddleware:
    values = {
        'titulo': 'Conjunto de prueba inferido',
        'descripcion': 'Descripción de prueba.',
        'tema': 'Ciencia y tecnología',
        'palabras_clave': 'prueba, datos abiertos',
        'extension_temporal': '01-01-2020 / 31-12-2025',
        'extension_espacial': 'Zaragoza',
    }

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.path != '/api/generate-metadata/':
            return self.get_response(request)
        if request.method != 'POST':
            return JsonResponse({'error': 'Only POST requests allowed'}, status=405)
        if not request.session.get('user_id'):
            return JsonResponse({'error': 'Authentication required'}, status=401)

        try:
            data = json.loads(request.body)
        except json.JSONDecodeError:
            return JsonResponse({'error': 'Invalid JSON'}, status=400)

        field_id = data.get('field_id')
        value = self.values.get(field_id)
        if value is None:
            return JsonResponse({'error': 'Unknown metadata field'}, status=400)

        return JsonResponse({
            'value': value,
            'field_id': field_id,
            'success': True,
        })

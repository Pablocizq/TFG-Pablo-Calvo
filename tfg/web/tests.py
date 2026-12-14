import base64
import json
import socket
from unittest.mock import MagicMock, patch

from django.test import RequestFactory, SimpleTestCase
from google.genai.errors import ClientError

from . import views
from .services.ckan_service import CKAN_REQUEST_TIMEOUT, CkanClient


class DatasetUrlTests(SimpleTestCase):
    def setUp(self):
        self.request_factory = RequestFactory()

    @patch('web.views.Dataset.objects.create')
    @patch('web.views.Fichero.objects.create')
    def test_create_dataset_persists_data_url_as_file_reference(
        self,
        create_file,
        create_dataset,
    ):
        create_dataset.return_value.id_dataset = 42

        request = self.request_factory.post('/crear-conjunto/', {
            'name': 'Datos de ejemplo',
            'data_url': 'https://datos.example/dataset.csv',
            'formato': 'CSV',
            'url_metadatos': 'https://metadata.example/catalog.json',
            'metadata_source': 'url',
            'metadata_content': '{"title":"Datos de ejemplo"}',
            'next': 'metadatos',
        })
        request.session = {'user_id': 7}

        response = views.crear_conjunto(request)

        self.assertEqual(response.status_code, 302)
        dataset_values = create_dataset.call_args.kwargs
        self.assertEqual(dataset_values['usuario_id'], 7)
        self.assertEqual(dataset_values['nombre'], 'Datos de ejemplo')
        self.assertEqual(
            dataset_values['url_metadatos'],
            'https://metadata.example/catalog.json',
        )
        create_file.assert_called_once_with(
            dataset_id=42,
            tipo_formato='CSV',
            url_datos='https://datos.example/dataset.csv',
            nombre_archivo='dataset.csv',
        )

    def test_rejects_data_url_and_uploaded_files_together(self):
        request = self.request_factory.post('/crear-conjunto/', {
            'name': 'Datos de ejemplo',
            'data_url': 'https://datos.example/dataset.csv',
            'dataset_files_data': '[{"name":"data.csv","content":"data:text/csv;base64,YQ=="}]',
            'next': 'metadatos',
        })
        request.session = {'user_id': 7}

        response = views.crear_conjunto(request)

        self.assertEqual(response.status_code, 200)
        self.assertIn(
            'Selecciona ficheros de datos o introduce una URL',
            response.content.decode(),
        )

    def test_rejects_metadata_file_and_url_together(self):
        request = self.request_factory.post('/crear-conjunto/', {
            'name': 'Datos de ejemplo',
            'url_metadatos': 'https://metadata.example/catalog.json',
            'metadata_source': 'file',
            'metadata_content': '{"title":"manual"}',
            'next': 'metadatos',
        })
        request.session = {'user_id': 7}

        response = views.crear_conjunto(request)

        self.assertEqual(response.status_code, 200)
        self.assertIn(
            'Selecciona un fichero de metadatos o introduce una URL',
            response.content.decode(),
        )


class RemoteMetadataTests(SimpleTestCase):
    @patch('web.views.socket.getaddrinfo')
    @patch('web.views.requests.Session')
    def test_fetches_text_from_a_public_http_url(self, session_factory, getaddrinfo):
        getaddrinfo.return_value = [
            (socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, '', ('93.184.216.34', 80))
        ]
        session = session_factory.return_value
        response = MagicMock()
        response.status_code = 200
        response.headers = {'Content-Length': '16'}
        response.encoding = 'utf-8'
        response.iter_content.return_value = [b'{"title":"demo"}']
        session.get.return_value = response

        content = views._fetch_remote_metadata('http://metadata.example/catalog.json')

        self.assertEqual(content, '{"title":"demo"}')
        session.get.assert_called_once()
        self.assertFalse(session.trust_env)
        self.assertFalse(session.get.call_args.kwargs['allow_redirects'])

    @patch('web.views.socket.getaddrinfo')
    def test_rejects_private_dns_destinations(self, getaddrinfo):
        getaddrinfo.return_value = [
            (socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, '', ('10.0.0.12', 80))
        ]

        with self.assertRaises(views.MetadataFetchError):
            views._validate_public_metadata_url('http://metadata.example/catalog.json')


    @patch('web.views.socket.getaddrinfo')
    @patch('web.views.requests.Session')
    def test_rejects_redirects_to_private_addresses(self, session_factory, getaddrinfo):
        getaddrinfo.return_value = [
            (socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, '', ('93.184.216.34', 80))
        ]
        session = session_factory.return_value
        response = MagicMock()
        response.status_code = 302
        response.headers = {'Location': 'http://127.0.0.1/admin'}
        session.get.return_value = response

        with self.assertRaises(views.MetadataFetchError):
            views._fetch_remote_metadata('http://metadata.example/catalog.json')

        session.get.assert_called_once()

    @patch('web.views.socket.getaddrinfo')
    @patch('web.views.requests.Session')
    def test_rejects_metadata_larger_than_the_response_limit(self, session_factory, getaddrinfo):
        getaddrinfo.return_value = [
            (socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, '', ('93.184.216.34', 443))
        ]
        session = session_factory.return_value
        response = MagicMock()
        response.status_code = 200
        response.headers = {'Content-Length': str(views.MAX_METADATA_RESPONSE_BYTES + 1)}
        session.get.return_value = response

        with self.assertRaises(views.MetadataFetchError):
            views._fetch_remote_metadata('https://metadata.example/catalog.json')

        response.iter_content.assert_not_called()

    @patch('web.views.metadata._fetch_remote_metadata', return_value='{"title":"Datos abiertos"}')
    def test_metadata_page_receives_remote_content_for_prefill(self, fetch_metadata):
        response = self.client.get('/metadatos/', {
            'name': 'Dataset',
            'data_url': 'https://datos.example/data.csv',
            'metadata_url': 'https://metadata.example/catalog.json',
            'metadata_source': 'url',
        })

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['metadata_content'], '{"title":"Datos abiertos"}')
        self.assertContains(response, 'remote-metadata-content')
        self.assertContains(response, 'data-metadata-extract-url="/api/extract-metadata/"')
        fetch_metadata.assert_called_once_with('https://metadata.example/catalog.json')

    def test_metadata_page_reports_private_url_without_fetching_it(self):
        response = self.client.get('/metadatos/', {
            'name': 'Dataset',
            'metadata_url': 'http://127.0.0.1/admin',
            'metadata_source': 'url',
        })

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'servidor público')


class MetadataExtractionApiTests(SimpleTestCase):
    def test_extract_metadata_api_maps_json_ld_fields(self):
        response = self.client.post(
            '/api/extract-metadata/',
            data=json.dumps({
                'content': json.dumps({
                    'title': 'Datos abiertos',
                    'keywords': ['agua', 'río'],
                }),
            }),
            content_type='application/json',
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['fields']['titulo'], 'Datos abiertos')
        self.assertEqual(response.json()['fields']['palabras_clave'], 'agua, río')

    def test_extract_metadata_api_rejects_malformed_json_request(self):
        response = self.client.post(
            '/api/extract-metadata/',
            data='{',
            content_type='application/json',
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn('JSON válido', response.json()['error'])


class CkanDcatMappingTests(SimpleTestCase):
    @patch('web.views.metadata._get_dataset_data', return_value={})
    @patch('web.views.metadata.get_object_or_404')
    def test_edit_page_shows_ckan_success_message(self, get_dataset, get_dataset_data):
        get_dataset.return_value = MagicMock()

        request = RequestFactory().get('/dataset/17/editar/?ckan_status=updated')
        response = views.editar_metadatos(request, '17')

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Metadatos actualizados correctamente en CKAN.')

    @patch('web.services.ckan_service.requests.post')
    def test_ckan_requests_use_a_finite_timeout(self, post):
        response = MagicMock()
        post.return_value = response
        client = CkanClient.__new__(CkanClient)
        client.base_url = 'https://ckan.example/api/3/action/'
        client.api_key = 'test-token'

        client._post('organization_list_for_user', data={'permission': 'create_dataset'})

        self.assertEqual(post.call_args.kwargs['timeout'], CKAN_REQUEST_TIMEOUT)

    def test_generated_ckan_name_fits_the_maximum_length(self):
        title = (
            'Delimitación geográfica y datos técnicos de parques de energía '
            'renovable y potencia instalada'
        )

        name = views._ckan_dataset_name(title)

        self.assertEqual(len(name), views.CKAN_DATASET_NAME_MAX_LENGTH)
        self.assertTrue(name.startswith(views.slugify(title)[:50]))
        self.assertRegex(name, r'^[a-z0-9]+(?:-[a-z0-9]+)*-[0-9a-f]{8}$')

    def test_ckan_client_requests_turtle_from_dcat_action(self):
        client = CkanClient.__new__(CkanClient)
        turtle = '@prefix dcat: <http://www.w3.org/ns/dcat#> .'
        with patch.object(
            client,
            '_post',
            return_value={'success': True, 'result': turtle},
        ) as post:
            result = client.get_dataset_dcat_turtle('dataset-id')

        self.assertEqual(result, turtle.encode('utf-8'))
        post.assert_called_once_with(
            'dcat_dataset_show',
            data={'id': 'dataset-id', 'format': 'ttl'},
        )

    @patch('web.views.metadata.CkanClient')
    @patch('web.views.Dataset.objects.filter')
    def test_download_proxy_returns_ckan_turtle_as_attachment(
        self,
        dataset_filter,
        ckan_client_factory,
    ):
        dataset_filter.return_value.values_list.return_value.first.return_value = (
            'ckan-dataset-id',
            'Dataset de prueba',
        )
        turtle = b'@prefix dcat: <http://www.w3.org/ns/dcat#> .'
        ckan_client_factory.return_value.get_dataset_dcat_turtle.return_value = turtle

        request = RequestFactory().get('/dataset/17/dcat.ttl/?download=1')
        request.session = {'user_id': 7}
        response = views.descargar_dcat_ckan(request, '17')

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.content, turtle)
        self.assertEqual(response['Content-Type'], 'text/turtle; charset=utf-8')
        self.assertEqual(
            response['Content-Disposition'],
            'attachment; filename="dataset-de-prueba.ttl"',
        )
        ckan_client_factory.return_value.get_dataset_dcat_turtle.assert_called_once_with(
            'ckan-dataset-id'
        )

    @patch('web.views.metadata.CkanClient')
    @patch('web.views.Dataset.objects.filter')
    def test_view_link_returns_same_turtle_inline(
        self,
        dataset_filter,
        ckan_client_factory,
    ):
        dataset_filter.return_value.values_list.return_value.first.return_value = (
            'ckan-dataset-id',
            'Dataset de prueba',
        )
        turtle = b'@prefix dcat: <http://www.w3.org/ns/dcat#> .'
        ckan_client_factory.return_value.get_dataset_dcat_turtle.return_value = turtle

        request = RequestFactory().get('/dataset/17/dcat.ttl/')
        request.session = {'user_id': 7}
        response = views.descargar_dcat_ckan(request, '17')

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.content, turtle)
        self.assertEqual(
            response['Content-Disposition'],
            'inline; filename="dataset-de-prueba.ttl"',
        )

    @patch('web.views.Dataset.objects.filter')
    def test_download_proxy_requires_a_session(self, dataset_filter):
        request = RequestFactory().get('/dataset/17/dcat.ttl/')
        request.session = {}

        response = views.descargar_dcat_ckan(request, '17')

        self.assertEqual(response.status_code, 401)
        dataset_filter.assert_not_called()

    def test_turtle_download_normalizes_day_first_temporal_dates(self):
        response = RequestFactory().post('/metadatos/turtle/', {
            'name': 'Dataset de prueba',
            'extension_temporal': '01-01-2015 / 31-12-2025',
        })

        content = views.generar_turtle(response).content.decode()

        self.assertIn('dcat:startDate "2015-01-01"^^xsd:date', content)
        self.assertIn('dcat:endDate "2025-12-31"^^xsd:date', content)

    @patch('web.views.ckan.CkanClient')
    @patch('web.views.Dataset.objects.create')
    @patch('web.views.Usuario.objects.filter')
    def test_publish_sends_dcat_fields_separately_from_description(
        self,
        user_filter,
        create_dataset,
        ckan_client_factory,
    ):
        user_filter.return_value.values_list.return_value.first.return_value = (
            'Pablo',
            'pablo@example.org',
        )
        create_dataset.return_value.id_dataset = 17

        ckan = ckan_client_factory.return_value
        ckan.create_dataset.return_value = {'result': {'id': 'ckan-id'}}

        request = RequestFactory().post('/ckan/publish/', {
            'titulo': 'Dataset de prueba',
            'descripcion': 'Descripción del conjunto',
            'dcat_type': 'dataset',
            'idioma': 'es',
            'tema': 'Medio ambiente',
            'extension_temporal': '2020 - 2025',
            'extension_espacial': 'España',
            'issued': '2025-11-26',
            'modificado': '2025-11-27',
            'publisher_name': 'Agencia de datos',
            'organization_id': 'organization-id',
            'identificador': 'source-catalog-record-id',
        })
        request.session = {'user_id': 7}

        response = views.publish_to_ckan(request)

        self.assertEqual(response.status_code, 200)
        ckan.create_dataset.assert_called_once()
        ckan.update_dataset.assert_not_called()
        metadata = ckan.create_dataset.call_args.args[0]
        self.assertEqual(metadata['notes'], 'Descripción del conjunto')
        extras = {extra['key']: extra['value'] for extra in metadata['extras']}
        self.assertEqual(json.loads(extras['theme']), ['Medio ambiente'])
        self.assertEqual(extras['temporal_start'], '2020')
        self.assertEqual(extras['temporal_end'], '2025')
        self.assertEqual(extras['spatial_text'], 'España')

    @patch('web.views.ckan.CkanClient')
    @patch('web.views.Dataset.objects.filter')
    @patch('web.views.Usuario.objects.filter')
    def test_publish_updates_ckan_only_for_an_existing_local_dataset(
        self,
        user_filter,
        dataset_filter,
        ckan_client_factory,
    ):
        user_filter.return_value.values_list.return_value.first.return_value = (
            'Pablo',
            'pablo@example.org',
        )
        ckan = ckan_client_factory.return_value
        ckan.update_dataset.return_value = {'result': {'id': 'existing-ckan-id'}}

        request = RequestFactory().post('/ckan/publish/', {
            'id_dataset': '17',
            'identificador': 'existing-ckan-id',
            'titulo': 'Dataset actualizado',
        })
        request.session = {'user_id': 7}

        response = views.publish_to_ckan(request)

        self.assertEqual(response.status_code, 200)
        ckan.update_dataset.assert_called_once()
        ckan.create_dataset.assert_not_called()
        dataset_filter.return_value.update.assert_called_once()

    @patch('web.views.ckan.CkanClient')
    def test_publish_rejects_unparseable_temporal_extent(self, ckan_client_factory):
        request = RequestFactory().post('/ckan/publish/', {
            'extension_temporal': 'primavera de 2020',
        })
        request.session = {'user_id': 7}

        response = views.publish_to_ckan(request)

        self.assertEqual(response.status_code, 400)
        self.assertIn(
            'La extensión temporal debe ser un rango',
            json.loads(response.content)['error'],
        )
        ckan_client_factory.assert_not_called()

    def test_builds_dcat_extras_from_form_fields(self):
        extras = {
            extra['key']: extra['value']
            for extra in views._build_ckan_dcat_extras({
                'dcat_type': 'dataset',
                'idioma': 'es',
                'tema': 'Medio ambiente, calidad del aire',
                'extension_temporal': '2015-01-01 / 2025-01-01',
                'extension_espacial': 'España',
                'issued': '2025-11-26',
                'modificado': '2025-11-27',
                'publisher_name': 'Agencia de datos',
            })
        }

        self.assertEqual(extras['dcat_type'], 'dataset')
        self.assertEqual(json.loads(extras['language']), ['es'])
        self.assertEqual(
            json.loads(extras['theme']),
            ['Medio ambiente', 'calidad del aire'],
        )
        self.assertEqual(extras['temporal_start'], '2015-01-01')
        self.assertEqual(extras['temporal_end'], '2025-01-01')
        self.assertEqual(extras['spatial_text'], 'España')
        self.assertEqual(extras['issued'], '2025-11-26')
        self.assertEqual(extras['modified'], '2025-11-27')
        self.assertEqual(extras['publisher_name'], 'Agencia de datos')

    def test_splits_year_only_temporal_range(self):
        extras = {
            extra['key']: extra['value']
            for extra in views._build_ckan_dcat_extras({
                'extension_temporal': '2020 - 2025',
            })
        }

        self.assertEqual(extras['temporal_start'], '2020')
        self.assertEqual(extras['temporal_end'], '2025')

    def test_normalizes_day_first_temporal_range(self):
        extras = {
            extra['key']: extra['value']
            for extra in views._build_ckan_dcat_extras({
                'extension_temporal': '01-01-2015 / 31-12-2025',
            })
        }

        self.assertEqual(extras['temporal_start'], '2015-01-01')
        self.assertEqual(extras['temporal_end'], '2025-12-31')

    def test_update_preserves_unmanaged_extras_and_replaces_dcat_fields(self):
        client = CkanClient.__new__(CkanClient)
        current_dataset = {
            'success': True,
            'result': {
                'id': 'dataset-id',
                'extras': [
                    {'key': 'theme', 'value': '["Old theme"]'},
                    {'key': 'language', 'value': '["en"]'},
                    {'key': 'custom_note', 'value': 'keep me'},
                ],
            },
        }
        with patch.object(
            client,
            '_post',
            side_effect=[current_dataset, {'success': True, 'result': {'id': 'dataset-id'}}],
        ) as post:
            client.update_dataset(
                'dataset-id',
                {
                    'title': 'Updated dataset',
                    'extras': [{'key': 'theme', 'value': '["New theme"]'}],
                },
            )

        updated_payload = post.call_args_list[1].kwargs['data']
        updated_extras = {extra['key']: extra['value'] for extra in updated_payload['extras']}
        self.assertEqual(updated_extras['theme'], '["New theme"]')
        self.assertNotIn('language', updated_extras)
        self.assertEqual(updated_extras['custom_note'], 'keep me')

    def test_external_download_resource_is_updated_instead_of_duplicated(self):
        client = CkanClient.__new__(CkanClient)
        current_dataset = {
            'success': True,
            'result': {
                'resources': [
                    {'id': 'resource-id', 'name': 'Descarga externa', 'url': 'https://old.example/data.csv'},
                ],
            },
        }
        with patch.object(
            client,
            '_post',
            side_effect=[current_dataset, {'success': True, 'result': {'id': 'resource-id'}}],
        ) as post:
            client.resource_upsert_url(
                'dataset-id',
                'https://data.example/data.csv',
                'CSV',
                'Datos del conjunto',
            )

        action, = post.call_args_list[1].args
        payload = post.call_args_list[1].kwargs['data']
        self.assertEqual(action, 'resource_update')
        self.assertEqual(payload['id'], 'resource-id')
        self.assertEqual(payload['url'], 'https://data.example/data.csv')
        self.assertEqual(payload['format'], 'CSV')
        self.assertEqual(payload['description'], 'Datos del conjunto')


class PropertyExtractionUrlTests(SimpleTestCase):
    @patch('web.views.inference._fetch_remote_metadata', return_value='null')
    def test_extract_properties_returns_remote_file_when_no_properties_detected(self, fetch_data):
        request = RequestFactory().post(
            '/api/extract-properties/',
            data=json.dumps({
                'files': [],
                'data_url': 'https://93.184.216.34/data',
                'format': 'JSON',
            }),
            content_type='application/json',
        )

        response = views.extract_properties_api(request)
        payload = json.loads(response.content)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(payload['properties'], [])
        self.assertEqual(
            views._decode_file_content(payload['source_file']['content']),
            'null',
        )
        fetch_data.assert_called_once_with('https://93.184.216.34/data')


class GenericMetadataInferenceTests(SimpleTestCase):
    @patch('web.views.genai.Client')
    @patch('web.views.Usuario.objects.get')
    def test_title_inference_uses_10000_character_content_limit(
        self, get_user, client_factory
    ):
        get_user.return_value.gemini_api_key = views._encrypt_gemini_api_key('test-api-key')
        client_factory.return_value.models.generate_content.return_value.text = 'Título'
        file_content = base64.b64encode(('X' * 10050).encode('ascii')).decode('ascii')
        request = RequestFactory().post(
            '/api/generate-title/',
            data=json.dumps({
                'files': [{
                    'name': 'datos.csv',
                    'type': 'text/csv',
                    'content': f'data:text/csv;base64,{file_content}',
                }],
                'custom_prompt': '{file_content}',
            }),
            content_type='application/json',
        )
        request.session = {'user_id': 7}

        response = views.generate_title_with_ai(request)
        prompt = client_factory.return_value.models.generate_content.call_args.kwargs['contents']

        self.assertEqual(response.status_code, 200)
        self.assertIn('X' * 10000, prompt)
        self.assertNotIn('X' * 10001, prompt)

    @patch('web.views.genai.Client')
    @patch('web.views.Usuario.objects.get')
    def test_metadata_inference_falls_back_when_model_quota_is_exhausted(
        self, get_user, client_factory
    ):
        get_user.return_value.gemini_api_key = views._encrypt_gemini_api_key('test-api-key')
        client = client_factory.return_value
        client.models.generate_content.side_effect = [
            ClientError(429, {
                'error': {
                    'status': 'RESOURCE_EXHAUSTED',
                    'message': 'quota exhausted',
                },
            }),
            MagicMock(text='Resultado'),
        ]
        file_content = base64.b64encode(b'{"value":1}').decode('ascii')
        request = RequestFactory().post(
            '/api/generate-metadata/',
            data=json.dumps({
                'files': [{
                    'name': 'datos.json',
                    'type': 'application/json',
                    'content': f'data:application/json;base64,{file_content}',
                }],
                'field_id': 'titulo',
                'ai_model': 'gemini-3.5-flash-lite',
            }),
            content_type='application/json',
        )
        request.session = {'user_id': 7}

        response = views.generate_metadata_with_ai(request)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            json.loads(response.content)['model_used'],
            'gemini-3.1-flash-lite',
        )
        self.assertEqual(
            [
                call.kwargs['model']
                for call in client.models.generate_content.call_args_list
            ],
            ['gemini-3.5-flash-lite', 'gemini-3.1-flash-lite'],
        )

    @patch('web.views.genai.Client')
    @patch('web.views.Usuario.objects.get')
    def test_metadata_inference_does_not_fallback_for_non_quota_errors(
        self, get_user, client_factory
    ):
        get_user.return_value.gemini_api_key = views._encrypt_gemini_api_key('test-api-key')
        client = client_factory.return_value
        client.models.generate_content.side_effect = ClientError(403, {
            'error': {'status': 'PERMISSION_DENIED', 'message': 'invalid key'},
        })
        file_content = base64.b64encode(b'{"value":1}').decode('ascii')
        request = RequestFactory().post(
            '/api/generate-metadata/',
            data=json.dumps({
                'files': [{
                    'name': 'datos.json',
                    'type': 'application/json',
                    'content': f'data:application/json;base64,{file_content}',
                }],
                'field_id': 'titulo',
            }),
            content_type='application/json',
        )
        request.session = {'user_id': 7}

        response = views.generate_metadata_with_ai(request)

        self.assertEqual(response.status_code, 500)
        client.models.generate_content.assert_called_once()

    @patch('web.views.genai.Client')
    @patch('web.views.Usuario.objects.get')
    def test_metadata_inference_reports_quota_error_when_all_models_are_exhausted(
        self, get_user, client_factory
    ):
        get_user.return_value.gemini_api_key = views._encrypt_gemini_api_key('test-api-key')
        client = client_factory.return_value
        client.models.generate_content.side_effect = [
            ClientError(429, {'error': {'status': 'RESOURCE_EXHAUSTED'}})
            for _ in range(4)
        ]
        file_content = base64.b64encode(b'{"value":1}').decode('ascii')
        request = RequestFactory().post(
            '/api/generate-metadata/',
            data=json.dumps({
                'files': [{
                    'name': 'datos.json',
                    'type': 'application/json',
                    'content': f'data:application/json;base64,{file_content}',
                }],
                'field_id': 'titulo',
                'ai_model': 'gemini-3.5-flash-lite',
            }),
            content_type='application/json',
        )
        request.session = {'user_id': 7}

        response = views.generate_metadata_with_ai(request)

        self.assertEqual(response.status_code, 429)
        self.assertEqual(client.models.generate_content.call_count, 4)

    @patch('web.views.genai.Client')
    @patch('web.views.Usuario.objects.get')
    def test_metadata_inference_distributes_10000_character_budget_across_files(
        self, get_user, client_factory
    ):
        get_user.return_value.gemini_api_key = views._encrypt_gemini_api_key('test-api-key')
        client_factory.return_value.models.generate_content.return_value.text = 'Resultado'
        files = [
            {
                'name': 'primero.csv',
                'content': 'data:text/csv;base64,'
                + base64.b64encode(('A' * 7000).encode('ascii')).decode('ascii'),
            },
            {
                'name': 'segundo.csv',
                'content': 'data:text/csv;base64,'
                + base64.b64encode(('B' * 7000).encode('ascii')).decode('ascii'),
            },
        ]
        request = RequestFactory().post(
            '/api/generate-metadata/',
            data=json.dumps({
                'files': files,
                'field_id': 'titulo',
                'custom_prompt': '{file_content}',
            }),
            content_type='application/json',
        )
        request.session = {'user_id': 7}

        response = views.generate_metadata_with_ai(request)
        prompt = client_factory.return_value.models.generate_content.call_args.kwargs['contents']

        self.assertEqual(response.status_code, 200)
        self.assertIn('Archivo 1:', prompt)
        self.assertIn('Archivo 2:', prompt)
        self.assertIn('A' * 5000, prompt)
        self.assertIn('B' * 5000, prompt)
        self.assertNotIn('A' * 5001, prompt)
        self.assertNotIn('B' * 5001, prompt)

    @patch('web.views.genai.Client')
    @patch('web.views.Usuario.objects.get')
    def test_default_metadata_prompts_preserve_spanish_accents(self, get_user, client_factory):
        get_user.return_value.gemini_api_key = views._encrypt_gemini_api_key('test-api-key')
        client_factory.return_value.models.generate_content.return_value.text = 'Resultado'
        file_content = base64.b64encode('España'.encode('utf-8')).decode('ascii')

        for field_id in (
            'titulo',
            'descripcion',
            'tema',
            'palabras_clave',
            'extension_temporal',
            'extension_espacial',
        ):
            request = RequestFactory().post(
                '/api/generate-metadata/',
                data=json.dumps({
                    'files': [{
                        'name': 'datos.json',
                        'type': 'application/json',
                        'content': f'data:application/json;base64,{file_content}',
                    }],
                    'field_id': field_id,
                }),
                content_type='application/json',
            )
            request.session = {'user_id': 7}

            response = views.generate_metadata_with_ai(request)
            prompt = client_factory.return_value.models.generate_content.call_args.kwargs['contents']

            self.assertEqual(response.status_code, 200)
            self.assertNotIn('Ã', prompt)
            if field_id == 'extension_espacial':
                self.assertIn('España', prompt)
            if field_id == 'descripcion':
                self.assertIn('descripción', prompt)

    @patch('web.views.genai.Client')
    @patch('web.views.Usuario.objects.get')
    @patch('web.views.os.getenv')
    def test_generic_prompt_is_used_without_detected_properties(
        self, getenv_mock, get_user, client_factory
    ):
        get_user.return_value.gemini_api_key = views._encrypt_gemini_api_key('test-api-key')
        response_mock = MagicMock()
        response_mock.text = 'No disponible'
        client_factory.return_value.models.generate_content.return_value = response_mock
        sample = 'X' * 10500
        file_content = base64.b64encode(sample.encode('utf-8')).decode('ascii')
        request = RequestFactory().post(
            '/api/generate-metadata/',
            data=json.dumps({
                'files': [{
                    'name': 'datos.json',
                    'type': 'application/json',
                    'content': f'data:application/json;base64,{file_content}',
                }],
                'field_id': 'titulo',
                'ai_model': 'gemini-3.1-flash-lite',
                'custom_prompt': '{file_content}',
                'selectedProperties': {},
                'infer_without_properties': True,
            }),
            content_type='application/json',
        )
        request.session = {'user_id': 7}

        response = views.generate_metadata_with_ai(request)
        prompt = client_factory.return_value.models.generate_content.call_args.kwargs['contents']

        self.assertEqual(response.status_code, 200)
        self.assertIn('No se detectaron propiedades', prompt)
        self.assertIn('sin asumir nombres de columnas', prompt)
        self.assertIn('X' * 10000, prompt)
        self.assertNotIn('X' * 10001, prompt)
        client_factory.assert_called_once_with(api_key='test-api-key')
        self.assertEqual(
            client_factory.return_value.models.generate_content.call_args.kwargs['model'],
            'gemini-3.1-flash-lite',
        )
        getenv_mock.assert_not_called()


class GeminiApiKeyTests(SimpleTestCase):
    def test_api_key_is_encrypted_and_can_be_decrypted(self):
        encrypted = views._encrypt_gemini_api_key('test-api-key')

        self.assertNotEqual(encrypted, 'test-api-key')
        self.assertEqual(views._decrypt_gemini_api_key(encrypted), 'test-api-key')

    @patch('web.views.Usuario.objects.get')
    def test_profile_saves_gemini_key_encrypted(self, get_user):
        usuario = get_user.return_value
        usuario.gemini_api_key = None
        request = RequestFactory().post('/perfil/', {
            'nombre': 'Pablo',
            'token_ckan': '',
            'gemini_api_key': 'test-api-key',
        })
        request.session = {'user_id': 7}

        response = views.perfil_usuario(request)

        self.assertEqual(response.status_code, 302)
        usuario.save.assert_called_once_with(
            update_fields=['nombre', 'token_ckan', 'gemini_api_key'],
        )
        self.assertNotEqual(usuario.gemini_api_key, 'test-api-key')
        self.assertEqual(
            views._decrypt_gemini_api_key(usuario.gemini_api_key),
            'test-api-key',
        )

    @patch('web.views.Usuario.objects.get')
    def test_profile_preserves_or_removes_saved_gemini_key(self, get_user):
        stored_key = views._encrypt_gemini_api_key('existing-key')
        usuario = get_user.return_value
        usuario.gemini_api_key = stored_key

        scenarios = (
            ({}, stored_key),
            ({'eliminar_clave_gemini': 'on', 'gemini_api_key': 'existing-key'}, None),
        )
        for extra_fields, expected_key in scenarios:
            request = RequestFactory().post(
                '/perfil/',
                {'nombre': 'Pablo', 'token_ckan': '', **extra_fields},
            )
            request.session = {'user_id': 7}

            response = views.perfil_usuario(request)

            self.assertEqual(response.status_code, 302)
            self.assertEqual(usuario.gemini_api_key, expected_key)
            usuario.save.assert_called_once()
            usuario.save.reset_mock()

    @patch('web.views.Usuario.objects.get')
    def test_profile_renders_saved_key_in_password_field(self, get_user):
        stored_key = views._encrypt_gemini_api_key('existing-key')
        get_user.return_value.gemini_api_key = stored_key
        request = RequestFactory().get('/perfil/')
        request.session = {'user_id': 7}

        response = views.perfil_usuario(request)

        self.assertEqual(response.status_code, 200)
        self.assertNotIn(stored_key.encode('ascii'), response.content)
        self.assertContains(response, 'type="password" id="gemini_api_key"')
        self.assertContains(response, 'value="existing-key"')
        self.assertContains(response, 'Mostrar clave guardada')

    @patch('web.views.Usuario.objects.get')
    def test_reveal_saved_key_requires_a_session(self, get_user):
        request = RequestFactory().get('/api/profile/gemini-key/')
        request.session = {}

        response = views.reveal_gemini_api_key(request)

        self.assertEqual(response.status_code, 401)
        get_user.assert_not_called()

    @patch('web.views.Usuario.objects.get')
    def test_reveal_saved_key_returns_no_store_response_for_owner(self, get_user):
        get_user.return_value.gemini_api_key = views._encrypt_gemini_api_key('existing-key')
        request = RequestFactory().get('/api/profile/gemini-key/')
        request.session = {'user_id': 7}

        response = views.reveal_gemini_api_key(request)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(json.loads(response.content)['api_key'], 'existing-key')
        self.assertEqual(response['Cache-Control'], 'private, no-store')

    @patch('web.views.genai.Client')
    @patch('web.views.Usuario.objects.get')
    def test_title_generation_uses_the_profile_key(self, get_user, client_factory):
        get_user.return_value.gemini_api_key = views._encrypt_gemini_api_key('profile-key')
        response_mock = MagicMock()
        response_mock.text = 'Datos de ejemplo'
        client_factory.return_value.models.generate_content.return_value = response_mock
        first_file = base64.b64encode(b'{"value":1}').decode('ascii')
        second_file = base64.b64encode(b'{"second":2}').decode('ascii')
        request = RequestFactory().post(
            '/api/generate-title/',
            data=json.dumps({
                'files': [
                    {
                        'name': 'datos.json',
                        'type': 'application/json',
                        'content': f'data:application/json;base64,{first_file}',
                    },
                    {
                        'name': 'mas-datos.json',
                        'type': 'application/json',
                        'content': f'data:application/json;base64,{second_file}',
                    },
                ],
                'ai_model': 'gemini-3.5-flash-lite',
            }),
            content_type='application/json',
        )
        request.session = {'user_id': 7}

        response = views.generate_title_with_ai(request)

        self.assertEqual(response.status_code, 200)
        client_factory.assert_called_once_with(api_key='profile-key')
        self.assertEqual(
            client_factory.return_value.models.generate_content.call_args.kwargs['model'],
            'gemini-3.5-flash-lite',
        )
        self.assertIn(
            'no debe superar los 100 caracteres',
            client_factory.return_value.models.generate_content.call_args.kwargs['contents'],
        )
        self.assertIn(
            'Archivo 2:\n{"second":2}',
            client_factory.return_value.models.generate_content.call_args.kwargs['contents'],
        )

    @patch('web.views.genai.Client')
    @patch('web.views.Usuario.objects.get')
    def test_metadata_inference_requires_a_profile_key(self, get_user, client_factory):
        get_user.return_value.gemini_api_key = None
        file_content = base64.b64encode(b'{"value":1}').decode('ascii')
        request = RequestFactory().post(
            '/api/generate-metadata/',
            data=json.dumps({
                'files': [{
                    'name': 'datos.json',
                    'type': 'application/json',
                    'content': f'data:application/json;base64,{file_content}',
                }],
                'field_id': 'titulo',
            }),
            content_type='application/json',
        )
        request.session = {'user_id': 7}

        response = views.generate_metadata_with_ai(request)

        self.assertEqual(response.status_code, 400)
        self.assertIn('clave API de Gemini en tu perfil', response.content.decode())
        client_factory.assert_not_called()


class GeminiModelSelectionTests(SimpleTestCase):
    @patch('web.views.genai.Client')
    @patch('web.views.Usuario.objects.get')
    def test_existing_gemini_models_remain_available(self, get_user, client_factory):
        get_user.return_value.gemini_api_key = views._encrypt_gemini_api_key('test-api-key')
        client = client_factory.return_value
        client.models.generate_content.return_value.text = 'Resultado'
        file_content = base64.b64encode(b'{"value":1}').decode('ascii')

        for model in ('gemini-2.5-flash-lite', 'gemini-2.5-flash'):
            request = RequestFactory().post(
                '/api/generate-metadata/',
                data=json.dumps({
                    'files': [{
                        'name': 'datos.json',
                        'type': 'application/json',
                        'content': f'data:application/json;base64,{file_content}',
                    }],
                    'field_id': 'titulo',
                    'ai_model': model,
                }),
                content_type='application/json',
            )
            request.session = {'user_id': 7}

            response = views.generate_metadata_with_ai(request)

            self.assertEqual(response.status_code, 200)
            self.assertEqual(
                client.models.generate_content.call_args.kwargs['model'],
                model,
            )
            self.assertIn(
                'no debe superar los 100 caracteres',
                client.models.generate_content.call_args.kwargs['contents'],
            )

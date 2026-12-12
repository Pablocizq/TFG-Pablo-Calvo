import base64
import json
from unittest.mock import Mock, patch

from django.test import RequestFactory, SimpleTestCase

from pruebas.aceptacion.features.environment import (
    _prompt_for_ckan_configuration,
    _resolve_ckan_organization,
)
from web import views
from web.parsers.property_extraction_strategy import (
    CSVExtractionStrategy,
    JSONExtractionStrategy,
    RDFTurtleExtractionStrategy,
    RDFXMLExtractionStrategy,
    PropertyInfo,
)
from web.parsers.metadata_extraction import MetadataParseError, extract_metadata_fields


class SupportedFormatTests(SimpleTestCase):
    def test_csv_extracts_text_dates_and_coordinates(self):
        content = (
            'place,observed_at,coordinates,notes\n'
            'Zaragoza,2025-01-03,"41.65,-0.89",Water quality sample\n'
        )

        properties = {
            prop.name: prop.data_type
            for prop in CSVExtractionStrategy().extract_properties(content)
        }

        self.assertEqual(properties['place'], PropertyInfo.DATA_TYPE_TEXT)
        self.assertEqual(properties['observed_at'], PropertyInfo.DATA_TYPE_DATE)
        self.assertEqual(properties['coordinates'], PropertyInfo.DATA_TYPE_COORDINATES)
        self.assertEqual(properties['notes'], PropertyInfo.DATA_TYPE_TEXT)

    def test_json_and_rdf_formats_extract_property_names(self):
        json_properties = JSONExtractionStrategy().extract_properties(
            '{"observation_date":"2025-01-03","place_name":"Zaragoza"}'
        )
        turtle_properties = RDFTurtleExtractionStrategy().extract_properties(
            '@prefix dct: <http://purl.org/dc/terms/> .\n'
            '@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .\n'
            '<urn:dataset:1> dct:title "Water observations" ; '
            'dct:issued "2025-01-03"^^xsd:date .\n'
        )
        rdf_properties = RDFXMLExtractionStrategy().extract_properties(
            '<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#" '
            'xmlns:dct="http://purl.org/dc/terms/">'
            '<rdf:Description rdf:about="urn:dataset:1">'
            '<dct:title>Water observations</dct:title>'
            '<dct:issued>2025-01-03</dct:issued>'
            '</rdf:Description></rdf:RDF>'
        )

        self.assertIn('observation date', [prop.name for prop in json_properties])
        self.assertIn('title', [prop.name for prop in turtle_properties])
        self.assertIn('issued', [prop.name for prop in rdf_properties])


class BasicParserTests(SimpleTestCase):
    def test_json_detects_native_boolean_and_numeric_values(self):
        properties = {
            prop.name: prop.data_type
            for prop in JSONExtractionStrategy().extract_properties(
                '{"active":true,"population":42}'
            )
        }

        self.assertEqual(properties['active'], PropertyInfo.DATA_TYPE_BOOLEAN)
        self.assertEqual(properties['population'], PropertyInfo.DATA_TYPE_NUMERIC)


class MetadataExtractionTests(SimpleTestCase):
    def test_json_ld_maps_fields_and_prefers_spanish_values(self):
        fields = extract_metadata_fields(json.dumps({
            '@graph': [{
                '@type': 'dcat:Dataset',
                'dct:title': [
                    {'@value': 'Open data', '@language': 'en'},
                    {'@value': 'Datos abiertos', '@language': 'es'},
                ],
                'dct:description': {'@value': 'Descripción', '@language': 'es'},
                'dcat:keyword': ['agua', {'@value': 'río'}],
                'dct:publisher': {'foaf:name': 'Agencia de datos'},
                'dct:temporal': {
                    'dcat:startDate': '2020-01-01',
                    'dcat:endDate': '2024-12-31',
                },
                'dct:spatial': {'skos:prefLabel': 'España'},
                'dcat:distribution': [{
                    'dcat:downloadURL': {'@id': 'https://data.example/dataset.csv'},
                    'dct:format': 'CSV',
                    'dct:description': 'Descarga principal',
                }],
            }],
        }))

        self.assertEqual(fields['dcat_type'], 'Dataset')
        self.assertEqual(fields['titulo'], 'Datos abiertos')
        self.assertEqual(fields['descripcion'], 'Descripción')
        self.assertEqual(fields['palabras_clave'], 'agua, río')
        self.assertEqual(fields['publisher_name'], 'Agencia de datos')
        self.assertEqual(fields['extension_temporal'], '2020-01-01 / 2024-12-31')
        self.assertEqual(fields['extension_espacial'], 'España')
        self.assertEqual(fields['url_descarga'], 'https://data.example/dataset.csv')
        self.assertEqual(fields['formato'], 'CSV')
        self.assertEqual(fields['descripcion_distribucion'], 'Descarga principal')

    def test_turtle_maps_dataset_and_nested_dcat_distribution(self):
        fields = extract_metadata_fields(
            '@prefix dcat: <http://www.w3.org/ns/dcat#> .\n'
            '@prefix dct: <http://purl.org/dc/terms/> .\n'
            '@prefix foaf: <http://xmlns.com/foaf/0.1/> .\n'
            '@prefix skos: <http://www.w3.org/2004/02/skos/core#> .\n'
            '@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .\n'
            '<https://data.example/catalog/1> a dcat:Dataset ;\n'
            '    dct:identifier "dataset-1" ;\n'
            '    dct:title "Open data"@en, "Datos abiertos"@es ;\n'
            '    dcat:keyword "agua", "río" ;\n'
            '    dct:publisher [ foaf:name "Agencia de datos" ] ;\n'
            '    dct:temporal [ dcat:startDate "2020-01-01"^^xsd:date ; '
            'dcat:endDate "2024-12-31"^^xsd:date ] ;\n'
            '    dct:spatial [ skos:prefLabel "España"@es ] ;\n'
            '    dcat:distribution [ dcat:downloadURL '
            '<https://data.example/dataset.csv> ; dct:format "CSV" ; '
            'dct:description "Descarga principal" ] .\n'
        )

        self.assertNotIn('identificador', fields)
        self.assertEqual(fields['titulo'], 'Datos abiertos')
        self.assertEqual(fields['palabras_clave'], 'agua, río')
        self.assertEqual(fields['publisher_name'], 'Agencia de datos')
        self.assertEqual(fields['extension_temporal'], '2020-01-01 / 2024-12-31')
        self.assertEqual(fields['extension_espacial'], 'España')
        self.assertEqual(fields['url_descarga'], 'https://data.example/dataset.csv')
        self.assertEqual(fields['formato'], 'CSV')
        self.assertEqual(fields['descripcion_distribucion'], 'Descarga principal')

    def test_rdfxml_maps_namespaced_fields_and_nested_resources(self):
        fields = extract_metadata_fields(
            '<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#" '
            'xmlns:dcat="http://www.w3.org/ns/dcat#" '
            'xmlns:dct="http://purl.org/dc/terms/" '
            'xmlns:foaf="http://xmlns.com/foaf/0.1/">'
            '<rdf:Description rdf:about="https://data.example/catalog/1">'
            '<rdf:type rdf:resource="http://www.w3.org/ns/dcat#Dataset"/>'
            '<dct:identifier>dataset-1</dct:identifier>'
            '<dct:title xml:lang="en">Open data</dct:title>'
            '<dct:title xml:lang="es">Datos abiertos</dct:title>'
            '<dct:publisher rdf:parseType="Resource">'
            '<foaf:name>Agencia de datos</foaf:name>'
            '</dct:publisher>'
            '<dcat:distribution rdf:parseType="Resource">'
            '<dcat:downloadURL rdf:resource="https://data.example/dataset.csv"/>'
            '<dct:format>CSV</dct:format>'
            '</dcat:distribution>'
            '</rdf:Description></rdf:RDF>'
        )

        self.assertNotIn('identificador', fields)
        self.assertEqual(fields['titulo'], 'Datos abiertos')
        self.assertEqual(fields['publisher_name'], 'Agencia de datos')
        self.assertEqual(fields['url_descarga'], 'https://data.example/dataset.csv')
        self.assertEqual(fields['formato'], 'CSV')

    def test_generic_xml_uses_local_element_names(self):
        fields = extract_metadata_fields(
            '<metadata xmlns:dc="https://example.org/metadata/">'
            '<dc:title>Datos abiertos</dc:title>'
            '<dc:description>Descripción</dc:description>'
            '</metadata>'
        )

        self.assertEqual(fields['titulo'], 'Datos abiertos')
        self.assertEqual(fields['descripcion'], 'Descripción')

    def test_csv_maps_metadata_headers(self):
        fields = extract_metadata_fields(
            'title;description;keywords;download_url\n'
            '"Datos";"Descripción";"agua, río";https://data.example/data.csv\n'
        )

        self.assertEqual(fields['titulo'], 'Datos')
        self.assertEqual(fields['descripcion'], 'Descripción')
        self.assertEqual(fields['palabras_clave'], 'agua, río')
        self.assertEqual(fields['url_descarga'], 'https://data.example/data.csv')

    def test_invalid_turtle_reports_a_parse_error(self):
        with self.assertRaises(MetadataParseError):
            extract_metadata_fields(
                '@prefix ex: <https://example.org/> .\n'
                '<urn:dataset:1> ex:title "Unclosed literal .'
            )


class ParserUnitTests(SimpleTestCase):
    def test_json_formats_property_names(self):
        properties = JSONExtractionStrategy().extract_properties(
            '{"place_name":"Zaragoza","start-date":"2025-01-03"}'
        )

        self.assertEqual(
            [prop.name for prop in properties],
            ['place name', 'start date'],
        )

    def test_json_detects_coordinates_and_non_iso_dates(self):
        properties = {
            prop.name: prop.data_type
            for prop in JSONExtractionStrategy().extract_properties(
                '{"location":"41.65, -0.89","observed_at":"30/11/2026"}'
            )
        }

        self.assertEqual(properties['location'], PropertyInfo.DATA_TYPE_COORDINATES)
        self.assertEqual(properties['observed at'], PropertyInfo.DATA_TYPE_DATE)

    def test_csv_extracts_properties_with_semicolon_delimiter(self):
        properties = {
            prop.name: prop.data_type
            for prop in CSVExtractionStrategy().extract_properties(
                'place;population\nZaragoza;42\n'
            )
        }

        self.assertEqual(properties['place'], PropertyInfo.DATA_TYPE_TEXT)
        self.assertEqual(properties['population'], PropertyInfo.DATA_TYPE_NUMERIC)

    def test_csv_infers_types_from_multiple_rows_and_ignores_bom_and_empty_values(self):
        properties = {
            prop.name: prop.data_type
            for prop in CSVExtractionStrategy().extract_properties(
                '\ufeffscore;population;observed_at;coordinates;amount\n'
                '1;;2025-01-03;"41.65,-0.89";42\n'
                '2;42;2025-01-04;"42.10,-1.20";unknown\n'
                '3;7;;"43.00,-2.00";\n'
            )
        }

        self.assertEqual(properties['score'], PropertyInfo.DATA_TYPE_NUMERIC)
        self.assertEqual(properties['population'], PropertyInfo.DATA_TYPE_NUMERIC)
        self.assertEqual(properties['observed_at'], PropertyInfo.DATA_TYPE_DATE)
        self.assertEqual(properties['coordinates'], PropertyInfo.DATA_TYPE_COORDINATES)
        self.assertEqual(properties['amount'], PropertyInfo.DATA_TYPE_TEXT)

    def test_json_infers_types_across_records_and_recognizes_coordinate_arrays(self):
        properties = {
            prop.name: prop.data_type
            for prop in JSONExtractionStrategy().extract_properties(
                json.dumps([
                    {'location': [41.65, -0.89], 'population': None, 'active': True},
                    {'location': [42.10, -1.20], 'population': 42, 'active': False},
                    {'location': [43.00, -2.00], 'population': 'unknown', 'active': None},
                ])
            )
        }

        self.assertEqual(properties['location'], PropertyInfo.DATA_TYPE_COORDINATES)
        self.assertEqual(properties['population'], PropertyInfo.DATA_TYPE_TEXT)
        self.assertEqual(properties['active'], PropertyInfo.DATA_TYPE_BOOLEAN)

    def test_turtle_detects_boolean_and_numeric_literals(self):
        properties = {
            prop.name: prop.data_type
            for prop in RDFTurtleExtractionStrategy().extract_properties(
                '@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .\n'
                '@prefix ex: <https://example.org/vocab#> .\n'
                '<urn:dataset:1> ex:active "true"^^xsd:boolean ; '
                'ex:population "42"^^xsd:integer .\n'
            )
        }

        self.assertEqual(properties['active'], PropertyInfo.DATA_TYPE_BOOLEAN)
        self.assertEqual(properties['population'], PropertyInfo.DATA_TYPE_NUMERIC)

    def test_turtle_handles_repeated_values_escaped_literals_and_typed_values(self):
        properties = {
            prop.name: prop.data_type
            for prop in RDFTurtleExtractionStrategy().extract_properties(
                '@prefix ex: <https://example.org/vocab#> .\n'
                '@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .\n'
                '<urn:dataset:1>\n'
                '    ex:display_name "Water; \\"quality\\" observations"@en ;\n'
                '    ex:score "42"^^xsd:integer ;\n'
                '    ex:score "unknown" ;\n'
                '    ex:active "true"^^xsd:boolean ;\n'
                '    ex:issued "2025-01-03"^^xsd:date ;\n'
                '    ex:geometry "POINT(1 2)"^^<http://www.opengis.net/ont/geosparql#wktLiteral> .\n'
            )
        }

        self.assertEqual(properties['display name'], PropertyInfo.DATA_TYPE_TEXT)
        self.assertEqual(properties['score'], PropertyInfo.DATA_TYPE_TEXT)
        self.assertEqual(properties['active'], PropertyInfo.DATA_TYPE_BOOLEAN)
        self.assertEqual(properties['issued'], PropertyInfo.DATA_TYPE_DATE)
        self.assertEqual(properties['geometry'], PropertyInfo.DATA_TYPE_COORDINATES)

    def test_rdfxml_handles_namespaces_resources_and_datatypes(self):
        properties = {
            prop.name: prop.data_type
            for prop in RDFXMLExtractionStrategy().extract_properties(
                '<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#" '
                'xmlns:catalog="https://example.org/catalog/" '
                'xmlns:xsd="http://www.w3.org/2001/XMLSchema#">'
                '<rdf:Description rdf:about="urn:dataset:1">'
                '<catalog:population_count rdf:datatype="http://www.w3.org/2001/XMLSchema#integer">'
                '42</catalog:population_count>'
                '<catalog:population_count>unknown</catalog:population_count>'
                '<catalog:issued rdf:datatype="http://www.w3.org/2001/XMLSchema#date">'
                '2025-01-03</catalog:issued>'
                '<catalog:download_url rdf:resource="https://example.org/data.csv"/>'
                '<catalog:publisher rdf:parseType="Resource">'
                '<catalog:publisher_name>Example Agency</catalog:publisher_name>'
                '</catalog:publisher>'
                '</rdf:Description></rdf:RDF>'
            )
        }

        self.assertEqual(properties['population count'], PropertyInfo.DATA_TYPE_TEXT)
        self.assertEqual(properties['issued'], PropertyInfo.DATA_TYPE_DATE)
        self.assertEqual(properties['download url'], PropertyInfo.DATA_TYPE_TEXT)
        self.assertEqual(properties['publisher name'], PropertyInfo.DATA_TYPE_TEXT)


class AuthenticationBoundaryTests(SimpleTestCase):
    def setUp(self):
        self.factory = RequestFactory()

    def test_ckan_turtle_endpoint_rejects_anonymous_requests(self):
        request = self.factory.get('/dataset/1/dcat.ttl/')
        request.session = {}

        response = views.descargar_dcat_ckan(request, '1')

        self.assertEqual(response.status_code, 401)

    def test_ai_endpoint_rejects_anonymous_requests(self):
        request = self.factory.post(
            '/api/generate-metadata/',
            data=json.dumps({
                'files': [{
                    'name': 'sample.csv',
                    'content': 'data:text/csv;base64,' + base64.b64encode(b'a\nb').decode('ascii'),
                }],
                'field_id': 'titulo',
                'ai_model': next(iter(views.ALLOWED_AI_MODELS)),
            }),
            content_type='application/json',
        )
        request.session = {}

        response = views.generate_metadata_with_ai(request)

        self.assertEqual(response.status_code, 401)


class CkanAcceptanceSetupTests(SimpleTestCase):
    @patch('pruebas.aceptacion.features.environment._resolve_ckan_organization')
    def test_prompts_for_token_and_organization_url(self, resolve_organization):
        stdin = Mock()
        stdin.isatty.return_value = True
        stdin.readline.side_effect = [
            'test-token\n',
            'https://localhost:8443/organization/test-organization\n',
        ]
        resolve_organization.return_value = ('https://localhost:8443', 'organization-uuid')
        context = Mock()
        stdout = Mock()

        with (
            patch('pruebas.aceptacion.features.environment.sys.__stdin__', stdin),
            patch('pruebas.aceptacion.features.environment.sys.__stdout__', stdout),
        ):
            _prompt_for_ckan_configuration(context)

        resolve_organization.assert_called_once_with(
            'test-token',
            'https://localhost:8443/organization/test-organization',
        )
        self.assertIn(
            'Token de la API de CKAN: ',
            [call.args[0] for call in stdout.write.call_args_list],
        )
        self.assertIn(
            'URL de la organización en CKAN: ',
            [call.args[0] for call in stdout.write.call_args_list],
        )
        self.assertEqual(context.ckan_api_token, 'test-token')
        self.assertEqual(context.ckan_base_url, 'https://localhost:8443')
        self.assertEqual(context.ckan_org_id, 'organization-uuid')

    @patch('pruebas.aceptacion.features.environment.requests.post')
    def test_resolves_organization_id_from_local_organization_url(self, post):
        response = Mock()
        response.json.return_value = {
            'success': True,
            'result': {'id': 'organization-uuid'},
        }
        post.return_value = response

        base_url, organization_id = _resolve_ckan_organization(
            'test-token',
            'https://localhost:8443/organization/test-organization/',
        )

        self.assertEqual(base_url, 'https://localhost:8443')
        self.assertEqual(organization_id, 'organization-uuid')
        post.assert_called_once_with(
            'https://localhost:8443/api/3/action/organization_show',
            json={'id': 'test-organization'},
            headers={'Authorization': 'test-token'},
            verify=False,
            timeout=20,
        )

    @patch('pruebas.aceptacion.features.environment.requests.post')
    def test_rejects_non_local_organization_urls(self, post):
        with self.assertRaisesRegex(ValueError, 'instancia local'):
            _resolve_ckan_organization(
                'test-token',
                'https://example.com/organization/test-organization',
            )

        post.assert_not_called()

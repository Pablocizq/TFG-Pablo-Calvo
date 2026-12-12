import json
import tempfile
from pathlib import Path
from zipfile import ZipFile

from django.test import SimpleTestCase

from pruebas.generar_inventario import build_workbook
from web import views
from web.parsers.property_extraction_strategy import (
    CSVExtractionStrategy,
    RDFXMLExtractionStrategy,
    PropertyInfo,
)


ROOT = Path(__file__).resolve().parents[1]
SAMPLES = ROOT / 'datos' / 'muestras'


class RepresentativeDatasetTests(SimpleTestCase):
    def test_epicollect_csv_sample_exposes_text_date_and_coordinates(self):
        sample = (SAMPLES / 'epicollect_turtles.csv').read_text(encoding='utf-8')
        properties = {
            prop.name: prop.data_type
            for prop in CSVExtractionStrategy().extract_properties(sample)
        }

        self.assertEqual(properties['observation_date'], PropertyInfo.DATA_TYPE_DATE)
        self.assertEqual(properties['coordinates'], PropertyInfo.DATA_TYPE_COORDINATES)
        self.assertEqual(properties['notes'], PropertyInfo.DATA_TYPE_TEXT)

    def test_odeco_rdfxml_sample_contains_catalogue_metadata(self):
        sample = (SAMPLES / 'odeco_especies.rdf').read_text(encoding='utf-8')
        names = {
            prop.name
            for prop in RDFXMLExtractionStrategy().extract_properties(sample)
        }

        self.assertIn('title', names)
        self.assertIn('description', names)
        self.assertIn('issued', names)

    def test_hot_archives_contain_geographic_formats_not_supported_for_extraction(self):
        expected_members = {
            'hot_financial_services_kml.zip': '.kml',
            'hot_financial_services_shp.zip': '.shp',
        }
        for filename, extension in expected_members.items():
            with ZipFile(SAMPLES / filename) as archive:
                self.assertTrue(
                    any(member.lower().endswith(extension) for member in archive.namelist()),
                    msg=f'{filename} no contiene un archivo {extension}',
                )

        self.assertNotIn('KML', views.DATASET_FILE_FORMATS)
        self.assertNotIn('SHP', views.DATASET_FILE_FORMATS)

    def test_inventory_workbook_has_requested_fields_and_three_datasets(self):
        manifest_path = ROOT / 'datos' / 'inventario.json'
        manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
        with tempfile.TemporaryDirectory() as temporary_directory:
            output_path = Path(temporary_directory) / 'inventario-test.xlsx'
            build_workbook(manifest_path, output_path)

            from openpyxl import load_workbook

            workbook = load_workbook(output_path, read_only=True)
            sheet = workbook['Conjuntos de prueba']
            self.assertEqual(next(sheet.values), tuple(manifest['columns']))
            self.assertEqual(sheet.max_row, len(manifest['datasets']) + 1)
            workbook.close()

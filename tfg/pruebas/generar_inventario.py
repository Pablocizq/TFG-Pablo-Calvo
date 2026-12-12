import json
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter


ROOT = Path(__file__).resolve().parent
MANIFEST_PATH = ROOT / 'datos' / 'inventario.json'
OUTPUT_PATH = ROOT / 'datos' / 'inventario_conjuntos.xlsx'


def build_workbook(manifest_path=MANIFEST_PATH, output_path=OUTPUT_PATH):
    manifest = json.loads(Path(manifest_path).read_text(encoding='utf-8'))
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = 'Conjuntos de prueba'

    headers = manifest['columns']
    sheet.append(headers)
    for cell in sheet[1]:
        cell.font = Font(bold=True, color='FFFFFF')
        cell.fill = PatternFill('solid', fgColor='1F4E78')
        cell.alignment = Alignment(wrap_text=True, vertical='top')

    for dataset in manifest['datasets']:
        sheet.append([dataset.get(key, '') for key in (
            'title',
            'organization',
            'metadata_url',
            'data_url',
            'format',
            'free_text',
            'dates',
            'coordinates',
            'place_names',
            'vocabulary',
            'test_summary',
        )])

    sheet.freeze_panes = 'A2'
    sheet.auto_filter.ref = sheet.dimensions
    for column in sheet.columns:
        width = min(max(len(str(cell.value or '')) for cell in column) + 2, 55)
        sheet.column_dimensions[get_column_letter(column[0].column)].width = max(width, 18)
    for row in sheet.iter_rows(min_row=2):
        for cell in row:
            cell.alignment = Alignment(wrap_text=True, vertical='top')

    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    workbook.save(output_path)
    return output_path


if __name__ == '__main__':
    print(build_workbook())

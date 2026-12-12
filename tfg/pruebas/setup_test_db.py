import os

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'pruebas.test_settings')

import django

django.setup()

from django.core.management import call_command

from pruebas.schema import create_legacy_schema


if not os.environ.get('TFG_TEST_DB_PATH'):
    raise RuntimeError('TFG_TEST_DB_PATH debe apuntar a una base de datos de pruebas temporal.')

call_command('migrate', interactive=False, verbosity=0)
create_legacy_schema()

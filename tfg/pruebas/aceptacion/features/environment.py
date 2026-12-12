import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path
from urllib.parse import unquote, urlparse

import requests


def _resolve_ckan_organization(token, organization_url):
    parsed_url = urlparse(organization_url)
    try:
        port = parsed_url.port
    except ValueError as error:
        raise ValueError('La URL de la organización tiene un puerto no válido.') from error

    if (
        parsed_url.scheme != 'https'
        or parsed_url.hostname != 'localhost'
        or port != 8443
        or parsed_url.username is not None
        or parsed_url.password is not None
        or parsed_url.query
        or parsed_url.fragment
    ):
        raise ValueError(
            'Usa una URL de organización de la instancia local, por ejemplo '
            'https://localhost:8443/organization/mi-organizacion.'
        )

    path_parts = [
        unquote(part)
        for part in parsed_url.path.strip('/').split('/')
        if part
    ]
    if len(path_parts) != 2 or path_parts[0] != 'organization' or not path_parts[1]:
        raise ValueError('La URL debe apuntar a /organization/<slug>.')
    if not token.strip():
        raise ValueError('El token de la API de CKAN no puede estar vacío.')

    base_url = f'{parsed_url.scheme}://{parsed_url.netloc}'
    response = requests.post(
        f'{base_url}/api/3/action/organization_show',
        json={'id': path_parts[1]},
        headers={'Authorization': token},
        verify=False,
        timeout=20,
    )
    response.raise_for_status()
    payload = response.json()
    organization = payload.get('result')
    if not payload.get('success') or not isinstance(organization, dict):
        raise RuntimeError(
            f'CKAN no pudo recuperar la organización: {payload.get("error", payload)}'
        )

    organization_id = organization.get('id')
    if not organization_id:
        raise RuntimeError('La respuesta de CKAN no contiene el ID de la organización.')
    return base_url, organization_id


def _prompt_for_ckan_configuration(context):
    terminal_input = sys.__stdin__ or sys.stdin
    terminal_output = sys.__stdout__ or sys.stdout
    if not terminal_input.isatty():
        raise RuntimeError(
            'El escenario CKAN necesita una terminal interactiva para solicitar '
            'el token y la URL de la organización.'
        )

    terminal_output.write('Token de la API de CKAN: ')
    terminal_output.flush()
    token = terminal_input.readline().strip()
    if not token:
        raise RuntimeError('No se ha introducido un token de CKAN.')

    terminal_output.write('URL de la organización en CKAN: ')
    terminal_output.flush()
    organization_url = terminal_input.readline().strip()
    if not organization_url:
        raise RuntimeError('No se ha introducido una URL de organización.')

    terminal_output.write('Consultando CKAN para validar la organización...\n')
    terminal_output.flush()
    context.ckan_base_url, context.ckan_org_id = _resolve_ckan_organization(
        token,
        organization_url,
    )
    context.ckan_api_token = token


def before_all(context):
    context.project_root = Path(__file__).resolve().parents[3]
    context.temp_dir = tempfile.TemporaryDirectory(prefix='tfg-acceptance-')
    temp_path = Path(context.temp_dir.name)
    context.database_path = temp_path / 'acceptance.sqlite3'
    context.download_dir = temp_path / 'downloads'
    context.download_dir.mkdir()
    context.server_log_path = temp_path / 'django-server.log'
    context.server_log = context.server_log_path.open('w', encoding='utf-8')
    context.server_process = None
    context.driver = None
    context.published_package_ids = []
    context.ckan_api_token = None
    context.ckan_base_url = None
    context.ckan_org_id = None

    env = os.environ.copy()
    env['DJANGO_SETTINGS_MODULE'] = 'pruebas.test_settings'
    env['TFG_TEST_DB_PATH'] = str(context.database_path)
    env['PYTHONUNBUFFERED'] = '1'

    subprocess.run(
        [sys.executable, '-m', 'pruebas.setup_test_db'],
        cwd=context.project_root,
        env=env,
        check=True,
        timeout=120,
    )

    with socket.socket() as port_socket:
        port_socket.bind(('127.0.0.1', 0))
        context.port = port_socket.getsockname()[1]
    context.base_url = f'http://127.0.0.1:{context.port}'
    context.server_process = subprocess.Popen(
        [
            sys.executable,
            'manage.py',
            'runserver',
            f'127.0.0.1:{context.port}',
            '--noreload',
        ],
        cwd=context.project_root,
        env=env,
        stdout=context.server_log,
        stderr=subprocess.STDOUT,
    )

    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        if context.server_process.poll() is not None:
            break
        try:
            with urllib.request.urlopen(f'{context.base_url}/login/', timeout=2):
                return
        except OSError:
            time.sleep(0.5)

    context.server_log.flush()
    log_tail = context.server_log_path.read_text(encoding='utf-8', errors='replace')[-6000:]
    raise RuntimeError(f'Django no inició en {context.base_url}.\n{log_tail}')


def before_scenario(context, scenario):
    context.published_package_ids = []
    if 'requires_ckan' in scenario.tags:
        _prompt_for_ckan_configuration(context)

    from selenium import webdriver

    options = webdriver.ChromeOptions()
    options.add_argument('--headless=new')
    options.add_argument('--no-sandbox')
    options.add_argument('--disable-dev-shm-usage')
    options.add_argument('--window-size=1280,900')
    options.add_experimental_option('prefs', {
        'download.default_directory': str(context.download_dir),
        'download.prompt_for_download': False,
        'safebrowsing.enabled': True,
    })
    context.driver = webdriver.Chrome(options=options)
    context.driver.set_page_load_timeout(30)


def after_scenario(context, scenario):
    if getattr(context, 'driver', None):
        context.driver.quit()
        context.driver = None

    try:
        if context.ckan_api_token and context.published_package_ids:
            for package_id in context.published_package_ids:
                response = requests.post(
                    f'{context.ckan_base_url}/api/3/action/package_delete',
                    json={'id': package_id},
                    headers={'Authorization': context.ckan_api_token},
                    verify=False,
                    timeout=20,
                )
                response.raise_for_status()
                result = response.json()
                if not result.get('success'):
                    raise RuntimeError(f'No se pudo limpiar el paquete de prueba {package_id}.')
    finally:
        context.ckan_api_token = None
        context.ckan_base_url = None
        context.ckan_org_id = None


def after_all(context):
    process = getattr(context, 'server_process', None)
    if process and process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=10)

    log = getattr(context, 'server_log', None)
    if log:
        log.close()
    temp_dir = getattr(context, 'temp_dir', None)
    if temp_dir:
        temp_dir.cleanup()

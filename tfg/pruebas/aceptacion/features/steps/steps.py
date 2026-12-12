import base64
import json
import uuid
from pathlib import Path
from urllib.parse import urlencode

from behave import given, when, then
from selenium.common.exceptions import TimeoutException
from selenium.webdriver.common.by import By
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import Select, WebDriverWait


def _wait(context, seconds=15):
    return WebDriverWait(context.driver, seconds)


def _register_user(context, with_ckan=False):
    context.test_email = f'tfg-{uuid.uuid4().hex}@example.invalid'
    context.test_password = 'Testing-password-71!'
    context.driver.get(f'{context.base_url}/register/')
    context.driver.find_element(By.ID, 'nombre').send_keys('Usuario de pruebas')
    context.driver.find_element(By.ID, 'correo').send_keys(context.test_email)
    context.driver.find_element(By.ID, 'contrasena').send_keys(context.test_password)
    context.driver.find_element(By.ID, 'confirmar_contrasena').send_keys(context.test_password)

    token_input = context.driver.find_element(By.ID, 'token_ckan')
    if with_ckan:
        token_input.send_keys(context.ckan_api_token)

    context.driver.find_element(By.CSS_SELECTOR, 'form.auth-form').submit()
    _wait(context).until(EC.url_contains('/inicio/'))


def _open_metadata_form(context, suffix):
    context.dataset_name = f'TFG prueba {suffix} {uuid.uuid4().hex[:8]}'
    query = urlencode({'name': context.dataset_name, 'formato': 'CSV'})
    context.driver.get(f'{context.base_url}/metadatos/?{query}')


def _fill_metadata(context, title=None):
    title = title or context.dataset_name
    context.dataset_title = title
    context.driver.find_element(By.NAME, 'titulo').clear()
    context.driver.find_element(By.NAME, 'titulo').send_keys(title)
    context.driver.find_element(By.NAME, 'descripcion').send_keys(
        'Metadatos creados por la suite de aceptación.'
    )
    context.driver.find_element(By.NAME, 'idioma').send_keys('es')
    context.driver.find_element(By.NAME, 'tema').send_keys('Ciencia y tecnología')
    context.driver.find_element(By.NAME, 'palabras_clave').send_keys('prueba, TFG')


def _save_metadata(context):
    context.driver.find_element(By.CSS_SELECTOR, 'button.btn.guardar').click()
    _wait(context).until(EC.url_contains('/inicio/'))


@given('que registro una cuenta de prueba')
def register_test_account(context):
    _register_user(context)


@given('que registro una cuenta de prueba con credenciales CKAN')
def register_ckan_account(context):
    _register_user(context, with_ckan=True)


@when('guardo un conjunto con metadatos de prueba')
def save_test_dataset(context):
    _open_metadata_form(context, 'persistencia')
    _fill_metadata(context)
    _save_metadata(context)


@then('el conjunto aparece en mi lista')
def dataset_is_listed(context):
    _wait(context).until(
        EC.presence_of_element_located((By.XPATH, f"//*[contains(text(), '{context.dataset_name}')]"))
    )


@then('puedo volver a abrir sus metadatos guardados')
def dataset_metadata_is_persisted(context):
    cards = context.driver.find_elements(By.CSS_SELECTOR, '.tarjeta')
    card = next(card for card in cards if context.dataset_name in card.text)
    card.find_element(By.CSS_SELECTOR, '.btn.editar').click()
    _wait(context).until(EC.url_contains('/editar/'))
    assert context.driver.find_element(By.NAME, 'titulo').get_attribute('value') == context.dataset_title


@when('cierro sesión e intento entrar con una contraseña incorrecta')
def login_with_invalid_password(context):
    context.driver.get(f'{context.base_url}/logout/')
    context.driver.get(f'{context.base_url}/login/')
    context.driver.find_element(By.ID, 'correo').send_keys(context.test_email)
    context.driver.find_element(By.ID, 'contrasena').send_keys('incorrecta')
    context.driver.find_element(By.CSS_SELECTOR, 'form.auth-form').submit()


@then('la aplicación muestra un error de autenticación')
def authentication_error_is_visible(context):
    _wait(context).until(
        EC.text_to_be_present_in_element((By.TAG_NAME, 'body'), 'Correo o contraseña incorrectos.')
    )


@when('inicio la inferencia con una muestra CSV')
def start_csv_inference(context):
    _open_metadata_form(context, 'inferencia')
    sample_path = Path(__file__).resolve().parents[3] / 'datos' / 'muestras' / 'epicollect_turtles.csv'
    content = base64.b64encode(sample_path.read_bytes()).decode('ascii')
    file_payload = [{
        'name': sample_path.name,
        'type': 'text/csv',
        'content': f'data:text/csv;base64,{content}',
    }]
    context.driver.execute_script(
        'sessionStorage.setItem("datasetFiles", arguments[0])',
        json.dumps(file_payload),
    )
    context.driver.find_element(By.CSS_SELECTOR, 'a.inferir-ia-btn').click()
    _wait(context).until(
        EC.presence_of_element_located((By.CSS_SELECTOR, '#properties-container'))
    )
    _wait(context).until(lambda driver: not driver.find_element(By.ID, 'inferir-btn').get_attribute('disabled'))


@when('genero los metadatos')
def generate_metadata(context):
    context.driver.find_element(By.ID, 'inferir-btn').click()
    _wait(context, 30).until(EC.url_contains('/metadatos/'))
    _wait(context).until(
        lambda driver: driver.find_element(By.NAME, 'titulo').get_attribute('value')
        == 'Conjunto de prueba inferido'
    )
    context.dataset_title = 'Conjunto de prueba inferido'


@then('vuelvo al formulario con el título inferido')
def inferred_title_is_shown(context):
    assert context.driver.find_element(By.NAME, 'titulo').get_attribute('value') == context.dataset_title


@when('descargo el Turtle')
def download_turtle(context):
    for existing in context.download_dir.glob('*.ttl'):
        existing.unlink()
    context.driver.find_element(By.ID, 'descargar-turtle').click()
    _wait(context, 20).until(lambda _: list(context.download_dir.glob('*.ttl')))
    context.turtle_path = next(context.download_dir.glob('*.ttl'))


@then('el archivo descargado contiene el título inferido')
def downloaded_turtle_contains_title(context):
    turtle = context.turtle_path.read_text(encoding='utf-8')
    assert context.dataset_title in turtle
    assert '@prefix dcat:' in turtle


@when('guardo el conjunto inferido')
def save_inferred_dataset(context):
    _save_metadata(context)


@then('el conjunto inferido queda persistido')
def inferred_dataset_is_persisted(context):
    _wait(context).until(
        EC.presence_of_element_located((By.XPATH, f"//*[contains(text(), '{context.dataset_name}')]"))
    )


@when('publico un conjunto de prueba en mi organización')
def publish_test_dataset(context):
    _open_metadata_form(context, 'ckan')
    _fill_metadata(context)
    context.driver.find_element(By.CSS_SELECTOR, 'button.btn.crear').click()
    org_select = _wait(context, 20).until(
        EC.presence_of_element_located((By.ID, 'ckan-org-select'))
    )
    _wait(context, 20).until(
        lambda driver: any(
            option.get_attribute('value') == context.ckan_org_id
            for option in Select(org_select).options
        )
    )
    Select(org_select).select_by_value(context.ckan_org_id)

    response_key = 'tfgAcceptanceCkanPublishResponse'
    context.driver.execute_script(
        """
        const key = arguments[0];
        sessionStorage.removeItem(key);
        const originalFetch = window.fetch.bind(window);
        window.fetch = (...args) => {
            const requestUrl = typeof args[0] === 'string' ? args[0] : args[0].url;
            const responsePromise = originalFetch(...args);
            if (new URL(requestUrl, window.location.href).pathname === '/ckan/publish/') {
                responsePromise.then(response => {
                    response.clone().text().then(body => {
                        sessionStorage.setItem(key, JSON.stringify({
                            status: response.status,
                            body
                        }));
                    });
                });
            }
            return responsePromise;
        };
        """,
        response_key,
    )
    context.driver.find_element(By.ID, 'btn-confirm-ckan').click()
    try:
        publish_response = _wait(context, 45).until(
            lambda driver: (
                response
                if (response := driver.execute_script(
                    'return sessionStorage.getItem(arguments[0])',
                    response_key,
                ))
                and response
                else False
            )
        )
    except TimeoutException as error:
        current_url = context.driver.current_url
        raise AssertionError(
            f'No se recibió respuesta de /ckan/publish/. URL actual: {current_url}'
        ) from error

    publish_response = json.loads(publish_response)
    try:
        publish_body = json.loads(publish_response['body'])
    except (KeyError, json.JSONDecodeError) as error:
        raise AssertionError(
            f'/ckan/publish/ devolvió una respuesta no válida: {publish_response}'
        ) from error
    if not 200 <= publish_response.get('status', 0) < 300 or not publish_body.get('success'):
        raise AssertionError(
            f'CKAN no pudo publicar el conjunto '
            f'(HTTP {publish_response.get("status")}): '
            f'{publish_body.get("error", publish_response.get("body"))}'
        )

    package_id = publish_body.get('ckan_id')
    if not package_id:
        raise AssertionError(
            f'CKAN confirmó la publicación, pero la respuesta no contiene ckan_id: {publish_body}'
        )
    context.published_package_ids.append(package_id)


@then('CKAN devuelve el Turtle publicado con el título del conjunto')
def ckan_turtle_contains_title(context):
    _wait(context, 20).until(EC.url_contains('/inicio/'))
    cards = context.driver.find_elements(By.CSS_SELECTOR, '.tarjeta')
    card = next(card for card in cards if context.dataset_name in card.text)
    card.find_element(By.CSS_SELECTOR, '.btn.editar').click()
    _wait(context).until(EC.url_contains('/editar/'))
    link = context.driver.find_element(By.CSS_SELECTOR, 'a[href*="dcat.ttl"]')
    result = context.driver.execute_async_script(
        """
        const url = arguments[0];
        const done = arguments[arguments.length - 1];
        fetch(url).then(async response => {
            done({status: response.status, text: await response.text()});
        }).catch(error => done({error: error.message}));
        """,
        link.get_attribute('href'),
    )
    assert result.get('status') == 200, result
    assert context.dataset_title in result.get('text', '')

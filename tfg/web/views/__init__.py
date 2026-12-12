from django.utils.text import slugify
from google import genai
import os
import requests
import socket

from ..models import Dataset, Fichero, Usuario
from ..services.ckan_service import CkanClient
from . import accounts, ckan, datasets, inference, metadata

from .accounts import (
    GeminiApiKeyDecryptionError,
    _gemini_fernet,
    _encrypt_gemini_api_key,
    _decrypt_gemini_api_key,
    _get_gemini_api_key,
    reveal_gemini_api_key,
    login_view,
    register_view,
    logout_view,
    perfil_usuario,
    eliminar_cuenta,
)

from .datasets import (
    DATASET_FILE_FORMATS,
    _dataset_file_format,
    inicio,
    dataset_delete,
    crear_conjunto,
    visualizar,
    _get_extraction_strategy_by_format,
    _es_base64,
    _procesar_csv,
    _procesar_json,
    _procesar_rdf,
)

from .metadata import (
    MAX_METADATA_URL_LENGTH,
    MAX_METADATA_RESPONSE_BYTES,
    MAX_METADATA_REDIRECTS,
    MAX_METADATA_FETCH_SECONDS,
    METADATA_FETCH_TIMEOUT,
    REDIRECT_STATUS_CODES,
    MetadataFetchError,
    _validate_http_url,
    _validate_public_metadata_url,
    _fetch_remote_metadata,
    metadatos,
    extract_metadata_api,
    editar_metadatos,
    descargar_dcat_ckan,
    _get_dataset_data,
    _escape_literal,
    generar_turtle,
)

from .inference import (
    ALLOWED_AI_MODELS,
    DEFAULT_AI_MODEL,
    INFERENCIA_CAMPOS,
    inferir,
    extract_properties_api,
    _decode_file_content,
    _get_extraction_strategy,
    generate_title_with_ai,
    generate_metadata_with_ai,
)

from .ckan import (
    CKAN_DATASET_NAME_MAX_LENGTH,
    ckan_proxies,
    _valid_temporal_endpoint,
    _temporal_xsd_datatype,
    _normalize_temporal_endpoint,
    _temporal_extent_extras,
    _build_ckan_dcat_extras,
    _ckan_dataset_name,
    _is_http_url,
    publish_to_ckan,
)

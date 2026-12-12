import csv
import json
import re
import xml.etree.ElementTree as ET
from datetime import date, datetime
from io import StringIO
from typing import Any, Dict, Iterable, List, Optional
from xml.sax import SAXException

from rdflib import BNode, Graph, Literal, URIRef
from rdflib.exceptions import ParserError
from rdflib.namespace import RDF
from rdflib.plugins.parsers.notation3 import BadSyntax


class MetadataParseError(ValueError):
    """Error de formato al interpretar un documento de metadatos."""


FIELD_ALIASES = {
    'titulo': {'title', 'name', 'label'},
    'descripcion': {'description', 'abstract', 'summary'},
    'dcat_type': {'type', 'dcat_type'},
    'idioma': {'language', 'lang'},
    'tema': {'theme', 'subject'},
    'palabras_clave': {'keyword', 'keywords'},
    'extension_temporal': {'temporal', 'temporalcoverage', 'temporal_extent'},
    'extension_espacial': {'spatial', 'spatialcoverage', 'spatial_extent', 'location'},
    'url_descarga': {'download', 'downloadurl', 'url_descarga'},
    'issued': {'issued', 'published', 'publicationdate'},
    'modificado': {'modified', 'updated', 'lastmodified'},
    'publisher_name': {'publisher', 'publishername', 'creator'},
    'url_acceso': {'accessurl', 'access_url', 'landingpage'},
    'formato': {'format', 'mediatype', 'media_type'},
    'licencia': {'license'},
    'derechos': {'rights'},
    'descripcion_distribucion': {'distributiondescription'},
}

NORMALIZED_ALIASES = {
    re.sub(r'[^a-z0-9]', '', alias.lower()): field_name
    for field_name, aliases in FIELD_ALIASES.items()
    for alias in aliases | {field_name}
}

MAX_JSON_DEPTH = 12
MAX_JSON_NODES = 10000
MAX_RDF_VALUES_PER_FIELD = 100


def _local_name(value: Any) -> str:
    text = str(value).strip().rstrip('/#')
    return re.split(r'[/#:]', text)[-1]


def _canonical_field(key: Any) -> Optional[str]:
    normalized = re.sub(r'[^a-z0-9]', '', _local_name(key).lower())
    return NORMALIZED_ALIASES.get(normalized)


def _json_field_value(field_name: str, value: Any) -> Any:
    if field_name == 'palabras_clave':
        return value
    if field_name == 'extension_temporal' and isinstance(value, dict):
        return _json_temporal(value)
    if field_name == 'extension_espacial' and isinstance(value, dict):
        return _nested_label(value)
    if field_name == 'dcat_type':
        return _local_name(_scalar(value))
    if isinstance(value, list):
        candidates = [item for item in value if _scalar(item)]
        if not candidates:
            return ''
        if field_name in {'titulo', 'descripcion'}:
            def rank(item: Any) -> tuple:
                language = item.get('@language') if isinstance(item, dict) else None
                if language and language.lower().startswith('es'):
                    return 0, _scalar(item).casefold()
                if not language:
                    return 1, _scalar(item).casefold()
                return 2, _scalar(item).casefold()

            return _scalar(sorted(candidates, key=rank)[0])
        return _scalar(candidates[0])
    return value


def _scalar(value: Any) -> str:
    if value is None or isinstance(value, BNode):
        return ''
    if isinstance(value, Literal):
        value = value.toPython()
        if isinstance(value, Literal):
            value = str(value)
    if isinstance(value, URIRef):
        return str(value)
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, dict):
        for key in ('@value', 'value', 'prefLabel', 'label', 'name', 'title', '@id', 'id'):
            if key in value:
                return _scalar(value[key])
        return ''
    if isinstance(value, (list, tuple)):
        values = [_scalar(item) for item in value]
        return ', '.join(item for item in values if item)
    return str(value).strip()


def _set_field(fields: Dict[str, str], field_name: str, value: Any) -> None:
    if field_name == 'palabras_clave':
        values = value if isinstance(value, (list, tuple, set)) else [value]
        keywords = [
            keyword
            for item in values
            if (keyword := _scalar(item))
        ]
        existing = [item.strip() for item in fields.get(field_name, '').split(',') if item.strip()]
        fields[field_name] = ', '.join(dict.fromkeys(existing + keywords))
        return

    text = _scalar(value)
    if not text:
        return

    if field_name in {'issued', 'modificado'} and re.match(r'^\d{4}-\d{2}-\d{2}T', text):
        text = text[:10]
    fields.setdefault(field_name, text)


def _preferred_literal_values(values: Iterable[Any]) -> List[Any]:
    def rank(value: Any) -> tuple:
        language = getattr(value, 'language', None)
        if language and language.lower().startswith('es'):
            language_rank = 0
        elif not language:
            language_rank = 1
        else:
            language_rank = 2
        return language_rank, _scalar(value).casefold()

    return sorted(values, key=rank)


def _parse_json(content: str) -> Dict[str, str]:
    try:
        document = json.loads(content)
    except json.JSONDecodeError as exc:
        raise MetadataParseError('El contenido JSON de metadatos no es válido.') from exc

    fields: Dict[str, str] = {}
    visited = 0

    def visit(value: Any, depth: int = 0) -> None:
        nonlocal visited
        if depth > MAX_JSON_DEPTH or visited >= MAX_JSON_NODES:
            return
        visited += 1

        if isinstance(value, list):
            for item in value[:MAX_RDF_VALUES_PER_FIELD]:
                visit(item, depth + 1)
            return
        if not isinstance(value, dict):
            return

        for key, item in value.items():
            normalized_key = re.sub(r'[^a-z0-9]', '', _local_name(key).lower())
            if normalized_key in {'distribution', 'distributions'}:
                _parse_json_distributions(item, fields)
                continue
            if normalized_key in {'publisher', 'creator'} and isinstance(item, (dict, list)):
                publisher = _nested_label(item)
                if publisher:
                    _set_field(fields, 'publisher_name', publisher)
                continue

            field_name = _canonical_field(key)
            if field_name:
                _set_field(fields, field_name, _json_field_value(field_name, item))

            if isinstance(item, (dict, list)):
                visit(item, depth + 1)

    visit(document)
    return fields


def _nested_label(value: Any) -> str:
    if isinstance(value, list):
        for item in value:
            label = _nested_label(item)
            if label:
                return label
        return ''
    if isinstance(value, dict):
        preferred_names = {
            'name', 'title', 'label', 'preflabel', 'value', 'id',
        }
        for key, item in value.items():
            normalized_key = re.sub(r'[^a-z0-9]', '', _local_name(key).lower())
            if normalized_key in preferred_names or key == '@value' or key == '@id':
                label = _scalar(item)
                if label:
                    return label
        return ''
    return _scalar(value)


def _json_temporal(value: Dict[str, Any]) -> str:
    temporal_values = {
        re.sub(r'[^a-z0-9]', '', _local_name(key).lower()): item
        for key, item in value.items()
    }
    start = _nested_label(
        temporal_values.get('startdate')
        or temporal_values.get('start')
        or temporal_values.get('begin')
    )
    end = _nested_label(
        temporal_values.get('enddate')
        or temporal_values.get('end')
        or temporal_values.get('finish')
    )
    if start and end:
        return f'{start} / {end}'
    return start or end or _nested_label(value)


def _parse_json_distributions(value: Any, fields: Dict[str, str]) -> None:
    distributions = value if isinstance(value, list) else [value]
    distribution_fields = {
        'downloadurl': 'url_descarga',
        'download': 'url_descarga',
        'accessurl': 'url_acceso',
        'landingpage': 'url_acceso',
        'format': 'formato',
        'mediatype': 'formato',
        'description': 'descripcion_distribucion',
        'distributiondescription': 'descripcion_distribucion',
    }

    for distribution in distributions:
        if not isinstance(distribution, dict):
            continue
        for key, item in distribution.items():
            normalized_key = re.sub(r'[^a-z0-9]', '', _local_name(key).lower())
            field_name = distribution_fields.get(normalized_key)
            if field_name:
                _set_field(fields, field_name, item)


def _parse_csv(content: str) -> Dict[str, str]:
    content = content.lstrip('\ufeff')
    sample = content[:8192]
    try:
        delimiter = csv.Sniffer().sniff(sample, delimiters=',;\t|').delimiter
    except csv.Error:
        delimiter = ','

    reader = csv.DictReader(StringIO(content, newline=''), delimiter=delimiter)
    first_row = next(reader, None)
    if not first_row:
        return {}

    fields: Dict[str, str] = {}
    for key, value in first_row.items():
        field_name = _canonical_field(key or '')
        if field_name and value:
            _set_field(fields, field_name, value)
    return fields


def _parse_xml_tree(root: ET.Element) -> Dict[str, str]:
    fields: Dict[str, str] = {}
    for element in root.iter():
        field_name = _canonical_field(element.tag)
        if not field_name:
            continue
        value = ''.join(element.itertext()).strip()
        if not value:
            value = next(
                (
                    attr_value
                    for attr_name, attr_value in element.attrib.items()
                    if _local_name(attr_name).lower() in {'resource', 'about', 'href', 'id'}
                ),
                '',
            )
        if value:
            _set_field(fields, field_name, value)
    return fields


def _graph_metadata_fields(graph: Graph) -> Dict[str, str]:
    dcat_dataset = URIRef('http://www.w3.org/ns/dcat#Dataset')
    datasets = list(graph.subjects(RDF.type, dcat_dataset))
    if datasets:
        datasets = sorted(
            datasets,
            key=lambda subject: (
                -len(list(graph.predicate_objects(subject))),
                str(subject),
            ),
        )[:1]
    if not datasets:
        nested_predicates = {
            URIRef('http://www.w3.org/ns/dcat#distribution'),
            URIRef('http://purl.org/dc/terms/publisher'),
            URIRef('http://purl.org/dc/terms/temporal'),
            URIRef('http://purl.org/dc/terms/spatial'),
        }
        nested_nodes = {
            value
            for predicate in nested_predicates
            for value in graph.objects(None, predicate)
        }
        scores: Dict[Any, int] = {}
        for subject, predicate, _ in graph:
            if subject in nested_nodes:
                continue
            field_name = _canonical_field(predicate)
            if field_name:
                weight = 3 if field_name in {'titulo', 'descripcion'} else 1
                scores[subject] = scores.get(subject, 0) + weight
        if scores:
            datasets = [max(scores, key=scores.get)]
        else:
            datasets = list(dict.fromkeys(subject for subject, _, _ in graph))

    fields: Dict[str, str] = {}
    for dataset in datasets:
        for predicate in set(graph.predicates(dataset)):
            predicate_name = _local_name(predicate).lower()
            objects = list(graph.objects(dataset, predicate))

            if predicate_name == 'distribution':
                for distribution in objects:
                    _graph_distribution_fields(graph, distribution, fields)
                continue
            if predicate_name in {'publisher', 'creator'}:
                for publisher in objects:
                    publisher_name = _graph_node_label(graph, publisher)
                    if publisher_name:
                        _set_field(fields, 'publisher_name', publisher_name)
                continue
            if predicate_name == 'temporal':
                for temporal in objects:
                    temporal_value = _graph_temporal_value(graph, temporal)
                    if temporal_value:
                        _set_field(fields, 'extension_temporal', temporal_value)
                continue
            if predicate_name == 'spatial':
                for spatial in objects:
                    spatial_value = _graph_spatial_value(graph, spatial)
                    if spatial_value:
                        _set_field(fields, 'extension_espacial', spatial_value)
                continue

            field_name = _canonical_field(predicate)
            if not field_name:
                continue
            ordered_objects = _preferred_literal_values(objects)
            if field_name == 'palabras_clave':
                for item in ordered_objects:
                    _set_field(fields, field_name, item)
            elif ordered_objects:
                value = ordered_objects[0]
                if field_name == 'dcat_type' and isinstance(value, URIRef):
                    value = _local_name(value)
                elif field_name == 'formato' and isinstance(value, URIRef):
                    value = _local_name(value)
                _set_field(fields, field_name, value)

    return fields


def _graph_node_label(graph: Graph, node: Any) -> str:
    if isinstance(node, Literal):
        return _scalar(node)
    if isinstance(node, URIRef):
        return str(node)

    labels = []
    for predicate, value in graph.predicate_objects(node):
        if _local_name(predicate).lower() in {'name', 'label', 'preflabel', 'title'}:
            labels.append(value)
    if labels:
        return _scalar(_preferred_literal_values(labels)[0])
    return ''


def _graph_distribution_fields(graph: Graph, distribution: Any, fields: Dict[str, str]) -> None:
    names = {
        'downloadurl': 'url_descarga',
        'accessurl': 'url_acceso',
        'landingpage': 'url_acceso',
        'format': 'formato',
        'mediatype': 'formato',
        'description': 'descripcion_distribucion',
    }
    for predicate, value in graph.predicate_objects(distribution):
        field_name = names.get(_local_name(predicate).lower())
        if field_name:
            if field_name == 'formato' and isinstance(value, URIRef):
                value = _local_name(value)
            _set_field(fields, field_name, value)


def _graph_temporal_value(graph: Graph, temporal: Any) -> str:
    if isinstance(temporal, Literal):
        return _scalar(temporal)

    start = ''
    end = ''
    for predicate, value in graph.predicate_objects(temporal):
        name = _local_name(predicate).lower()
        if name in {'startdate', 'start', 'begin'}:
            start = _scalar(value)
        elif name in {'enddate', 'end', 'finish'}:
            end = _scalar(value)
    if start and end:
        return f'{start} / {end}'
    return start or end


def _graph_spatial_value(graph: Graph, spatial: Any) -> str:
    if isinstance(spatial, Literal):
        return _scalar(spatial)
    if isinstance(spatial, URIRef):
        return str(spatial)

    for predicate, value in graph.predicate_objects(spatial):
        if _local_name(predicate).lower() in {
            'preflabel', 'label', 'name', 'aswkt', 'geometry', 'coordinates',
        }:
            return _scalar(value)
    return ''


def _parse_rdf(content: str, rdf_format: str) -> Dict[str, str]:
    graph = Graph()
    graph.parse(data=content, format=rdf_format, publicID='urn:metadata:document')
    return _graph_metadata_fields(graph)


def _parse_turtle(content: str) -> Dict[str, str]:
    try:
        return _parse_rdf(content, 'turtle')
    except (AssertionError, BadSyntax, ParserError, SAXException, ValueError) as exc:
        raise MetadataParseError('El contenido Turtle de metadatos no es válido.') from exc


def extract_metadata_fields(content: str) -> Dict[str, str]:
    text = content.lstrip('\ufeff \t\r\n')
    if not text:
        return {}
    if text.startswith('{'):
        return _parse_json(text)

    if text.startswith('<'):
        try:
            root = ET.fromstring(text)
        except ET.ParseError:
            return _parse_turtle(text)

        try:
            fields = _parse_rdf(text, 'xml')
        except (BadSyntax, ParserError, SAXException, ValueError):
            fields = _parse_xml_tree(root)
        return fields or _parse_xml_tree(root)

    if re.match(r'(?i)^(?:@prefix|prefix|@base|base)\b', text):
        return _parse_turtle(text)

    if text.startswith('['):
        try:
            return _parse_json(text)
        except MetadataParseError:
            return _parse_turtle(text)

    if '\n' in text or ',' in text or ';' in text:
        fields = _parse_csv(text)
        if fields:
            return fields

    fields = {}
    for line in text.splitlines():
        key, separator, value = line.partition(':')
        field_name = _canonical_field(key)
        if separator and field_name and value.strip():
            _set_field(fields, field_name, value.strip())
    return fields

from abc import ABC, abstractmethod
from typing import List, Dict, Any
import re
import csv
import json
from io import StringIO
from datetime import datetime
from rdflib import BNode, Graph, Literal
from rdflib.namespace import split_uri


class PropertyInfo: 
    DATA_TYPE_TEXT = 'text'
    DATA_TYPE_NUMERIC = 'numeric'
    DATA_TYPE_DATE = 'date'
    DATA_TYPE_COORDINATES = 'coordinates'
    DATA_TYPE_BOOLEAN = 'boolean'
    
    def __init__(self, name: str, data_type: str):
        self.name = name
        self.data_type = data_type
    
    def to_dict(self) -> Dict[str, str]:
        return {
            'name': self.name,
            'type': self.data_type
        }


class PropertyExtractionStrategy(ABC):
   
    @abstractmethod
    def extract_properties(self, content: str) -> List[PropertyInfo]:
        pass
    
    def _detect_type(self, value: Any) -> str:
        if value is None or value == '':
            return PropertyInfo.DATA_TYPE_TEXT
        
        # Check Python native types first (for JSON parsed values)
        if isinstance(value, bool):
            return PropertyInfo.DATA_TYPE_BOOLEAN
        
        if isinstance(value, (int, float)):
            return PropertyInfo.DATA_TYPE_NUMERIC
        
        # For lists and dicts, detect based on structure
        if isinstance(value, list):
            numeric_values = all(
                isinstance(item, (int, float)) and not isinstance(item, bool)
                for item in value
            )
            if len(value) == 2 and numeric_values:
                return PropertyInfo.DATA_TYPE_COORDINATES
            if value and numeric_values:
                return PropertyInfo.DATA_TYPE_NUMERIC
            return PropertyInfo.DATA_TYPE_TEXT
        
        if isinstance(value, dict):
            return PropertyInfo.DATA_TYPE_TEXT
        
        # Convert to string for pattern matching
        value_str = str(value).strip()
        
        if self._is_boolean(value_str):
            return PropertyInfo.DATA_TYPE_BOOLEAN
        
        if self._is_numeric(value_str):
            return PropertyInfo.DATA_TYPE_NUMERIC
        
        if self._is_coordinates(value_str):
            return PropertyInfo.DATA_TYPE_COORDINATES
        
        if self._is_date(value_str):
            return PropertyInfo.DATA_TYPE_DATE
        
        return PropertyInfo.DATA_TYPE_TEXT

    def _detect_type_from_samples(self, values: List[Any]) -> str:
        detected_types = set()
        for value in values:
            if value is None or (isinstance(value, str) and not value.strip()):
                continue
            if isinstance(value, (list, dict)) and not value:
                continue
            detected_types.add(self._detect_type(value))

        return (
            detected_types.pop()
            if len(detected_types) == 1
            else PropertyInfo.DATA_TYPE_TEXT
        )
    
    def _is_boolean(self, value: str) -> bool:
        value_lower = value.lower()
        return value_lower in ['true', 'false', 'yes', 'no', 'si', 'sí']
    
    def _is_numeric(self, value: str) -> bool:
        numeric_pattern = r'^-?\d+\.?\d*([eE][-+]?\d+)?$'
        return bool(re.match(numeric_pattern, value))
    
    def _is_coordinates(self, value: str) -> bool:
        latlong_pattern = r'^-?\d+\.?\d*\s*,\s*-?\d+\.?\d*$'
        if re.match(latlong_pattern, value):
            return True
        
        if 'point' in value.lower() and ('coordinates' in value.lower() or '[' in value):
            return True
        
        if any(keyword in value.upper() for keyword in ['POINT', 'POLYGON', 'LINESTRING']):
            return True
        
        return False
    
    def _is_date(self, value: str) -> bool:
        date_patterns = [
            r'^\d{4}-\d{2}-\d{2}',
            r'^\d{2}/\d{2}/\d{4}',
            r'^\d{4}/\d{2}/\d{2}',
            r'^\d{2}-\d{2}-\d{4}',
        ]
        
        for pattern in date_patterns:
            if re.match(pattern, value):
                return True
        
        date_formats = [
            '%Y-%m-%d',
            '%d/%m/%Y',
            '%m/%d/%Y',
            '%Y/%m/%d',
            '%d-%m-%Y',
            '%Y-%m-%dT%H:%M:%S',
            '%Y-%m-%d %H:%M:%S',
        ]
        
        for fmt in date_formats:
            try:
                datetime.strptime(value, fmt)
                return True
            except ValueError:
                continue
        
        return False


class CSVExtractionStrategy(PropertyExtractionStrategy):
    MAX_SAMPLE_ROWS = 100
    DELIMITERS = (',', ';', '\t', '|')
    
    def extract_properties(self, content: str) -> List[PropertyInfo]:
        content = content.lstrip('\ufeff')
        delimiter = self._detect_delimiter(content)
        csv_reader = csv.reader(StringIO(content, newline=''), delimiter=delimiter)
        headers = next(csv_reader, [])
        if not headers:
            return []

        column_samples = [[] for _ in headers]
        sampled_rows = 0
        for row in csv_reader:
            if not any(value.strip() for value in row):
                continue
            for index, values in enumerate(column_samples):
                values.append(row[index] if index < len(row) else '')
            sampled_rows += 1
            if sampled_rows >= self.MAX_SAMPLE_ROWS:
                break

        properties = []
        for header, values in zip(headers, column_samples):
            header = header.lstrip('\ufeff').strip()
            if header:
                properties.append(
                    PropertyInfo(header, self._detect_type_from_samples(values))
                )
        return properties

    def _detect_delimiter(self, content: str) -> str:
        sample = content[:8192]
        try:
            return csv.Sniffer().sniff(sample, delimiters=''.join(self.DELIMITERS)).delimiter
        except csv.Error:
            best_delimiter = ','
            best_score = (0, 0)
            for delimiter in self.DELIMITERS:
                rows = csv.reader(StringIO(sample, newline=''), delimiter=delimiter)
                widths = [len(row) for row in rows if row]
                multi_column_widths = [width for width in widths if width > 1]
                if not multi_column_widths:
                    continue
                width = max(
                    set(multi_column_widths),
                    key=lambda candidate: (
                        multi_column_widths.count(candidate),
                        candidate,
                    ),
                )
                score = (multi_column_widths.count(width), width)
                if score > best_score:
                    best_delimiter = delimiter
                    best_score = score
            return best_delimiter


class JSONExtractionStrategy(PropertyExtractionStrategy):
    MAX_SAMPLE_RECORDS = 100
    MAX_DEPTH = 2
    
    def extract_properties(self, content: str) -> List[PropertyInfo]:
        data = json.loads(content)
        if isinstance(data, dict):
            records = [data]
        elif isinstance(data, list):
            records = [
                item for item in data
                if isinstance(item, dict)
            ][:self.MAX_SAMPLE_RECORDS]
        else:
            return []

        samples_by_name: Dict[str, List[Any]] = {}
        for record in records:
            self._collect_samples(record, samples_by_name, current_depth=0)

        return [
            PropertyInfo(name, self._detect_type_from_samples(values))
            for name, values in samples_by_name.items()
        ]

    def _collect_samples(
        self,
        obj: Any,
        samples_by_name: Dict[str, List[Any]],
        current_depth: int,
    ) -> None:
        if current_depth > self.MAX_DEPTH:
            return

        if isinstance(obj, dict):
            for key, value in obj.items():
                formatted_name = self._format_property_name(key)
                if formatted_name:
                    samples_by_name.setdefault(formatted_name, []).append(value)

                if current_depth < self.MAX_DEPTH:
                    if isinstance(value, dict):
                        self._collect_samples(value, samples_by_name, current_depth + 1)
                    elif isinstance(value, list):
                        for item in value[:self.MAX_SAMPLE_RECORDS]:
                            if isinstance(item, dict):
                                self._collect_samples(
                                    item,
                                    samples_by_name,
                                    current_depth + 1,
                                )
    
    def _format_property_name(self, name: str) -> str:
        if not name:
            return ''
        return name.replace('_', ' ').replace('-', ' ').strip()


def _extract_rdf_properties(
    strategy: PropertyExtractionStrategy,
    content: str,
    rdf_format: str,
) -> List[PropertyInfo]:
    graph = Graph()
    graph.parse(data=content, format=rdf_format)

    samples_by_name: Dict[str, List[Any]] = {}
    for _, predicate, value in graph:
        try:
            _, local_name = split_uri(str(predicate))
        except ValueError:
            local_name = re.split(r'[/#:]', str(predicate))[-1]
        property_name = local_name.replace('_', ' ').replace('-', ' ').strip()
        if not property_name or isinstance(value, BNode):
            continue

        if isinstance(value, Literal):
            value = value.toPython()
            if isinstance(value, Literal):
                value = str(value)
        else:
            value = str(value)

        samples = samples_by_name.setdefault(property_name, [])
        if len(samples) < 100:
            samples.append(value)

    return [
        PropertyInfo(name, strategy._detect_type_from_samples(values))
        for name, values in samples_by_name.items()
    ]


class RDFXMLExtractionStrategy(PropertyExtractionStrategy):
    def extract_properties(self, content: str) -> List[PropertyInfo]:
        return _extract_rdf_properties(self, content, 'xml')


class RDFTurtleExtractionStrategy(PropertyExtractionStrategy):
    def extract_properties(self, content: str) -> List[PropertyInfo]:
        return _extract_rdf_properties(self, content, 'turtle')

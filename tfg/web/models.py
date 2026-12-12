from django.db import models


DATASET_METADATA_FIELDS = (
    'identificador',
    'titulo',
    'descripcion',
    'dcat_type',
    'idioma',
    'tema',
    'palabras_clave',
    'extension_temporal',
    'extension_espacial',
    'url_descarga',
    'issued',
    'modificado',
    'publisher_name',
    'url_acceso',
    'formato',
    'licencia',
    'derechos',
    'descripcion_distribucion',
    'url_metadatos',
    'contenido_metadatos',
)


class Usuario(models.Model):
    id_usuario = models.AutoField(primary_key=True)
    nombre = models.CharField(max_length=100)
    correo = models.CharField(max_length=255, unique=True)
    contrasena = models.CharField(max_length=255)
    token_ckan = models.CharField(max_length=255, null=True, blank=True)
    gemini_api_key = models.CharField(max_length=500, null=True, blank=True)

    class Meta:
        db_table = 'usuario'
        managed = False


class Dataset(models.Model):
    id_dataset = models.AutoField(primary_key=True)
    usuario = models.ForeignKey(
        Usuario,
        db_column='id_usuario',
        on_delete=models.CASCADE,
        related_name='datasets',
    )
    nombre = models.CharField(max_length=255)
    fecha_creacion = models.DateTimeField(auto_now_add=True)
    identificador = models.CharField(max_length=255, null=True, blank=True)
    titulo = models.CharField(max_length=255, null=True, blank=True)
    descripcion = models.TextField(null=True, blank=True)
    dcat_type = models.CharField(max_length=100, null=True, blank=True)
    idioma = models.CharField(max_length=50, null=True, blank=True)
    tema = models.CharField(max_length=255, null=True, blank=True)
    palabras_clave = models.CharField(max_length=255, null=True, blank=True)
    extension_temporal = models.CharField(max_length=255, null=True, blank=True)
    extension_espacial = models.CharField(max_length=255, null=True, blank=True)
    url_descarga = models.TextField(null=True, blank=True)
    issued = models.DateField(null=True, blank=True)
    modificado = models.DateField(null=True, blank=True)
    publisher_name = models.CharField(max_length=255, null=True, blank=True)
    url_acceso = models.TextField(null=True, blank=True)
    formato = models.CharField(max_length=100, null=True, blank=True)
    licencia = models.CharField(max_length=255, null=True, blank=True)
    derechos = models.TextField(null=True, blank=True)
    descripcion_distribucion = models.TextField(null=True, blank=True)
    url_metadatos = models.TextField(null=True, blank=True)
    contenido_metadatos = models.TextField(null=True, blank=True)

    class Meta:
        db_table = 'dataset'
        managed = False

    @classmethod
    def metadata_from_form(cls, form_data):
        return {
            field: (form_data.get(field) or '').strip() or None
            for field in DATASET_METADATA_FIELDS
        }

    def update_metadata(self, form_data):
        metadata = self.metadata_from_form(form_data)
        for field, value in metadata.items():
            setattr(self, field, value)
        self.save(update_fields=list(metadata))

    def metadata_form_data(self):
        data = {}
        for field in DATASET_METADATA_FIELDS:
            value = getattr(self, field)
            if field in {'issued', 'modificado'}:
                value = value.strftime('%Y-%m-%d') if value else ''
            else:
                value = value or ''
            data[field] = value
        return data


class Fichero(models.Model):
    id_fichero = models.AutoField(primary_key=True)
    dataset = models.ForeignKey(
        Dataset,
        db_column='id_dataset',
        on_delete=models.CASCADE,
        related_name='ficheros',
    )
    tipo_formato = models.CharField(max_length=20, null=True, blank=True)
    url_datos = models.TextField(null=True, blank=True)
    contenido = models.TextField(null=True, blank=True)
    nombre_archivo = models.CharField(max_length=255, null=True, blank=True)

    class Meta:
        db_table = 'fichero'
        managed = False

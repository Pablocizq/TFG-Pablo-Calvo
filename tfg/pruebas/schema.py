from django.db import connection


def create_legacy_schema():
    connection.ensure_connection()
    connection.connection.executescript(
        """
        CREATE TABLE IF NOT EXISTS usuario (
            id_usuario INTEGER PRIMARY KEY AUTOINCREMENT,
            nombre VARCHAR(100) NOT NULL,
            correo VARCHAR(255) UNIQUE NOT NULL,
            contrasena VARCHAR(255) NOT NULL,
            token_ckan VARCHAR(255),
            gemini_api_key VARCHAR(500)
        );
        CREATE TABLE IF NOT EXISTS dataset (
            id_dataset INTEGER PRIMARY KEY AUTOINCREMENT,
            id_usuario INTEGER NOT NULL REFERENCES usuario(id_usuario) ON DELETE CASCADE,
            nombre VARCHAR(255) NOT NULL,
            fecha_creacion TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            identificador VARCHAR(255),
            titulo VARCHAR(255),
            descripcion TEXT,
            dcat_type VARCHAR(100),
            idioma VARCHAR(50),
            tema VARCHAR(255),
            palabras_clave VARCHAR(255),
            extension_temporal VARCHAR(255),
            extension_espacial VARCHAR(255),
            url_descarga TEXT,
            issued DATE,
            modificado DATE,
            publisher_name VARCHAR(255),
            url_acceso TEXT,
            formato VARCHAR(100),
            licencia VARCHAR(255),
            derechos TEXT,
            descripcion_distribucion TEXT,
            url_metadatos TEXT,
            contenido_metadatos TEXT
        );
        CREATE TABLE IF NOT EXISTS fichero (
            id_fichero INTEGER PRIMARY KEY AUTOINCREMENT,
            id_dataset INTEGER NOT NULL REFERENCES dataset(id_dataset) ON DELETE CASCADE,
            tipo_formato VARCHAR(20),
            url_datos TEXT,
            contenido TEXT,
            nombre_archivo VARCHAR(255)
        );
        """
    )

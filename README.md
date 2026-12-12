# Assistant for ingesting datasets into open data catalogs

This repository contains the Django web application developed for the bachelor's thesis. The CKAN instance used by the project is based on the [official CKAN Docker repository](https://github.com/ckan/ckan-docker). The DCAT plugin was added by installing `ckanext-dcat` in `ckan/Dockerfile` and enabling `dcat` in `CKAN__PLUGINS` in `.env`, while retaining the other configured plugins.

## Requirements

- Python with Django and the project dependencies.
- A running local PostgreSQL instance and a database containing the application schema.
- Docker Desktop with Docker Compose to run CKAN.
- Google Chrome for Selenium acceptance tests.

Django uses a local PostgreSQL server on port `5432` and reads `DB_NAME`, `DB_USER`, and `DB_PASSWORD` from `tfg\.env`. Keep credentials private.

## Run the application

### 1. Create the Django PostgreSQL database (first run only)

Start PostgreSQL, open `psql` as a database administrator, and create a login role and an empty database. Replace the example password with your own:

```sql
CREATE ROLE tfg_user WITH LOGIN PASSWORD 'choose_a_password';
CREATE DATABASE tfg_db OWNER tfg_user ENCODING 'UTF8';
```

Exit `psql`, then from this repository's root folder run the schema script once:

```powershell
cd .\tfg
psql -U tfg_user -d tfg_db -f db.sql
```

Set the matching values in `tfg\.env`:

```dotenv
DB_NAME=tfg_db
DB_USER=tfg_user
DB_PASSWORD=choose_a_password
```

### 2. Start the Django web application

Open PowerShell in this repository's root folder and run:

```powershell
cd .\tfg
python manage.py runserver
```

The application will be available at <http://127.0.0.1:8000>. Keep this terminal open.

### 3. Start CKAN with DCAT

Open another PowerShell terminal and, from this repository's root folder, run:

```powershell
cd ..\..\ckan\ckan-docker-master
docker compose build
docker compose up -d
docker compose ps
```

Building the image is required to include `ckanext-dcat`. Check that the services are running and that `dcat` is included in `CKAN__PLUGINS` in the `.env` file, while preserving the other configured plugins. The instance will be available at <https://localhost:8443>; the browser may warn that the local certificate is self-signed.

To stop CKAN without deleting data persisted in Docker volumes:

```powershell
docker compose down
```

## Run the tests

Run the Django tests from the `tfg` folder:

```powershell
cd .\tfg
python manage.py test web.tests pruebas.desarrollo pruebas.sistema
```

To run only the development or system tests:

```powershell
python manage.py test pruebas.desarrollo
python manage.py test pruebas.sistema
```

Acceptance tests use Behave and Selenium. Install their dependencies if they are not already available:

```powershell
python -m pip install -r pruebas\requirements-test.txt
```

With Chrome installed, run the tests from `tfg`:

```powershell
cd pruebas\aceptacion
python -m behave
```

The CKAN publication scenario requires the CKAN instance to be running. When prompted, enter a CKAN API token and the URL of an organization where you can create datasets, for example `https://localhost:8443/organization/my-organization`. The token is displayed as you type. The test attempts to delete the published dataset when it finishes.
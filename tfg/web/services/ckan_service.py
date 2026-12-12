import requests
import json
import urllib3
from ..models import Usuario

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

CKAN_REQUEST_TIMEOUT = (5, 30)

CKAN_DCAT_MANAGED_EXTRA_KEYS = {
    'dcat_type',
    'language',
    'theme',
    'temporal_start',
    'temporal_end',
    'spatial_text',
    'issued',
    'modified',
    'publisher_name',
}


class CkanClient:
    def __init__(self, user_id=1):
        self.base_url = "https://localhost:8443/api/3/action/"
        self.api_key = self._get_api_token(user_id)

    def _get_api_token(self, user_id):
        return Usuario.objects.filter(pk=user_id).values_list(
            'token_ckan',
            flat=True,
        ).first()

    def _post(self, action, data=None, files=None):
        if not self.api_key:
            raise Exception("No CKAN API Token found for user.")
        
        headers = {'Authorization': self.api_key}
        url = f"{self.base_url}{action}"
        

        try:
            if files:
                response = requests.post(
                    url,
                    data=data,
                    files=files,
                    headers=headers,
                    verify=False,
                    timeout=CKAN_REQUEST_TIMEOUT,
                )
            else:
                response = requests.post(
                    url,
                    json=data,
                    headers=headers,
                    verify=False,
                    timeout=CKAN_REQUEST_TIMEOUT,
                )
                
            response.raise_for_status()
            return response.json()
        except requests.exceptions.RequestException as e:
            error_msg = str(e)
            if hasattr(e.response, 'text'):
                error_msg += f": {e.response.text}"
            raise Exception(f"CKAN API Error: {error_msg}")

    def get_user_organizations(self):

        return self._post("organization_list_for_user", data={"permission": "create_dataset"})

    def create_organization(self, name, description):
        data = {
            "name": name.lower().replace(" ", "-"),
            "title": name,
            "description": description
        }
        return self._post("organization_create", data=data)

    def create_dataset(self, metadata, organization_id):
        data = metadata.copy()
        data['owner_org'] = organization_id
        return self._post("package_create", data=data)

    def update_dataset(self, dataset_id, metadata, organization_id=None):
        current = self._post("package_show", data={"id": dataset_id})
        current_dataset = current.get('result')
        if not isinstance(current_dataset, dict):
            raise Exception("CKAN package_show returned no dataset.")

        existing_extras = current_dataset.get('extras', [])
        data = current_dataset.copy()
        data.update(metadata)
        if 'extras' in metadata:
            retained_extras = [
                extra for extra in existing_extras
                if extra.get('key') not in CKAN_DCAT_MANAGED_EXTRA_KEYS
            ]
            data['extras'] = retained_extras + metadata['extras']
        data['id'] = dataset_id
        if organization_id:
            data['owner_org'] = organization_id
            
        return self._post("package_update", data=data)
    
    def resource_create(self, dataset_id, file_obj, filename, file_format, description=""):
        data = {
            "package_id": dataset_id,
            "name": filename,
            "format": file_format,
            "description": description
        }
        files = {
            'upload': (filename, file_obj)
        }
        return self._post("resource_create", data=data, files=files)

    def resource_upsert_url(self, dataset_id, url, file_format="", description=""):
        response = self._post("package_show", data={"id": dataset_id})
        dataset = response.get("result")
        if not isinstance(dataset, dict):
            raise Exception("CKAN package_show returned no dataset.")

        resource = next(
            (
                item for item in dataset.get("resources", [])
                if item.get("url") == url or item.get("name") == "Descarga externa"
            ),
            None,
        )
        data = {
            "package_id": dataset_id,
            "name": "Descarga externa",
            "url": url,
            "format": file_format,
            "description": description,
        }
        if resource:
            data["id"] = resource["id"]
            return self._post("resource_update", data=data)
        return self._post("resource_create", data=data)

    def get_dataset_dcat_turtle(self, dataset_id):
        response = self._post(
            "dcat_dataset_show",
            data={"id": dataset_id, "format": "ttl"},
        )
        turtle = response.get("result")
        if not isinstance(turtle, str) or not turtle.strip():
            raise Exception("CKAN did not return a Turtle representation.")
        return turtle.encode("utf-8")

    def delete_dataset(self, dataset_id):
        return self._post("package_delete", data={"id": dataset_id})

    def delete_organization(self, organization_id):
        return self._post("organization_delete", data={"id": organization_id})

    def get_organization(self, organization_id):
        return self._post("organization_show", data={"id": organization_id, "include_datasets": True})

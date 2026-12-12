# language: es
Característica: Publicación DCAT en CKAN
  Como usuario con autorización de CKAN
  Quiero publicar un conjunto de prueba
  Para comprobar la publicación y recuperar su representación DCAT

  @requires_ckan
  Escenario: Publicar un conjunto en la instancia local y limpiar el paquete de prueba
    Dado que registro una cuenta de prueba con credenciales CKAN
    Cuando publico un conjunto de prueba en mi organización
    Entonces CKAN devuelve el Turtle publicado con el título del conjunto

# language: es
Característica: Inferencia y exportación Turtle
  Como usuario que prepara un conjunto
  Quiero inferir metadatos y descargar su representación Turtle
  Para revisar el resultado antes de guardarlo

  Escenario: Inferir metadatos de una muestra CSV y guardar el Turtle
    Dado que registro una cuenta de prueba
    Cuando inicio la inferencia con una muestra CSV
    Y genero los metadatos
    Entonces vuelvo al formulario con el título inferido
    Cuando descargo el Turtle
    Entonces el archivo descargado contiene el título inferido
    Cuando guardo el conjunto inferido
    Entonces el conjunto inferido queda persistido

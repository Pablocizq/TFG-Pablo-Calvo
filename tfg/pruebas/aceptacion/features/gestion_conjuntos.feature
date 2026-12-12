# language: es
Característica: Gestión de conjuntos de datos
  Como usuario de la aplicación
  Quiero crear y consultar mis conjuntos
  Para comprobar que los metadatos se guardan asociados a mi cuenta

  Escenario: Registrar una cuenta, guardar un conjunto y rechazar un inicio de sesión incorrecto
    Dado que registro una cuenta de prueba
    Cuando guardo un conjunto con metadatos de prueba
    Entonces el conjunto aparece en mi lista
    Y puedo volver a abrir sus metadatos guardados
    Cuando cierro sesión e intento entrar con una contraseña incorrecta
    Entonces la aplicación muestra un error de autenticación

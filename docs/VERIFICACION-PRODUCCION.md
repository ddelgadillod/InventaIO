# Verificación de un ambiente desplegado (producción)

Se usa después de desplegar producción (INV-69). Con ella se cierran tres casillas pendientes:

- la de INV-69, el despliegue verificado;
- la casilla 3 de la definición de hecho de INV-70, la PWA sin conexión en producción con capturas;
- la casilla 6 de INV-72, Vera verificada en producción.

Sirve igual para staging.

## Qué se necesita

- **Las claves:** un JSON privado `{correo: clave}` con el gerente (`gerente@inventaio.co`) y la administradora de PRINCIPAL (`admin.principal@inventaio.co`) del ambiente. Para staging es `~/.config/inventaio/claves-staging.json`. Nunca se versiona ni se pega en el chat.
- **Un Python con Playwright,** para el paso de la PWA. Puede ser un entorno aparte, con `pip install playwright`; no es una dependencia del proyecto. Si ya hay un Chromium descargado, `CHROME=<ruta>` lo usa sin bajar otro.
- **Lo que se espera del despliegue:** la versión y el commit, para que el humo los compare con `/api/health`.

## Cómo se corre

Desde la raíz del repositorio:

```bash
CHROME=<chromium opcional> python3 scripts/verificar_produccion.py https://<ambiente> \
    --claves ~/.config/inventaio/claves-produccion.json \
    --version 4.0.0 --commit <commit> \
    --python-navegador <python con playwright>
```

Tarda unos 5 minutos. Cada paso deja su salida, y el resumen queda en `evidencias/INV-69/produccion/<fecha>/`: una carpeta privada, porque las capturas y las respuestas muestran cifras del negocio.

## Los tres pasos

| Paso | Script | Qué comprueba |
| --- | --- | --- |
| humo | `scripts/humo_staging.py` | HTTPS y su redirección, la aplicación con sus cabeceras, `/api/health` con la versión y el commit, el login, los datos, las alertas con IA, las compras, el chat de Vera y el 404 |
| guia | `nlp_agent/evaluacion/guia_desplegada.py` | Las 40 preguntas de la guía de la tercera ronda de INV-72, una vez. Pasa con la cita de la sección esperada en al menos el 65 % y la abstención en al menos el 90 %. Así distingue el reordenamiento (staging: 73 % y 100 %) de la búsqueda anterior (57 % y 90 %), por ejemplo si falta el permiso de Titan |
| pwa | `scripts/pwa_sin_conexion.py` | 18 comprobaciones de la aplicación instalable: manifiesto e íconos, instalabilidad según Chrome, lo que se guarda, el Dashboard y las Alertas sin conexión, el menú, Vera, el cambio de persona, el borrado al cerrar sesión y la política de seguridad de contenido |

Con `--omitir <paso>` se salta un paso. El script sale con 1 si alguno falla.

## Después de correrla

1. **Si el paso guia falla por poco,** se repite: con una sola corrida de 30 preguntas, el margen es amplio. Si falla lejos del 65 %, se revisa el permiso de Titan del rol de la máquina (`tofu.sh <ambiente> plan`).
2. **Con los tres pasos en verde,** se marcan las casillas pendientes de INV-69, INV-70 e INV-72, con un comentario que enlace la carpeta de evidencias.
3. **La instalación real en un celular** sigue siendo manual: el ícono, abrir sin la barra del navegador y el modo avión.

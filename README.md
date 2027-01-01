# ish

Prompt, sugerencias por historial, resaltado y gestor opcional de plugins para Zsh. La integración se genera con el propio ejecutable. Las sugerencias funcionan localmente. El gestor de plugins utiliza Git para descargar las fuentes que elijas.

ish reúne en una sola herramienta un prompt con información de Git y versiones de herramientas, sugerencias basadas en el historial, resaltado de comandos y carga opcional de plugins. Está escrito en Blood y se integra con el editor y el completado de Zsh.

## Instalación rápida

Necesitas Zsh, Git, `make` y Blood para compilar. El proyecto se ha comprobado en macOS con Apple Silicon, Zsh 5.9 y Blood 0.0.30.

Desde el directorio del proyecto, compila e instala el ejecutable en `~/.local/bin`.

```sh
make
make install
```

Asegúrate de que `~/.local/bin` esté en tu `PATH` y añade esta línea a tu `~/.zshrc`, después de inicializar mise, los alias y las funciones.

```zsh
eval "$(ish init zsh)"
```

Abre una terminal nueva y comprueba la instalación con `ish version` e `ish doctor`. Conserva tu configuración de `compinit` para seguir usando el completado con Tab.

## Inicio

`make install` admite `PREFIX` y `DESTDIR`. Desde un archivo de distribución puedes copiar el ejecutable a un directorio de tu PATH.

Añade una sola inicialización a `~/.zshrc`, después de las funciones, los alias, los atajos y la activación de mise. Conserva `compinit` y tus opciones de completado. Para evitar que varios widgets compitan por la misma tecla, desactiva las otras integraciones de prompt, resaltado y sugerencias que estés sustituyendo.

```zsh
eval "$(ish init zsh)"
```

Si ya cargas el binario por ruta absoluta, puedes mantener esa línea. Abre una pestaña nueva. La integración ofrece una función `ish` si el programa no está en el PATH. Las pestañas abiertas antes de actualizar conservan el código de integración anterior. La versión 1 usa un socket propio e ignora la ruta heredada `/tmp/ish-$USER.sock`. No modifica el historial existente durante la instalación. Cierra o reinicia las sesiones antiguas antes de limpiar eventos.

## Uso diario

| Acción | Resultado |
| --- | --- |
| Flecha derecha al final | Acepta el texto gris completo |
| Alt+F o Esc y luego F | Acepta la siguiente palabra |
| Sin sugerencia | Conserva la acción previa de la tecla |
| Tab | Usa el completado de Zsh |
| Espacio o tabulador inicial | Omite esa orden en ish y, con las sugerencias activas, en el historial de Zsh |
| `ish-private on` y `ish-private off` | Pausa o reanuda el aprendizaje, la comunicación del editor y el guardado en el historial de Zsh de esta pestaña |
| `ish-private status` | Informa del interruptor local de la pestaña |

La flecha del prompt se pone roja si falla el último comando. La duración aparece a partir de dos segundos. La resolución de alias, funciones, builtins y ejecutables usa el estado de la sesión activa, incluidos los cambios de PATH. El subcomando independiente `ish highlight` no tiene acceso a los alias privados del proceso Zsh.

## Configuración

`ish config init` crea un TOML mínimo sin reemplazar archivos existentes. La ruta predeterminada es `~/.config/ish/config.toml`. Consulta `ish config show` para ver los valores efectivos y `ish config check` para validar. Este ejemplo elige un prompt progresivo y evita un segundo historial persistente.

```toml
[prompt]
theme = "ocean"
format = "directory git_branch git_status docker_context tools duration"
async = true
duration_min_ms = 2000
character = "❯"
success_color = "1;32"
error_color = "1;31"
git_cache_ms = 0
tool_budget_ms = 300

[suggest]
enabled = true
persist = false
bootstrap_history = true
repository = true
max_events = 50000
decay_days = 14

[highlight]
enabled = true
```

- Los temas disponibles son `default`, `minimal`, `ocean` y `plain`. Los valores explícitos sobrescriben el tema. Los colores admiten parámetros ANSI SGR numéricos. `status` añade el código numérico de error al formato.
- `async = true` pinta primero el directorio y la duración. ZLE recibe el prompt completo por una tubería en segundo plano. Se descartan resultados de líneas finalizadas. Está desactivado de forma predeterminada. Las sugerencias y el resaltado siempre usan eventos de ZLE.
- `git_cache_ms = 0` pide datos actuales. En repositorios lentos puedes probar 300. Los cambios sin preparar pueden tardar ese intervalo en verse. El índice, HEAD y las referencias locales invalidan la caché. Los worktrees enlazados y ciertos entornos Git consultan directamente a Git. Para ver solo la rama, quita `git_status` del formato.
- Las versiones de Dart, Node, Python, Bun, Swift y Blood se detectan según los archivos del directorio actual. Se respetan los ejecutables de tu PATH, incluido mise. `tool_timeout_ms` limita cada consulta y `tool_budget_ms` limita el tiempo compartido de las sondas. Las lecturas de archivos tienen su propia latencia.
- `repository = true` agrupa los subdirectorios por raíz Git. Fuera de Git o con la opción desactivada se usa el directorio. Si creas o eliminas una raíz Git, usa `ish daemon reload` para invalidar las rutas guardadas.

## Historial y privacidad

Por compatibilidad, `persist` y `bootstrap_history` están activos inicialmente. Se guarda un registro local en `~/.local/share/ish/events.tsv` con hora, comando anterior, comando y directorio, en texto plano con permisos 0600 al crearlo. El contador auxiliar solo guarda tamaño y número de entradas. El registro se reduce a la ventana configurada cuando supera el doble. No guardes secretos en argumentos de comandos. El filtro de espacios no identifica automáticamente todas las credenciales.

- `persist = false` permite aprender en memoria y omite la lectura y escritura del registro propio. `bootstrap_history = false` omite la importación de Zsh. Si ambas opciones están desactivadas, la recarga descarta lo aprendido en memoria.
- `enabled = false` o `private_mode = true` suspende el aprendizaje y las sugerencias del daemon. El historial de Zsh es independiente. Para evitar que la pestaña guarde comandos en él durante una sesión sensible usa `ish-private on` antes de escribirlos. Al iniciar con `private_mode = true` también se activa ese interruptor local.
- El daemon lee los cambios de configuración en la siguiente petición. Ante errores de lectura o de TOML suspende el historial de ish. Para instalar o retirar hooks, cambiar teclas o cambiar el modo asíncrono, abre una pestaña nueva.
- Se descartan órdenes con blanco inicial. Cada pestaña conserva un identificador de contexto, que deja de ser válido al cambiar la configuración. La importación empareja hora y texto en el historial extendido. Sin marcas de tiempo, el recuento de duplicados por texto es aproximado.
- `ish history clean` muestra solo recuentos. `ish history clean --apply` elimina filas privadas o mal formadas y limpia los campos anteriores privados de forma atómica. Solo afecta a los eventos de ish. Revisa la vista previa y guarda una copia privada si necesitas conservar el original.

## Daemon y diagnóstico

```zsh
ish doctor
ish daemon status
ish daemon reload
ish daemon stop
ish benchmark --runs 50
```

La integración inicia el daemon si lo necesita y puede volver a iniciarlo al editar después de una caída o parada. Para apagar los módulos desactiva sugerencias y resaltado y abre una sesión nueva. `ish stats` reconstruye los recuentos a partir de las fuentes persistentes. `ish daemon status` refleja el proceso activo. El benchmark informa mediana y percentil 95 en microsegundos para el render completo y, con daemon, una consulta combinada con el prefijo `git `. Nunca imprime el texto de las sugerencias.

Se respetan las rutas XDG y las variables `ISH_CONFIG`, `ISH_HISTFILE`, `ISH_EVENTS`, `ISH_SOCKET`, `ISH_PLUGINS_CONFIG`, `ISH_PLUGINS_LOCK` e `ISH_PLUGINS_DIR`. Usa rutas absolutas. El socket vive dentro de `$XDG_RUNTIME_DIR/ish` o de la caché privada `ish/run`. Su directorio requiere permisos 0700. Para perfiles independientes usa sockets distintos.

## Plugins opcionales

```zsh
ish plugin add /ruta/al/repositorio --name ejemplo --source ejemplo.plugin.zsh
ish plugin install
ish plugin status
ish plugin update
ish plugin rollback
```

También se admiten URL Git y `--rev`. Solo instala fuentes de confianza. Cada script se ejecuta dentro de tu shell. El manifiesto está en `~/.config/ish/plugins.toml` y el lock en `~/.local/share/ish/plugins.lock.toml`. La instalación respeta el commit y el script fijados. La actualización prepara versiones independientes antes de publicar un lock nuevo. Un error deja activo el anterior. Se conserva una generación para rollback. Las revisiones anteriores permanecen en disco. La carga verifica origen, HEAD, archivo rastreado y estado del checkout con Git, lo que añade trabajo al inicio por cada plugin. Los cambios se aplican al abrir otra pestaña.

## Verificación y distribución

`make test` realiza análisis, lint y pruebas nativas. `make integration` usa Python 3, Zsh, Git, sockets Unix y pseudoterminales con directorios temporales aislados. `make package` crea en `dist/` un archivo para el sistema y arquitectura actuales, junto con su suma SHA-256. No publica el archivo.

## Licencia

Distribuido bajo la [licencia MIT](LICENSE). Copyright © 2027 Iván Salazar.

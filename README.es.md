<img src="assets/icon.png" width="88" alt="" align="right">

# Dota Chat Translator

**Cada línea del chat de tu partida en tu idioma. Cada respuesta tuya en el suyo.**

Una app para Windows, gratuita y de código abierto, que pone el chat de Dota 2 traducido encima del juego, con el héroe de quien habla junto a cada línea, y traduce lo que escribes antes de que llegue a Dota.

**[⬇ Descargar](../../releases/latest)** &nbsp;·&nbsp; [Puesta en marcha](#puesta-en-marcha) &nbsp;·&nbsp; [En la partida](#en-la-partida) &nbsp;·&nbsp; [Seguridad](#seguridad-y-privacidad) &nbsp;·&nbsp; [Ayuda](#cuando-algo-falla) &nbsp;·&nbsp; [English](README.md)

> **La línea que no cruzamos.** El chat llega por la Game State Integration de Valve y las traducciones se dibujan en una ventana propia. La memoria de Dota nunca se lee ni se escribe, no se inyecta nada y no se lee ni se cambia ningún archivo del juego. Lo único que la app pone en la carpeta de Dota es su propio archivo de configuración de GSI.

![La página Chat en vivo con líneas traducidas](docs/screenshots/live-es.webp)

## El recorrido

```
 Escriben ellos   Dota ──► GSI en 127.0.0.1 ──► traductor ──► línea en el overlay con héroe y color
 Respondes tú     Ctrl+Enter ──► caja de escribir ──► traductor ──► chat de Dota, enviado
```

No hace falta cuenta, suscripción ni clave de API: la traducción funciona desde el primer momento y los servicios de IA son una mejora opcional. Es gratis y seguirá siéndolo. La ventana y el overlay están en español e inglés.

## Puesta en marcha

**Necesitas** Windows 10 u 11, Dota 2 en **ventana sin bordes** o en ventana, y el **entorno de ejecución de Microsoft Edge WebView2**, que dibuja la ventana de la app desde la 2.0. WebView2 viene con Windows 11 y ya está en la mayoría de los PC con Windows 10. Si falta, la app lo avisa y ofrece la página de descarga de Microsoft: instala el componente *Evergreen* y vuelve a abrirla.

**1. Consíguela.** Descarga `DotaChatTranslator.exe` de la [última release](../../releases/latest) y ábrelo. El archivo no está firmado, así que Windows puede decir *«Windows protegió su PC»*: elige **Más información → Ejecutar de todas formas**. [Cómo comprobar el archivo antes](#seguridad-y-privacidad).

**2. Deja que encuentre Dota.** La app localiza tu carpeta de Dota 2 e instala la integración sola. Si no puede, abre Ajustes → Avanzado, indícale la carpeta con **Detectar** o **Examinar…** y pulsa **Instalar integración**.

**3. Prepara el juego.** En los Ajustes → Vídeo de Dota pon el modo de pantalla en **Ventana sin bordes**, porque un overlay no puede ponerse sobre la pantalla completa exclusiva. Si Dota ya estaba abierto, ciérralo y vuelve a abrirlo: solo lee la configuración nueva al arrancar.

**4. Mira la luz.** Empieza cualquier partida (con bots también sirve) y busca el aviso verde *En partida: traduciendo el chat*. En los menús leerás *Dota 2 abierto, fuera de partida*, y no pasa nada: hasta que no hay partida no llega ningún chat.

## En la partida

### Leer

Las traducciones aparecen a la izquierda de la pantalla, encima del chat de Dota. Una línea se dibuja cuando ya llegó su traducción, así no ves filas a medias. Una línea lenta no frena a las demás; ocupa su sitio en el orden del chat cuando está lista.

- **Solo lo que hace falta leer.** La jerga, los nombres y las líneas que ya están en tu idioma no salen en el overlay (el Historial y el chat en vivo sí las tienen). Una traducción fallida se muestra marcada «(sin traducir)». Hay un marcador gris opcional con el texto original para las líneas lentas, desactivado por defecto. Todo está en Ajustes → Overlay.
- **Tu sitio o el de Dota.** Elige posición, anchura y tamaño de letra en Ajustes → Overlay; el estilo de chat sigue siendo como el del juego. O activa *Acoplar al chat de Dota* en Ajustes → Aspecto Dota: el overlay se coloca encima del chat del juego con etiquetas de equipo/todos y colores de jugador, usa una letra del sistema, se desvanece a los 7 segundos aproximadamente y los deslizadores de posición quedan bloqueados. Solo cambia cómo se dibuja nuestro overlay.
- **Acompaña al juego.** El overlay deja pasar los clics, sigue la ventana de Dota (también en un segundo monitor) y se oculta al hacer alt-tab. Seguir y ocultarse se pueden desactivar por separado.
- **Modo en línea (experimental).** Pone cada traducción entre paréntesis detrás de la línea del propio juego. La posición es una estimación que puedes ajustar con dos deslizadores.
- **Silenciar a alguien.** La página En vivo lista a los diez jugadores por color, cada uno con un botón de silencio. Las líneas de un jugador silenciado no se traducen, muestran ni guardan hasta la siguiente partida. Para dejar de verlas también en el chat de Dota, siléncialo en Dota.

### Responder

Pulsa **Ctrl+Enter** para el chat de equipo o **Ctrl+Mayús+Enter** para el de todos, escribe y pulsa **Enter**. La app traduce, abre el chat de Dota, pega y envía. **Esc** cancela. Puedes elegir otro idioma en la caja o dejar que la app averigüe el de tu equipo. Los atajos y el envío automático están en Ajustes → Traducción → Escribir desde el juego; también puedes escribir en la app y pegar a mano.

- Los atajos usan `RegisterHotKey`, la función estándar de Windows, y solo están ocupados **mientras Dota 2 tiene el foco**, así otros programas conservan esas teclas. No hay ganchos de teclado y la app no lee lo que escribes en el juego.
- Las teclas (Enter, Ctrl+V) solo se simulan en el momento de enviar tu mensaje. Antes de cada una, la app comprueba que la misma ventana de Dota siga delante. Si el foco cambió mientras traducía, no se envía nada a otro sitio y la traducción queda en tu portapapeles; si no, se restaura tu portapapeles.

### Quién habla: imágenes de héroe y nombres

Cada línea del overlay puede llevar el retrato del héroe de quien habla junto a su color de jugador.

En una partida en la que juegas, la información de Dota solo nombra tu héroe (como espectador puede nombrar a todos), y la imagen descargada de un héroe nombrado se usa directamente. Para los demás la app trabaja con tu pantalla:

1. **Primero la barra superior.** Copia la casilla de ese jugador (van en orden de puesto). Con *Descargar imágenes de héroe limpias* activado y una coincidencia clara, muestra la imagen nítida descargada y ahí termina.
2. **Después la línea del chat.** Si no hubo coincidencia o no hubo casilla, copia el retrato de la última línea del chat, solo cuando el color del nombre es el de ese jugador, y vuelve a poner la imagen descargada si coincide con claridad.
3. **Si no**, muestra la copia tal cual: la de la línea del chat o, en su defecto, la de la barra superior. Con las descargas desactivadas es simplemente la copia de la barra superior o, si falta, la de la línea del chat.

Para no leer la pantalla una y otra vez, pasado el cuerno la imagen se conserva durante el resto de la partida: en el acto cuando coincidió con claridad con una descargada, o, si es una copia simple, cuando dos copias en color hechas con unos segundos de diferencia se ven iguales. Si tu overlay tapa la casilla de un jugador (o Dota no está delante), se usa la última copia buena de esa partida. Cuando la barra superior falla, `app.log` dice por qué.

- *Descargar imágenes de héroe limpias* (activado por defecto) baja una vez la imagen de cada héroe del servidor público de imágenes de Valve (`cdn.cloudflare.steamstatic.com`) a la carpeta propia de la app. En cada arranque se descargan en segundo plano las que faltan, y un héroe que GSI nombre se pide en ese momento. La tarjeta tiene **Reintentar**, una guía de descarga manual y un botón que copia la lista de las que faltan. Si lo desactivas no se descarga nada.
- *Leer el nombre del jugador en la línea del chat* (experimental, desactivado por defecto) lee el nombre de color con el reconocimiento de texto de Windows, solo mientras Dota está delante. Necesita los paquetes opcionales `winrt-*`; sin un nombre legible verás el héroe de GSI o el color del puesto.
- ¿Retratos cortados o equivocados (ultrapanorámica, 4:3, algunas partidas de evento)? Ajustes → Overlay → **Calibrar retratos** hace una foto de tu barra superior y te deja alinear con ella las diez casillas, viendo el resultado al momento.

### Chat de voz (experimental, opcional)

Activa Ajustes → Voz → *Transcribir el chat de voz de Dota*. Whisper escribe en tu propio PC lo que se habla en el audio de Dota, y se traduce. El audio se toma solo de `dota2.exe`; para escuchar el chat de voz de Discord o Steam, activa *Depuración para desarrolladores* en la misma pestaña (esa elección nunca se guarda). Marca los idiomas que no quieras traducir. También verás lo que dicen los héroes, mientras que el locutor y el texto que Whisper se inventa con el ruido de fondo se filtran.

**Qué se descarga.** Las bibliotecas del motor vienen dentro del EXE y se descomprimen la primera vez que activas la voz. El modelo Whisper se descarga aparte. Las bibliotecas CUDA de NVIDIA solo se bajan si *Usar aceleración de GPU NVIDIA* está activado y se detecta un controlador NVIDIA; desactivado, todo funciona con la CPU. Antes de descargar un modelo o CUDA, la app consulta los tamaños publicados y te pide confirmación, con cada parte y el total. El motor Whisper, las bibliotecas NVIDIA, el modelo Turbo y el modelo Small tienen cada uno su botón **Instalar / Desinstalar**, y **Abrir carpeta de voz** muestra dónde están.

| Modelo | Memoria que pide | Elígelo cuando |
|---|---|---|
| Turbo | unos 2 GB de VRAM libre (unos 1,6 GB de RAM en CPU) | tienes una gráfica NVIDIA con margen |
| Small | alrededor de 1 GB | no tienes GPU NVIDIA o el juego necesita la potencia |

## La ventana de la app

Una ventana oscura tipo cristal con Inicio, Chat en vivo, Historial, Ajustes y Acerca de. Sustituyó a la ventana anterior a la 2.0 y no se puede volver a ella.

| | |
|---|---|
| ![Página de inicio con el estado de la conexión](docs/screenshots/home-es.webp) | ![Página del historial](docs/screenshots/history-es.webp) |
| **Inicio:** estado de la conexión y de la integración. | **Historial:** todo lo traducido, guardado en tu PC. |

El **Historial** guarda tus mensajes solo cuando de verdad se enviaron. Se lee como un chat (lo más nuevo abajo, siguiendo las líneas nuevas mientras estés ahí), pone un encabezado *ID de partida* antes de cada partida y permite buscar, filtrar por partida y exportar a CSV.

![Ajustes, pestaña Overlay](docs/screenshots/settings-es.webp)

![Los trece temas de color](docs/screenshots/themes-es.webp)

**Temas.** Quédate con el dorado y rojo Dota por defecto o elige uno de doce basados en The International, cada uno con su propio fondo y dos colores de acento (Ajustes → General). El espaciado del chat es compacto (por defecto) o cómodo.

<sub>Las capturas usan un chat de ejemplo.</sub>

**Cómo se comporta**

- Barra de título propia: arrastra para mover, doble clic para maximizar. Para la de Windows, usa Ajustes → General → *Usar la barra de título de Windows* (en el siguiente arranque).
- La **X** la oculta en la bandeja (clic derecho en el icono para abrirla o salir; se desactiva en Ajustes → General). **Salir**, al pie de la barra lateral, pide dos clics y cierra del todo.
- Si la abres otra vez, vuelve la ventana que ya estaba en marcha en vez de dar error.
- Cuando hay una release nueva en GitHub ofrece instalarla (mira en [privacidad](#seguridad-y-privacidad) el límite mientras el repositorio sea privado).

## Traducción

| Motor | Qué necesitas | Conviene saber |
|---|---|---|
| Google Translate (por defecto) | nada | gratis; MyMemory toma el relevo si se limita |
| ChatGPT, con tu plan | **Iniciar sesión con ChatGPT**, cuenta Plus o Pro | sin clave; gasta el uso de tu plan, que puedes topar en *Gestionar uso*; las cuentas gratuitas no pueden |
| OpenRouter | **Conectar con OpenRouter**, o una clave | |
| Gemini | clave de API | tiene plan gratuito; las líneas cercanas se envían juntas |
| Groq | clave de API | tiene plan gratuito; el más rápido |
| Claude, ChatGPT, DeepSeek, Mistral, Grok | clave de API | |
| Tu servidor propio o local (Ollama, LM Studio…) | su dirección | un modelo local comparte la gráfica con el juego |

Para cambiar: Ajustes → Traducción → *Motor de traducción*, pulsa **Conseguir clave** y pégala (cada servicio guarda la suya, cifrada con tu usuario de Windows) y después **Probar** para ver el modelo usado y cuánto tardó. El modelo se elige solo y puedes escribir otro. Si el servicio falla o se queda sin cuota, Google Translate toma el relevo.

A un motor de IA se le dice que es chat de Dota y ve los últimos mensajes, así el resultado suena como lo escribiría un jugador, y distingue el español de España del latinoamericano.

**Común a todos los motores**

- Lee en más de 30 idiomas. Lo que envías puede salir en un idioma que tú fijes o en el que esté usando tu equipo.
- Un glosario de Dota incluido hace que `мид`, `варды`, `axe ult` o `肉山` signifiquen lo que quiere decir un jugador (inglés, español, ruso y chino), y desarrolla atajos de chat como `xq`, `щас` o `idk` antes de traducir. Amplíalo con tu propio `glossary.json`.
- Tu lista de «mensajes que no se traducen» se aplica primero. Después, una comprobación sin conexión evita que salgan a la red las líneas que ya están en tu idioma (Ajustes → Traducción → Detección de idioma local: fastText, CLD3 o desactivada).

## Seguridad y privacidad

| La app sí | La app nunca |
|---|---|
| recibe el chat y los datos de partida por la GSI de Valve en `127.0.0.1` | lee ni escribe la memoria de Dota, ni inyecta código |
| añade un archivo de configuración GSI a la carpeta `cfg` de Dota | lee ni cambia ningún archivo del juego |
| dibuja una ventana de overlay aparte que deja pasar los clics | engancha el juego ni tu teclado |
| copia partes pequeñas de la pantalla (retratos, nombres) y, con la voz activada, el audio de Dota | envía tu pantalla o tu audio a ningún sitio |
| lista los procesos en marcha para encontrar el audio de Dota (solo voz) | abre el proceso de Dota para leerlo |

Este proyecto **no está afiliado ni respaldado por Valve**.

**VAC y baneos:** la app se apoya en la GSI de Valve y en ventanas, captura de pantalla y audio y pulsaciones de teclas al enviar, todo normal de Windows. Nadie puede prometer cómo trata Valve las herramientas de terceros: úsala bajo tu responsabilidad.

**Qué sale de tu PC**

| Datos | Van a | Cuándo |
|---|---|---|
| Texto de las líneas del chat, de la voz transcrita y de lo que escribes | Google Translate / MyMemory, o el servicio de IA que configures | al traducir (algunos planes gratuitos, como el de Gemini, pueden usar los textos para mejorar sus modelos) |
| Peticiones de imágenes de héroe | servidor de imágenes de Valve | mientras *Descargar imágenes de héroe limpias* esté activado |
| Comprobación de versión | API de GitHub Releases | al arrancar; se puede desactivar |
| Descargas de los componentes de voz | PyPI y Hugging Face | solo cuando instalas partes de voz |

Sin telemetría y sin cuentas nuestras. Los nombres de jugador y de héroe de GSI solo se muestran y nunca se envían a un traductor. La voz se transcribe en tu PC. Los retratos, el historial y los ajustes se quedan en tu PC. WebView2 es un componente de Windows y sus datos de diagnóstico siguen tu ajuste de datos de diagnóstico de Windows.

> Mientras este repositorio sea privado, la app no puede leer sus releases de forma anónima, así que instala las actualizaciones a mano. Una actualización automática solo se aplica desde una release accesible con su suma SHA-256 publicada.

**Por qué pueden quejarse Windows o un antivirus.** El EXE no lleva firma de pago y los análisis heurísticos desconfían del empaquetado en un único archivo de PyInstaller, así que hay falsas alarmas. Tres formas de comprobarlo tú: ejecuta `Get-FileHash .\DotaChatTranslator.exe` en PowerShell y compáralo con el `SHA256SUMS.txt` de la release; mira cómo [el flujo de publicación](.github/workflows/release.yml) lo compila desde este código; o [compílalo tú](#compilar-y-colaborar).

## Tus archivos

Todo está en `%APPDATA%\DotaChatTranslator\` (Ajustes → General → *Abrir la carpeta de datos*).

| Archivo | Qué es |
|---|---|
| `config.json` | tus ajustes |
| `history.db` | el historial (SQLite), con el nombre de quien habla, no el héroe; los nombres se desactivan en Ajustes → General → *Guardar el nombre del jugador en el historial* |
| `glossary.json` | opcional: tu propia jerga, mismo formato que [`app/glossary.json`](app/glossary.json) |
| `app.log` | el registro; adjúntalo al informar de un error |
| `hero_art\` | imágenes de héroe descargadas |
| `voice\` | opcional: motor de voz, modelos, bibliotecas NVIDIA |
| `webview\` | datos propios de WebView2 para la ventana |
| `titlebar.pending` | solo existe mientras la ventana arranca con su barra de título propia |

**Desinstalar:** pulsa Inicio → **Quitar integración** (borra el archivo que la app añadió al `cfg` de Dota) y después borra el EXE y la carpeta `%APPDATA%\DotaChatTranslator`.

## Cuando algo falla

<details><summary>La ventana no se abre</summary>

Instala el **entorno WebView2** *Evergreen*, vuelve a abrir la app y mira `app.log`.
</details>

<details><summary>La barra superior de la ventana falta o se comporta raro</summary>

Activa Ajustes → General → *Usar la barra de título de Windows* y reinicia la app. Si no puedes llegar a Ajustes, ciérrala y pon `"native_titlebar": true` dentro de `"webui"` en `config.json`.
</details>

<details><summary>Tarda en arrancar</summary>

El EXE se descomprime en cada arranque y el antivirus puede revisar los archivos. Las líneas `startup:` de `app.log` cronometran cada paso; inclúyelas al informar.
</details>

<details><summary>Se queda en <i>Esperando a Dota 2</i></summary>

Reinicia Dota 2 después de instalar la integración y revisa la carpeta en Ajustes → Avanzado.
</details>

<details><summary>Ctrl+Enter no hace nada</summary>

Dota 2 tiene que ser la ventana con el foco. Ajustes → Traducción → Escribir desde el juego indica si otro programa ya tiene el atajo.
</details>

<details><summary>No hay overlay</summary>

Pon Dota en **Ventana sin bordes** y comprueba que *Mostrar overlay en el juego* está activado.
</details>

<details><summary>El chat de voz no se transcribe</summary>

Ajustes → Voz debería decir *Escuchando a Dota 2*. Comprueba que el idioma no está marcado en *No traducir estos idiomas*.
</details>

<details><summary>Las líneas salen sin traducir</summary>

Algún servicio gratuito puede estar limitando peticiones; la app pasa a otro. `app.log` muestra lo que pasó.
</details>

<details><summary><i>No se pudo abrir el puerto 53123</i></summary>

Otra copia u otro programa ocupa el puerto. Cámbialo en Ajustes → Avanzado → Puerto local y pulsa **Instalar integración** otra vez.
</details>

## Límites conocidos

- Solo Windows, con Dota 2 en ventana sin bordes o en ventana.
- Los eventos de chat de GSI identifican a quien habla por su puesto de jugador. Cuánto más cuenta la información (jugador y héroe) depende del modo: jugando, normalmente solo tú; como espectador, quizá todos.
- Los retratos tomados de la pantalla necesitan la barra superior visible, están calibrados para 16:9 y pueden faltar en partidas de evento que colocan la barra de otra forma.
- Los servicios de traducción gratuitos no son oficiales: buenos, no perfectos, y pueden cambiar o limitar su uso en cualquier momento.

## Por dentro

<details><summary>La información de GSI</summary>

Los overlays de partidas y las apps complementarias se apoyan en esta misma información. Un único archivo de configuración va a `dota 2 beta/game/dota/cfg/gamestate_integration/` y desde entonces Dota manda JSON a `127.0.0.1`. El receptor solo escucha en tu propio PC (loopback), acepta peticiones POST con JSON de tamaño limitado y pide las secciones `provider`, `map`, `player`, `hero` y `events`. El primer envío al arrancar, y el de cada partida nueva, sirve de referencia para no repetir eventos antiguos. Los duplicados se eliminan por partida.
</details>

<details><summary>De una línea al overlay</summary>

Las líneas se traducen en paralelo y se escriben en el Historial en el orden del chat. Google (con MyMemory detrás) cambia de proveedor durante unos minutos cuando le limitan. Con Gemini, las líneas que llegan juntas van en un solo lote numerado, con hasta dos lotes a la vez (`gemini_batch_workers`); una petición sin respuesta falla pronto y se reintenta una vez dentro del plazo del mensaje. Una fila que falta o viene mal se resuelve por separado, sin mover nunca una traducción a la línea de otro. Los demás servicios de IA reciben una petición por mensaje. Si un proveedor está en pausa o atascado, las líneas pasan por Google. El trabajo de más de diez segundos se descarta y se muestra el chat original.
</details>

<details><summary>La ventana, el overlay y la voz</summary>

La ventana es una página incluida en la app y dibujada por WebView2: sin servidor web, y la página no puede hacer peticiones de red. Permanece oculta hasta que está dibujada y entonces pasa al frente (sin quitarle el foco a Dota). El overlay, la caja de escribir y el calibrador son ventanas nativas aparte. La voz usa el «process loopback» de Windows (sin tarjetas de sonido virtuales); Silero VAD recorta las frases habladas para Whisper.
</details>

Más (en inglés): [límites de seguridad](docs/SECURITY_BOUNDARIES.md) · [auditoría de seguridad](docs/SAFETY_AUDIT.md) · [pruebas](TESTING.md) · [dependencias](DEPENDENCIES.md) · [hoja de ruta](ROADMAP.md) · [cambios](CHANGELOG.md)

## Compilar y colaborar

Windows y **Python 3.13** (el motor de voz se compila para esa versión).

```powershell
git clone https://github.com/Glodar/DotaOverlayTranslator-GSI.git
cd DotaOverlayTranslator-GSI
py -m pip install -r requirements.txt
py -m pip install -r requirements-voice.txt  # solo para usar la voz desde el código
py run.py            # ejecutar
.\build.bat          # dist\DotaChatTranslator.exe, con el paquete de voz dentro
```

El mapa de los archivos está en el [README en inglés](README.md).

**Publicar:** pon `__version__` en `app/__init__.py`, anota en `CHANGELOG.md`, haz commit y después `git tag vX.Y.Z && git push origin vX.Y.Z`. GitHub Actions compila el EXE y lo publica con su suma de comprobación. Para una compilación de prueba: **Actions → Build & Release → Run workflow** (el EXE solo se adjunta a esa ejecución).

**Se agradecen las aportaciones**, sobre todo jerga de tu idioma ([`app/glossary.json`](app/glossary.json)) y traducciones de la interfaz: añade el idioma a `STRINGS` en [`app/i18n.py`](app/i18n.py), a `STR` en [`app/webui/i18n.js`](app/webui/i18n.js) y a `UI_LANGS` en [`app/uischema.py`](app/uischema.py) y ejecuta `py tools/gen_webui_data.py`.

## Licencia y agradecimientos

[MIT](LICENSE). La idea de un overlay traductor de chat basado en GSI se inspiró en [dota-translator de Rucerdo](https://github.com/Rucerdo/dota-translator).

Dota 2 es una marca registrada de Valve Corporation. Este proyecto no está afiliado a Valve.

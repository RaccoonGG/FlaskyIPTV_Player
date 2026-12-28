"""Interface texts (es / en) and the list of translation languages."""

# Translation languages (Google Translate code, native name)
LANGUAGES = [
    ("es-ES", "Español (España)"), ("es-419", "Español (Latinoamérica)"), ("en", "English"), ("ru", "Русский"), ("zh-CN", "中文 (简体)"), ("zh-TW", "中文 (繁體)"),
    ("pt", "Português"), ("uk", "Українська"), ("de", "Deutsch"), ("fr", "Français"), ("it", "Italiano"),
    ("pl", "Polski"), ("tr", "Türkçe"), ("ko", "한국어"), ("ja", "日本語"), ("th", "ไทย"), ("vi", "Tiếng Việt"),
    ("id", "Bahasa Indonesia"), ("tl", "Filipino"), ("ms", "Bahasa Melayu"), ("ar", "العربية"), ("fa", "فارسی"),
    ("he", "עברית"), ("el", "Ελληνικά"), ("ro", "Română"), ("cs", "Čeština"), ("hu", "Magyar"), ("sv", "Svenska"),
    ("fi", "Suomi"), ("bg", "Български"), ("sr", "Српски"), ("kk", "Қазақ"), ("hi", "हिन्दी"),
]
LANG_NAMES = dict(LANGUAGES)


def lang_label(code: str) -> str:
    return f"{LANG_NAMES.get(code, code)} ({code})"


def lang_from_label(label: str) -> str:
    return label.rsplit("(", 1)[-1].rstrip(")") if "(" in label else label


UI_LANGS = [("es", "Español"), ("en", "English")]

STRINGS = {
    "es": {
        "nav_home": "Inicio", "nav_live": "Chat en vivo", "nav_history": "Historial", "nav_settings": "Ajustes",
        "status_waiting": "Esperando a Dota 2", "status_connected": "En partida: traduciendo el chat",
        "status_no_match": "Dota 2 abierto, fuera de partida",
        "status_no_gsi": "Integración no instalada",
        # inicio
        "home_title": "Inicio",
        "card_dota": "Dota 2", "card_connection": "Conexión", "card_session": "Esta sesión",
        "dota_not_found": "No encontrado. Indica la carpeta en Ajustes.",
        "gsi_installed": "Integración instalada ✓", "gsi_not_installed": "Integración no instalada",
        "install": "Instalar integración", "uninstall": "Quitar integración",
        "conn_waiting": "Dota 2 no está abierto.\nÁbrelo y entra en una partida para empezar a traducir el chat.",
        "conn_no_match": "Entra en una partida para empezar a traducir el chat.\n(Si acabas de instalar la "
                         "integración, reinicia Dota 2.)",
        "conn_ok": "Recibiendo el chat de la partida", "match": "Partida",
        "session_in": "Mensajes traducidos", "session_out": "Mensajes enviados",
        "quick_title": "Traducción",
        "translate_to": "Traducir el chat a", "send_in": "Traducir mis mensajes a",
        "auto_team": "Automático (idioma del equipo)",
        "sw_overlay": "Mostrar overlay en el juego",
        "sw_original": "Mostrar el texto original",
        "tips_title": "Antes de jugar",
        "tips": "• Pon Dota 2 en «Ventana sin bordes» (Ajustes → Vídeo). En pantalla completa el overlay no se ve.\n"
                "• Tras instalar la integración, reinicia Dota 2 una vez.\n"
                "• Para escribir a tu equipo en su idioma: en Dota pulsa Ctrl+Enter (Ctrl+Shift+Enter para todos), "
                "escribe y pulsa Enter: se traduce y se envía solo.",
        # chat en vivo
        "live_title": "Chat en vivo", "clear": "Limpiar",
        "live_empty": "Aquí aparecerán los mensajes del chat de Dota 2 y sus traducciones.\n",
        "compose_placeholder": "Escribe tu mensaje para el equipo…", "compose_btn": "Traducir y copiar",
        "compose_hint": "Se traduce al idioma de tu equipo y se copia: pégalo en el chat de Dota con Ctrl+V. Aparecerá en la lista cuando lo envíes.",
        "compose_working": "Traduciendo…", "compose_done": "✓ Copiado ({lang}): {text}   →  pégalo en Dota con Ctrl+V",
        "compose_sent": "✓ Traducción pegada en Dota.",
        "compose_send_not_sent": "No se envió: Dota ya no está en primer plano. La traducción sigue en el portapapeles (Ctrl+V).",
        "you": "Tú", "test": "Prueba", "ch_all": "Todos", "ch_team": "Aliados",
        "metadata_fallback": "puesto estimado",
        # colores
        "blue": "Azul", "teal": "Turquesa", "purple": "Morado", "yellow": "Amarillo", "orange": "Naranja",
        "pink": "Rosa", "olive": "Oliva", "light_blue": "Celeste", "green": "Verde", "brown": "Marrón",
        # historial
        "history_title": "Historial", "search": "Buscar…", "all_matches": "Todas las partidas",
        "practice": "Práctica / bots", "match_id_label": "ID de partida:", "refresh": "Actualizar", "export": "Exportar CSV",
        "delete_all": "Borrar todo", "confirm_delete": "¿Borrar todo el historial? No se puede deshacer.",
        "exported": "Exportado: {path}", "col_time": "Fecha", "col_match": "Partida", "col_dir": "Tipo",
        "col_channel": "Canal", "col_player": "Jugador", "col_name": "Nombre", "col_lang": "Idioma", "col_original": "Original",
        "col_translated": "Traducción", "dir_in": "Recibido", "dir_out": "Enviado", "dir_test": "Prueba",
        "history_off": "El historial está desactivado en Ajustes.",
        # ajustes
        "settings_title": "Ajustes",
        "sec_general": "General", "ui_lang": "Idioma de la aplicación", "restart_note": "(requiere reiniciar la app)",
        "sw_history": "Guardar historial de conversaciones",
        "sw_save_names": "Guardar el nombre del jugador en el historial",
        "open_data": "Abrir carpeta de configuración", "open_folder_failed": "No se pudo abrir la carpeta {path}: {err}",
        "sec_translation": "Traducción", "fallback_lang": "Si es automático y aún no hay datos, usar",
        "sw_skip_same": "No mostrar mensajes que ya están en mi idioma",
        "ignore_list": "Mensajes que no se traducen (separados por comas)",
        "sec_overlay": "Overlay", "ov_x": "Posición horizontal", "ov_y": "Posición vertical (borde inferior)",
        "ov_width": "Ancho", "ov_font": "Tamaño de letra", "ov_seconds": "Segundos en pantalla",
        "ov_lines": "Líneas máximas", "preview": "Vista previa",
        "ov_follow_dota": "Ajustar el overlay a la ventana de Dota 2",
        "ov_hide_unfocused": "Ocultar el overlay cuando Dota no esté en primer plano",
        "ov_preset": "Distribución del overlay", "ov_custom": "Personalizada",
        "ov_top_left": "Arriba a la izquierda", "ov_top_right": "Arriba a la derecha",
        "ov_middle_left": "Centro a la izquierda", "ov_middle_right": "Centro a la derecha",
        "ov_bottom_left": "Abajo a la izquierda", "ov_bottom_right": "Abajo a la derecha",
        "ov_layout_scope": "La posición y el ancho se guardan por resolución de Dota 2.",
        "sec_dota": "Dota 2", "dota_folder": "Carpeta de Dota 2", "browse": "Examinar…", "detect": "Detectar",
        "gsi_port": "Puerto local", "invalid_folder": "Esa carpeta no parece de Dota 2 (debe contener game/dota/cfg).",
        "installed_ok": "Integración instalada. Reinicia Dota 2 para activarla.",
        "preview_src_1": "ve mid, estoy en offlane", "preview_src_2": "Empujemos la torre",
        "conn_auth_mismatch": "Dota 2 envía datos con una integración antigua (sin la clave actual).\nReinicia Dota 2 para que cargue la integración nueva.",
        "conn_restart_dota": "Integración actualizada.\nReinicia Dota 2 para que cargue la configuración nueva.",
        "uninstalled_ok": "Integración quitada.",
        "saved": "Guardado",
        # errores
        "err_port": "No se pudo abrir el puerto {port}. ¿Ya hay otra copia de la app abierta?",
        "err_webview2": "Dota Chat Translator necesita Microsoft Edge WebView2 para dibujar su ventana, y no está "
                        "instalado.\n\n¿Abrir ahora la página de descarga de Microsoft? Instala el componente "
                        "«Evergreen» y vuelve a abrir la app.",
        "err_window": "No se pudo abrir la ventana: {err}\n\nLos detalles están en el archivo de registro:\n{path}",
        # escribir desde el juego
        "sec_compose": "Escribir desde el juego",
        "compose_desc": "Pulsa el atajo en Dota: aparece una caja encima del juego, escribes, eliges idioma si quieres "
                        "otro y pulsas Enter. Se traduce, se pega en el chat de Dota y se envía. Esc cancela. "
                        "Usa atajos nativos de Windows: la app no intercepta ninguna otra tecla.",
        "sw_compose": "Activar la caja de escribir con atajo", "compose_hk_team": "Atajo: escribir al equipo",
        "compose_hk_all": "Atajo: escribir a todos", "sw_autosend": "Enviar automáticamente (si no, solo lo pega)",
        "apply": "Aplicar", "compose_hk_ok": "✓ Atajos activos",
        "compose_hk_failed": "✗ Otro programa ya usa: {keys}. Elige otra combinación.",
        "box_placeholder": "Escribe tu mensaje…", "box_hint": "Enter: traducir y enviar   ·   Esc: cancelar",
        # motor de traducción
        "engine": "Motor de traducción", "engine_google": "Google Translate (gratis, sin cuenta)",
        "ai_help": "La IA traduce como hablaría un jugador y entiende la jerga y el contexto de la partida. Pega la "
                   "clave de API del servicio (se guarda cifrada con tu usuario de Windows). Si falla o se acaba la "
                   "cuota, se usa Google Translate automáticamente. Gemini y Groq tienen plan gratuito; Groq es el "
                   "más rápido. Nota: algunos planes gratuitos pueden usar los textos para mejorar sus modelos.",
        "ai_key": "Clave de API", "ai_key_optional": "Clave (opcional)", "ai_model": "Modelo",
        "ai_model_auto": "automático ({hint})", "ai_base_url": "Dirección del servidor",
        "ai_get_key": "Conseguir clave", "ai_test": "Probar", "ai_saved": "Guardado.",
        "ai_testing": "Probando…", "ai_ok": "✓ Funciona con {model} ({secs} s): «{sample}» → «{out}»",
        "ai_fail": "✗ No funciona: {err}", "ai_no_key": "Pega primero tu clave.",
        "ai_key_unreadable": "La clave guardada no se puede leer en este PC. Escríbela de nuevo.",
        "ai_sample": "керри не фармит, пушим топ",
        "ai_plan_help": "Usa tu suscripción ChatGPT Plus o Pro, sin clave de API: inicias sesión en el navegador y das "
                        "permiso a la app. Cuenta para los límites de tu plan (puedes ponerle un tope a esta app en "
                        "«Gestionar uso»). Las cuentas gratuitas de ChatGPT no pueden usarlo. La app no ve tus "
                        "conversaciones. Si se acaba el límite, se usa Google Translate.",
        "engine_chatgpt_plan": "ChatGPT · tu plan Plus/Pro (sin clave)",
        "ai_account": "Cuenta", "ai_login_chatgpt": "Iniciar sesión con ChatGPT", "ai_logout": "Cerrar sesión",
        "ai_logged_as": "✓ Conectado{email}", "ai_not_logged": "Sin sesión iniciada",
        "ai_login_wait": "Acepta en la ventana del navegador que se ha abierto…", "ai_cancel": "Cancelar",
        "ai_login_ok": "✓ Listo. Pulsa «Probar» para comprobarlo.", "ai_login_fail": "✗ No se pudo conectar: {err}",
        "ai_need_login": "Inicia sesión primero.", "ai_usage_page": "Gestionar uso",
        "ai_connect_openrouter": "Conectar con OpenRouter",
        "ai_connected_key": "✓ Conectado: OpenRouter ha creado una clave para la app y se ha guardado.",
        # voz
        "voice": "Voz", "dir_voice": "Voz", "sec_voice": "Chat de voz (experimental)",
        "sw_voice": "Transcribir el chat de voz de Dota",
        "voice_desc": "Pasa a texto todo lo que se habla en el audio de Dota y lo traduce. Funciona en tu PC con "
                      "Whisper (sin enviar audio a internet) y solo escucha a dota2.exe, no a Discord ni al resto del "
                      "equipo. Incluye también las frases de los héroes. El motor de voz viene incluido en el EXE; solo se instalan localmente sus bibliotecas y se descarga el modelo (y, si procede, CUDA).",
        "voice_model": "Modelo", "voice_model_turbo": "Turbo · mayor calidad",
        "voice_model_small": "Small · menor consumo",
        "voice_use_gpu": "Usar aceleración de GPU NVIDIA (requiere controlador NVIDIA; si falta, se usará CPU)",
        "voice_btn_install": "Instalar", "voice_btn_uninstall": "Desinstalar",
        "voice_btn_installing": "Instalando…", "voice_btn_removing": "Eliminando…",
        "voice_requirements": "Obligatorio: el motor Whisper y al menos un modelo (Turbo o Small). Opcional: las bibliotecas NVIDIA, solo para la aceleración por GPU. Turbo (la mejor precisión) necesita unos {turbo_vram} GB de VRAM libre en la GPU, o unos {turbo_ram} GB de RAM en la CPU, donde es lento. Small necesita unos {small_vram} GB de VRAM o de RAM. El juego también usa VRAM.",
        "voice_st_transcribing": "Transcribiendo una frase…", "voice_device_cpu": "CPU", "voice_device_cuda": "GPU",
        "voice_last_heard": "Última frase ({lang}): {text}", "voice_last_ignored": "Ignorada ({reason}): {text}",
        "voice_model_not_installed": "{name} todavía no está instalado, así que no se cambió el modelo.\n\n¿Instalarlo ahora?",
        "voice_tag_engine": "Obligatorio", "voice_tag_cuda": "Opcional · solo para la aceleración por GPU",
        "voice_tag_turbo": "Obligatorio (al menos un modelo)", "voice_tag_small": "Obligatorio (al menos un modelo)",
        "voice_gpu_needs_libs": "La aceleración por GPU necesita las bibliotecas NVIDIA, que todavía no están instaladas.\n\n¿Instalarlas ahora? (La voz sigue funcionando con la CPU hasta que estén instaladas.)",
        "voice_btn_install_missing": "Instalar todo lo necesario", "voice_open_folder": "Abrir carpeta de voz",
        "voice_busy": "Espera a que termine la descarga o eliminación de voz en curso.",
        "voice_comp_engine": "Motor Whisper", "voice_comp_cuda": "Bibliotecas NVIDIA (para la GPU)",
        "voice_comp_turbo": "Modelo Turbo", "voice_comp_small": "Modelo Small",
        "voice_comp_ready": "Instalado · {size}", "voice_comp_missing": "No instalado",
        "voice_comp_missing_engine": "No instalado · incluido en el EXE, se copia localmente",
        "voice_comp_missing_cuda": "No instalado · solo hace falta para la aceleración por GPU",
        "voice_comp_missing_model": "No instalado · se descarga de Hugging Face",
        "voice_comp_no_driver": "No se detectó el controlador NVIDIA: la aceleración por GPU no está disponible en este PC",
        "voice_cancel": "Cancelar",
        "voice_st_not_installed": "Motor de voz no instalado.",
        "voice_st_installed": "Todo lo necesario está instalado. La traducción de voz está desactivada.",
        "voice_st_missing": "Falta para las opciones elegidas: {items}",
        "voice_st_unavailable": "La voz está activada, pero falta un componente necesario.",
        "voice_st_error_detail": "Error en el motor de voz: {err} (ver app.log)",
        "voice_hint_turbo_cpu": "Turbo en la CPU es lento: una frase puede tardar muchos segundos. Sin una GPU NVIDIA compatible se recomienda Small.",
        "voice_need_components": "La traducción de voz necesita: {items}.\n\n¿Instalarlo ahora?",
        "voice_st_downloading": "Preparando {step}… {done} / {total} ({pct}%)",
        "voice_step_engine": "runtime incluido", "voice_step_cuda": "librerías de NVIDIA", "voice_step_model": "modelo Whisper",
        "voice_st_loading": "Cargando el modelo de voz…", "voice_st_listening": "Escuchando a Dota 2 🎤",
        "voice_st_waiting_dota": "Esperando a que abras Dota 2…", "voice_st_error": "Error en el motor de voz (ver app.log).",
        "voice_st_stopped": "Voz desactivada.",
        "voice_install_failed": "No se pudo preparar el motor de voz: {err}",
        "voice_preflight": "Consultando tamaños de descarga… (todavía no se descargan archivos)",
        "voice_size_unknown": "tamaño no disponible",
        "voice_component_bundled": "incluido en el EXE; se copiará localmente",
        "voice_component_installed": "ya instalado",
        "voice_component_not_selected": "no se necesita (CPU seleccionada)",
        "voice_component_no_driver": "no se descargará (no se detectó el controlador NVIDIA)",
        "voice_device_gpu": "NVIDIA GPU", "voice_device_cpu": "CPU",
        "voice_gpu_driver_missing": "sin controlador NVIDIA; se usará CPU",
        "voice_confirm_install": "Preparación del chat de voz:\n\nRuntime: {runtime}\nModelo Whisper: {model}\nBibliotecas NVIDIA: {cuda}\n\nDescarga total estimada: {total}\nDispositivo: {device}\n\nAntes de descargar, la app consulta los tamaños publicados en Hugging Face y PyPI. ¿Continuar?",
        "voice_confirm_component": "¿Instalar {name}?\n\nDescarga: {total}\n\nAntes de descargar, la app consulta los tamaños publicados en Hugging Face y PyPI. ¿Continuar?",
        "voice_confirm_component_bundled": "¿Instalar {name}?\n\nViene incluido en el EXE y se copia a tu PC (sin descarga).\n\n¿Continuar?",
        "voice_confirm_remove_component": "¿Desinstalar {name} y liberar {size}?",
        "voice_remove_stops_voice": "Antes se desactivará la traducción de voz.",
        "voice_removing": "Eliminando {name}…",
        "voice_removed_in_use": "{name} se eliminó. {count} archivo(s) siguen en uso por esta sesión y se borrarán la próxima vez que abras la app; puedes volver a instalarlo ahora mismo.",
        "voice_skip_title": "No traducir estos idiomas",
        "voice_skip_help": "Marca los idiomas que entiendes: lo que se diga por voz en ellos no se traduce (ni gasta "
                           "cuota de la IA). Todo lo demás, sí.",
        "sw_voice_show_skipped": "Mostrar igualmente su transcripción, sin traducir",
        "cb_voice_debug": "Depuración para desarrolladores (experimental)",
        "voice_listen_to": "Escuchar a",
        "btn_voice_refresh": "Actualizar",
        "voice_source_note": "Lo mejor es dejarlo en Dota 2. Lo que elijas se transcribe y se envía a tu servicio de "
                             "traducción; esas frases no se guardan en el historial. No se guarda esta elección: "
                             "al abrir la app vuelve a Dota 2. La lista muestra lo que suena ahora, como el mezclador "
                             "de volumen de Windows (♪ = suena ahora, * = abierto pero en silencio); pulsa Actualizar "
                             "para volver a mirar. Puedes escribir un programa (nombre.exe).",
        "voice_st_listening_other": "Escuchando a {app} 🎤",
        "voice_st_waiting_other": "Esperando a que abras {app}…",
        # retratos
        "sw_hero_icons": "Mostrar el retrato del héroe que escribe",
        "sec_dota_look": "Aspecto del chat de Dota y quién habla",
        "sw_dota_style": "Acoplar al chat de Dota (posición y tamaño automáticos)",
        "dota_style_note": "Activado: las traducciones van justo encima del chat de Dota y crecen con el juego; los "
                           "ajustes de posición, ancho y tamaño de letra no se aplican. Desactivado: el mismo estilo "
                           "de chat, donde y como digan los ajustes del overlay. Comprueba que queda alineado en tu "
                           "pantalla.",
        "sw_dota_inline": "Experimental: traducción entre paréntesis detrás de cada línea del juego",
        "dota_inline_note": "Las líneas originales se quedan como las dibuja Dota y la traducción aparece después, "
                            "en la misma fila, y se mueve con su línea. La posición es una estimación (la app no "
                            "lee nada del juego): si no cuadra, muévela con los controles. Las traducciones muy "
                            "largas se acortan con …; el texto completo está en Chat en vivo e Historial.",
        "lbl_inline_dx": "Horizontal", "lbl_inline_dy": "Vertical",
        "sw_dota_fade": "Desaparecer más o menos cuando lo hace la línea del chat del juego",
        "dota_fade_note": "Es un temporizador de unos 7 s: la app no lee nada del juego. Las líneas de voz siguen "
                          "usando «Segundos en pantalla».",
        "sw_read_names": "Leer el nombre del jugador en la línea del chat (experimental)",
        "sw_hero_art": "Descargar imágenes de héroe limpias (una vez)",
        "art_folder": "Carpeta: {path}",
        "art_count": "{saved} de {total} imágenes de héroe guardadas",
        "art_off": "Las descargas están desactivadas.",
        "art_downloading": "Descargando ...",
        "art_none_yet": "Aún no hay descargas en esta sesión (se pide una imagen cuando el juego indica un héroe).",
        "art_last_ok": "Última descarga: correcta a las {time}.",
        "art_last_failed": "Última descarga FALLIDA a las {time}: {why}.",
        "art_why_offline": "sin conexión con el servidor de imágenes",
        "art_why_http": "el servidor no dio la imagen (respuesta distinta de OK)",
        "art_why_too_big": "la respuesta era demasiado grande para ser una imagen",
        "art_why_invalid": "la respuesta no era una imagen válida",
        "art_why_unknown": "héroe fuera de la lista de la app",
        "btn_open_art": "Abrir carpeta de imágenes",
        "art_extra": " (+{n} de héroes más nuevos que la lista de la app)",
        "art_why_missing": "el servidor no tiene esa imagen",
        "art_why_limited": "el servidor limita las peticiones (demasiadas seguidas); espera unos minutos y pulsa Reintentar",
        "btn_retry_art": "Reintentar descarga",
        "btn_manual_art": "Descarga manual…",
        "btn_copy_missing_art": "Copiar lista de faltantes",
        "art_nothing_missing": "No falta ninguna imagen.",
        "art_copied": "Copiadas {n} direcciones de imágenes que faltan. Pégalas en el navegador o en un gestor de descargas; guarda cada archivo con su nombre en la carpeta de imágenes.",
        "art_retry_busy": "Ya hay una descarga en curso.",
        "art_retry_off": "Activa primero «Descargar imágenes limpias de los héroes».",
        "art_manual_title": "Descarga manual de imágenes de héroes",
        "art_manual_body": "Si la descarga automática falla (red, antivirus, límite del servidor), puedes poner las imágenes a mano:\n\n1. Pulsa «Copiar lista de faltantes» y pega las direcciones en tu navegador (una por una) o en un gestor de descargas. Son de la forma:\n   {example}\n2. Guarda cada archivo CON ESE NOMBRE (por ejemplo axe.png, sin cambiarlo) en esta carpeta:\n   {folder}\n   (el botón «Abrir carpeta de imágenes» la abre).\n3. Pulsa «Reintentar descarga» o reinicia la app: las imágenes que pusiste se comprueban, se reducen al tamaño de la app y ya no se vuelven a pedir.\n\nSolo se usan archivos .png con el nombre del héroe; cualquier otro archivo de esa carpeta se ignora. No hace falta tocar ningún archivo de Dota.",
        "hero_art_note": "Es la imagen pequeña del héroe que se dibuja junto al nombre de quien escribe en las líneas del overlay (aspecto Dota). Se descargan del servidor web de imágenes de Valve (cdn.cloudflare.steamstatic.com), una por héroe, y se guardan en la carpeta de datos de esta app; en cada inicio se descargan en segundo plano las que aún falten (por ejemplo, un héroe nuevo). Solo se pide el nombre del héroe: no se envía ninguna cuenta, clave ni chat (como en toda petición web, el servidor ve tu dirección IP) y no se lee ni se toca ningún archivo de Dota. Mientras juegas, la información de partida de Dota (GSI) solo dice qué héroe es el tuyo (el de todos cuando miras una partida). Para los demás jugadores, la app copia el retrato de la pantalla, de la última línea del chat o de la barra superior de Dota (solo con Dota delante), lo compara con las imágenes guardadas y, si una coincide con claridad, muestra la descargada. Si ninguna coincide, o esto está desactivado, se muestra la copia de la pantalla.",
        "names_note": "Usa el reconocimiento de texto integrado de Windows, en tu PC, solo cuando el juego no envía "
                      "el nombre. Si hay dudas, se muestra el héroe o el color. Para nombres en otro alfabeto "
                      "(cirílico, griego ...) añade ese idioma en Windows (Configuración > Hora e idioma > Idioma y "
                      "región) con la función «Reconocimiento óptico de caracteres».",
        "names_unavailable": "No disponible: a esta instalación le faltan los paquetes de reconocimiento de texto de "
                             "Windows (ver requirements.txt).",
        "test_capture": "Calibrar retratos",
        "capture_countdown": "Cambia a Dota 2… capturando en {n}",
        "capture_title": "Calibrar retratos de héroe",
        "capture_help": "Entra en una partida (sirven bots), pulsa «Capturar» y cambia a Dota. Ajusta los "
                        "deslizadores hasta que cada recuadro encaje con un retrato de la barra superior; abajo "
                        "verás cómo quedan recortados. Luego pulsa «Guardar».",
        "capture_none": "No se encontró la ventana de Dota 2. Ábrelo (en ventana sin bordes) y vuelve a probar.",
        "capture_black": "La captura salió negra. Pon Dota en «Ventana sin bordes» y vuelve a capturar.",
        "calib_capture": "Capturar", "calib_reset": "Restablecer", "calib_save": "Guardar",
        "calib_saved": "Calibración guardada.", "calib_waiting": "Aún no hay captura.",
        "cal_radiant_first_center": "Posición Radiant (jugador 0)", "cal_dire_first_center": "Posición Dire (jugador 5)",
        "cal_pitch": "Separación entre retratos", "cal_half_width": "Ancho del retrato",
        "cal_top": "Borde superior", "cal_bottom": "Borde inferior",
        # actualizaciones
        "sec_updates": "Actualizaciones", "sw_check_updates": "Buscar actualizaciones al iniciar",
        "engine_label_groq": "Groq (muy rápido · plan gratuito)", "engine_label_openrouter": "OpenRouter (cientos de modelos)",
        "engine_label_custom": "Servidor propio / local (Ollama, LM Studio…)",
        "engine_hint_custom": "nombre del modelo (p. ej. qwen3:8b)", "engine_hint_chatgpt": "se elige solo",
        "sec_langdetect": "Detección de idioma local", "ld_detector": "Detector",
        "ld_desc": "Evita traducir los mensajes que ya están en tu idioma: no se gasta ninguna petición ni token en ellos. Tu lista de mensajes que no se traducen se aplica siempre primero.",
        "sw_skip_local": "No enviar al traductor los mensajes que ya están en mi idioma",
        "ld_fasttext": "fastText (recomendado)", "ld_cld3": "CLD3 (omite más)",
        "ld_help_fasttext": "El más prudente: casi nunca omite un mensaje que necesitaba traducción (en nuestras pruebas, 1 de cada 5.000). Trata el ruso escrito con letras latinas (p. ej. «ty carry ya support») como no inglés, así que esos mensajes se siguen traduciendo. Es pequeño (1 MB) y rápido.",
        "ld_help_cld3": "Más permisivo: también omite texto que parece inglés, como «ty carry ya support» (ruso con letras latinas y palabras en inglés), así que se ahorran más peticiones. Es menos fiable entre idiomas parecidos (español/portugués/italiano, ruso/ucraniano): en nuestras pruebas se omitió por error 1 de cada 300 mensajes, así que algún mensaje puede quedar sin traducir.",
        "ld_status_off": "Desactivado", "ld_status_loading": "Cargando…", "ld_status_ready": "Listo",
        "ld_status_unavailable": "No disponible: los mensajes se traducen como siempre ({error})",
        "ld_saved": "Peticiones ahorradas en esta sesión: {n}",
        "ld_note": "Con destino chino (zh-CN, zh-TW) los mensajes siempre se envían al traductor, porque los detectores no distinguen entre simplificado y tradicional. Los mensajes dudosos, cortos o mezclados siempre se traducen.",
        "sw_tray_on_close": "Minimizar a la bandeja del sistema al cerrar (X)", "tray_open": "Abrir", "tray_exit": "Salir",
        "tray_hint": "Sigue ejecutándose en la bandeja del sistema. Haz clic derecho en el icono para salir.",
        "btn_quit": "Salir",
        "ov_show_pending": "Mostrar el texto original mientras se traduce",
        "ov_pending_delay": "Tiempo antes de que aparezca el marcador «…» (si la traducción tarda más de)",
        "ov_delay_now": "Enseguida",
        "ov_show_unchanged": "Mostrar las líneas que no necesitan traducción",
        "ov_unchanged_note": "Jerga, nombres o texto que ya está en tu idioma no se dibujan en el overlay, pero se quedan en el Historial y en el chat en vivo. Si una traducción falla, la línea se muestra marcada con «(sin traducir)».",
        "overlay_not_translated": "(sin traducir)",
        "check_now": "Buscar ahora", "current_version": "Versión instalada: {v}",
        "up_to_date": "Ya tienes la última versión ({v}).", "update_check_failed": "No se pudo comprobar: {err}",
        "update_title": "Nueva versión disponible",
        "update_text": "Hay una versión nueva de Dota Chat Translator: {new} (tienes la {cur}).",
        "update_now": "Actualizar ahora", "update_later": "Más tarde", "update_skip": "Omitir esta versión",
        "update_open_page": "Abrir página de descarga", "update_notes": "Novedades",
        "update_downloading": "Descargando… {pct}%", "update_verifying": "Verificando…",
        "update_restarting": "Instalando y reiniciando…",
        "update_failed": "La actualización falló: {err}\n\nPuedes descargarla a mano desde GitHub.",
        "update_manual": "Esta copia no puede actualizarse sola (se ejecuta desde el código o la carpeta no "
                         "permite escribir). Se abrirá la página de descarga.",
        "preview_1": "иди мид, я на харде", "preview_2": "我们推塔吧",
    },
    "en": {
        "nav_home": "Home", "nav_live": "Live chat", "nav_history": "History", "nav_settings": "Settings",
        "status_waiting": "Waiting for Dota 2", "status_connected": "In a match: translating chat",
        "status_no_match": "Dota 2 open, not in a match",
        "status_no_gsi": "Integration not installed",
        "home_title": "Home",
        "card_dota": "Dota 2", "card_connection": "Connection", "card_session": "This session",
        "dota_not_found": "Not found. Set the folder in Settings.",
        "gsi_installed": "Integration installed ✓", "gsi_not_installed": "Integration not installed",
        "install": "Install integration", "uninstall": "Remove integration",
        "conn_waiting": "Dota 2 isn't running.\nOpen it and join a match to start translating the chat.",
        "conn_no_match": "Join a match to start translating the chat.\n(If you just installed the integration, "
                         "restart Dota 2.)",
        "conn_ok": "Receiving the match chat", "match": "Match",
        "session_in": "Messages translated", "session_out": "Messages sent",
        "quick_title": "Translation",
        "translate_to": "Translate chat into", "send_in": "Translate my messages into",
        "auto_team": "Automatic (team's language)",
        "sw_overlay": "Show in-game overlay",
        "sw_original": "Show original text",
        "tips_title": "Before playing",
        "tips": "• Set Dota 2 to “Borderless Window” (Settings → Video). The overlay is hidden in exclusive fullscreen.\n"
                "• After installing the integration, restart Dota 2 once.\n"
                "• To write to your team in their language: in Dota press Ctrl+Enter (Ctrl+Shift+Enter for all chat), "
                "type and press Enter: it gets translated and sent.",
        "live_title": "Live chat", "clear": "Clear",
        "live_empty": "Dota 2 chat messages and their translations will appear here.\n",
        "compose_placeholder": "Type your message for the team…", "compose_btn": "Translate & copy",
        "compose_hint": "It gets translated into your team's language and copied: paste it in Dota chat with Ctrl+V. It shows up in the list once you send it.",
        "compose_working": "Translating…", "compose_done": "✓ Copied ({lang}): {text}   →  paste it in Dota with Ctrl+V",
        "compose_sent": "✓ Translation pasted into Dota.",
        "compose_send_not_sent": "Not sent: Dota is no longer in the foreground. The translation is still on your clipboard (Ctrl+V).",
        "you": "You", "test": "Test", "ch_all": "All", "ch_team": "Allies",
        "metadata_fallback": "slot estimate",
        "blue": "Blue", "teal": "Teal", "purple": "Purple", "yellow": "Yellow", "orange": "Orange",
        "pink": "Pink", "olive": "Olive", "light_blue": "Light blue", "green": "Green", "brown": "Brown",
        "history_title": "History", "search": "Search…", "all_matches": "All matches",
        "practice": "Practice / bots", "match_id_label": "Match id:", "refresh": "Refresh", "export": "Export CSV",
        "delete_all": "Delete all", "confirm_delete": "Delete the whole history? This cannot be undone.",
        "exported": "Exported: {path}", "col_time": "Date", "col_match": "Match", "col_dir": "Type",
        "col_channel": "Channel", "col_player": "Player", "col_name": "Name", "col_lang": "Language", "col_original": "Original",
        "col_translated": "Translation", "dir_in": "Received", "dir_out": "Sent", "dir_test": "Test",
        "history_off": "History is turned off in Settings.",
        "settings_title": "Settings",
        "sec_general": "General", "ui_lang": "App language", "restart_note": "(requires restarting the app)",
        "sw_history": "Save conversation history",
        "sw_save_names": "Save the player's name in the history",
        "open_data": "Open config folder", "open_folder_failed": "Could not open the folder {path}: {err}",
        "sec_translation": "Translation", "fallback_lang": "If automatic and nothing detected yet, use",
        "sw_skip_same": "Hide messages already in my language",
        "ignore_list": "Messages that are not translated (comma separated)",
        "sec_overlay": "Overlay", "ov_x": "Horizontal position", "ov_y": "Vertical position (bottom edge)",
        "ov_width": "Width", "ov_font": "Font size", "ov_seconds": "Seconds on screen",
        "ov_lines": "Max lines", "preview": "Preview",
        "ov_follow_dota": "Fit the overlay to the Dota 2 window",
        "ov_hide_unfocused": "Hide the overlay when Dota is not focused",
        "ov_preset": "Overlay layout", "ov_custom": "Custom",
        "ov_top_left": "Top left", "ov_top_right": "Top right",
        "ov_middle_left": "Middle left", "ov_middle_right": "Middle right",
        "ov_bottom_left": "Bottom left", "ov_bottom_right": "Bottom right",
        "ov_layout_scope": "Position and width are saved per Dota 2 resolution.",
        "sec_dota": "Dota 2", "dota_folder": "Dota 2 folder", "browse": "Browse…", "detect": "Detect",
        "gsi_port": "Local port", "invalid_folder": "That folder doesn't look like Dota 2 (it must contain game/dota/cfg).",
        "installed_ok": "Integration installed. Restart Dota 2 to activate it.",
        "preview_src_1": "go mid, I'm offlane", "preview_src_2": "Let's push the tower",
        "conn_auth_mismatch": "Dota 2 is sending data with an old integration file (without the current key).\nRestart Dota 2 so it loads the new integration.",
        "conn_restart_dota": "Integration updated.\nRestart Dota 2 so it loads the new configuration.",
        "uninstalled_ok": "Integration removed.",
        "saved": "Saved",
        "err_port": "Could not open port {port}. Is another copy of the app already running?",
        "err_webview2": "Dota Chat Translator needs Microsoft Edge WebView2 to draw its window, and it is not "
                        "installed.\n\nOpen Microsoft's download page now? Install the \"Evergreen\" runtime, then "
                        "start the app again.",
        "err_window": "The window could not be opened: {err}\n\nDetails are in the log file:\n{path}",
        "sec_compose": "Write from the game",
        "compose_desc": "Press the hotkey in Dota: a box appears over the game, type, pick another language if you "
                        "want and press Enter. It gets translated, pasted into Dota chat and sent. Esc cancels. "
                        "It uses native Windows hotkeys: the app doesn't intercept any other key.",
        "sw_compose": "Enable the typing box hotkey", "compose_hk_team": "Hotkey: write to team",
        "compose_hk_all": "Hotkey: write to all", "sw_autosend": "Send automatically (otherwise just paste)",
        "apply": "Apply", "compose_hk_ok": "✓ Hotkeys active",
        "compose_hk_failed": "✗ Another program already uses: {keys}. Pick another combination.",
        "box_placeholder": "Type your message…", "box_hint": "Enter: translate and send   ·   Esc: cancel",
        "engine": "Translation engine", "engine_google": "Google Translate (free, no account)",
        "ai_help": "The AI translates the way a player would talk and understands slang and match context. Paste the "
                   "service's API key (stored encrypted with your Windows user). If it fails or the quota runs out, "
                   "Google Translate is used automatically. Gemini and Groq have free plans; Groq is the fastest. "
                   "Note: some free plans may use the texts to improve their models.",
        "ai_key": "API key", "ai_key_optional": "Key (optional)", "ai_model": "Model",
        "ai_model_auto": "automatic ({hint})", "ai_base_url": "Server address",
        "ai_get_key": "Get a key", "ai_test": "Test", "ai_saved": "Saved.",
        "ai_testing": "Testing…", "ai_ok": "✓ Works with {model} ({secs} s): “{sample}” → “{out}”",
        "ai_fail": "✗ Doesn't work: {err}", "ai_no_key": "Paste your key first.",
        "ai_key_unreadable": "The saved key can't be read on this PC. Type it again.",
        "ai_sample": "керри не фармит, пушим топ",
        "ai_plan_help": "Uses your ChatGPT Plus or Pro subscription, no API key: sign in in the browser and allow "
                        "the app. It counts towards your plan limits (you can cap this app in “Manage usage”). Free "
                        "ChatGPT accounts can't use it. The app can't see your conversations. If the limit runs out, "
                        "Google Translate is used.",
        "engine_chatgpt_plan": "ChatGPT · your Plus/Pro plan (no key)",
        "ai_account": "Account", "ai_login_chatgpt": "Sign in with ChatGPT", "ai_logout": "Sign out",
        "ai_logged_as": "✓ Connected{email}", "ai_not_logged": "Not signed in",
        "ai_login_wait": "Approve it in the browser window that just opened…", "ai_cancel": "Cancel",
        "ai_login_ok": "✓ Done. Click “Test” to check it.", "ai_login_fail": "✗ Couldn't connect: {err}",
        "ai_need_login": "Sign in first.", "ai_usage_page": "Manage usage",
        "ai_connect_openrouter": "Connect OpenRouter",
        "ai_connected_key": "✓ Connected: OpenRouter created a key for the app and it has been saved.",
        "voice": "Voice", "dir_voice": "Voice", "sec_voice": "Voice chat (experimental)",
        "sw_voice": "Transcribe Dota voice chat",
        "voice_desc": "Turns everything spoken in Dota's audio into text and translates it. Runs on your PC with "
                      "Whisper (no audio is sent online) and only listens to dota2.exe, not Discord or anything "
                      "else. Hero voice lines are included too. The voice runtime is bundled in the EXE; the "
                      "model and optional NVIDIA libraries are downloaded separately.",
        "voice_model": "Model", "voice_model_turbo": "Turbo · higher accuracy",
        "voice_model_small": "Small · lower resource use",
        "voice_use_gpu": "Use NVIDIA GPU acceleration (requires an NVIDIA driver; otherwise CPU is used)",
        "voice_btn_install": "Install", "voice_btn_uninstall": "Uninstall",
        "voice_btn_installing": "Installing…", "voice_btn_removing": "Removing…",
        "voice_requirements": "Required: the Whisper engine and at least one model (Turbo or Small). Optional: the NVIDIA libraries, only for GPU acceleration. Turbo (best accuracy) needs about {turbo_vram} GB of free VRAM on the GPU, or about {turbo_ram} GB of RAM on the CPU, where it is slow. Small needs about {small_vram} GB of VRAM or of RAM. The game uses VRAM too.",
        "voice_st_transcribing": "Transcribing a phrase…", "voice_device_cpu": "CPU", "voice_device_cuda": "GPU",
        "voice_last_heard": "Last phrase ({lang}): {text}", "voice_last_ignored": "Ignored ({reason}): {text}",
        "voice_model_not_installed": "{name} is not installed yet, so the model was not switched.\n\nInstall it now?",
        "voice_tag_engine": "Required", "voice_tag_cuda": "Optional · only for GPU acceleration",
        "voice_tag_turbo": "Required (at least one model)", "voice_tag_small": "Required (at least one model)",
        "voice_gpu_needs_libs": "GPU acceleration needs the NVIDIA libraries, which are not installed yet.\n\nInstall them now? (Voice keeps running on the CPU until they are installed.)",
        "voice_btn_install_missing": "Install everything needed", "voice_open_folder": "Open voice folder",
        "voice_busy": "Wait for the voice download or removal in progress to finish.",
        "voice_comp_engine": "Whisper engine", "voice_comp_cuda": "NVIDIA libraries (for GPU)",
        "voice_comp_turbo": "Turbo model", "voice_comp_small": "Small model",
        "voice_comp_ready": "Installed · {size}", "voice_comp_missing": "Not installed",
        "voice_comp_missing_engine": "Not installed · included in the EXE, copied locally",
        "voice_comp_missing_cuda": "Not installed · only needed for GPU acceleration",
        "voice_comp_missing_model": "Not installed · downloaded from Hugging Face",
        "voice_comp_no_driver": "No NVIDIA driver detected: GPU acceleration is not available on this PC",
        "voice_cancel": "Cancel",
        "voice_st_not_installed": "Voice engine not installed.",
        "voice_st_installed": "Everything needed is installed. Voice translation is off.",
        "voice_st_missing": "Missing for the selected options: {items}",
        "voice_st_unavailable": "Voice is on, but a needed component is not installed.",
        "voice_st_error_detail": "Voice engine error: {err} (see app.log)",
        "voice_hint_turbo_cpu": "Turbo on the CPU is slow: a phrase can take many seconds. Without a supported NVIDIA GPU, Small is recommended.",
        "voice_need_components": "Voice translation needs: {items}.\n\nInstall it now?",
        "voice_st_downloading": "Preparing {step}… {done} / {total} ({pct}%)",
        "voice_step_engine": "bundled runtime", "voice_step_cuda": "NVIDIA libraries", "voice_step_model": "Whisper model",
        "voice_st_loading": "Loading the voice model…", "voice_st_listening": "Listening to Dota 2 🎤",
        "voice_st_waiting_dota": "Waiting for you to open Dota 2…", "voice_st_error": "Voice engine error (see app.log).",
        "voice_st_stopped": "Voice turned off.",
        "voice_install_failed": "Could not prepare the voice engine: {err}",
        "voice_preflight": "Checking download sizes… (no files are being downloaded yet)",
        "voice_size_unknown": "size unavailable",
        "voice_component_bundled": "included in the EXE; will be copied locally",
        "voice_component_installed": "already installed",
        "voice_component_not_selected": "not needed (CPU selected)",
        "voice_component_no_driver": "will not be downloaded (no NVIDIA driver detected)",
        "voice_device_gpu": "NVIDIA GPU", "voice_device_cpu": "CPU",
        "voice_gpu_driver_missing": "no NVIDIA driver detected; CPU will be used",
        "voice_confirm_install": "Voice chat setup:\n\nRuntime: {runtime}\nWhisper model: {model}\nNVIDIA libraries: {cuda}\n\nEstimated total download: {total}\nDevice: {device}\n\nBefore downloading, the app checks the published sizes on Hugging Face and PyPI. Continue?",
        "voice_confirm_component": "Install {name}?\n\nDownload: {total}\n\nBefore downloading, the app checks the published sizes on Hugging Face and PyPI. Continue?",
        "voice_confirm_component_bundled": "Install {name}?\n\nIt is included in the EXE and is copied to your PC (no download).\n\nContinue?",
        "voice_confirm_remove_component": "Uninstall {name} and free {size}?",
        "voice_remove_stops_voice": "Voice translation will be turned off first.",
        "voice_removing": "Removing {name}…",
        "voice_removed_in_use": "{name} was removed. {count} file(s) are still in use by this session and will be deleted the next time the app starts; you can reinstall it right away.",
        "voice_skip_title": "Don't translate these languages",
        "voice_skip_help": "Tick the languages you understand: what's said on voice in them isn't translated (and "
                           "doesn't use AI quota). Everything else is.",
        "sw_voice_show_skipped": "Still show their transcription, untranslated",
        "cb_voice_debug": "Developer debug (experimental)",
        "voice_listen_to": "Listen to",
        "btn_voice_refresh": "Refresh",
        "voice_source_note": "Best to leave it on Dota 2. Whatever you choose is transcribed and sent to your "
                             "translation service; those phrases are not saved in the history. This choice is not "
                             "saved: the app goes back to Dota 2 every time it starts. You can type a program "
                             "(name.exe). The list shows what is making sound now, like Windows' volume mixer "
                             "(♪ = playing now, * = open but quiet); press Refresh to look again.",
        "voice_st_listening_other": "Listening to {app} 🎤",
        "voice_st_waiting_other": "Waiting for you to open {app}…",
        "sw_hero_icons": "Show the portrait of the hero who's typing",
        "sec_dota_look": "Dota chat look and speakers",
        "sw_dota_style": "Snap to Dota's chat (automatic position and size)",
        "dota_style_note": "On: translations sit just above Dota's chat and grow with the game; the position, width "
                           "and font size settings do not apply. Off: the same chat style, placed and sized by the "
                           "overlay settings. Check that it lines up on your screen.",
        "sw_dota_inline": "Experimental: translation in brackets after each of the game's own lines",
        "dota_inline_note": "The original lines stay as Dota draws them and the translation appears after each "
                            "one, on the same row, moving with its line. The position is an estimate (the app "
                            "reads nothing from the game): if it is off, move it with the controls. Very long "
                            "translations are cut short with …; the full text is in Live chat and History.",
        "lbl_inline_dx": "Horizontal", "lbl_inline_dy": "Vertical",
        "sw_dota_fade": "Fade out at about the time the game's chat line does",
        "dota_fade_note": "A timer of about 7 s: the app reads nothing from the game. Voice lines still use "
                          "\"Seconds on screen\".",
        "sw_read_names": "Read the player's name from the chat line (experimental)",
        "sw_hero_art": "Download clean hero pictures (once)",
        "art_folder": "Folder: {path}",
        "art_count": "{saved} of {total} hero pictures saved",
        "art_off": "Downloads are off.",
        "art_downloading": "Downloading ...",
        "art_none_yet": "No download yet in this session (a picture is fetched when a hero is named in the game).",
        "art_last_ok": "Last download: OK at {time}.",
        "art_last_failed": "Last download FAILED at {time}: {why}.",
        "art_why_offline": "no connection to the picture server",
        "art_why_http": "the server did not give the picture (answer other than OK)",
        "art_why_too_big": "the answer was too big to be a picture",
        "art_why_invalid": "the answer was not a valid picture",
        "art_why_unknown": "hero not in the app's list",
        "btn_open_art": "Open pictures folder",
        "art_extra": " (+{n} of heroes newer than the app's list)",
        "art_why_missing": "the server has no such picture",
        "art_why_limited": "the server is limiting requests (too many in a row); wait a few minutes and press Retry",
        "btn_retry_art": "Retry download",
        "btn_manual_art": "Manual download…",
        "btn_copy_missing_art": "Copy list of missing",
        "art_nothing_missing": "No picture is missing.",
        "art_copied": "Copied {n} addresses of missing pictures. Paste them into your browser or a download manager and save each file into the pictures folder under its own name.",
        "art_retry_busy": "A download is already running.",
        "art_retry_off": "Turn on \"Download clean hero pictures\" first.",
        "art_manual_title": "Manual download of hero pictures",
        "art_manual_body": "If the automatic download fails (network, antivirus, server limit) you can put the pictures in by hand:\n\n1. Press \"Copy list of missing\" and paste the addresses into your browser (one by one) or a download manager. They look like:\n   {example}\n2. Save each file WITH THAT NAME (for example axe.png, do not rename it) into this folder:\n   {folder}\n   (the \"Open pictures folder\" button opens it).\n3. Press \"Retry download\" or restart the app: the pictures you added are checked, shrunk to the app's size and never asked for again.\n\nOnly .png files named after the hero are used; any other file in that folder is ignored. No Dota file needs to be touched.",
        "hero_art_note": "The small hero picture drawn next to the speaker's name on the overlay lines (Dota look). Fetched from Valve's public web image server (cdn.cloudflare.steamstatic.com), one per hero, and kept in this app's own data folder; at every start the ones that are not saved yet (a new hero, say) are fetched in the background. Only the hero's name is requested: no account, key or chat text is sent (as with any web request, the server sees your IP address), and no Dota file is read or touched. While you play, Dota's game feed (GSI) says which hero only for your own (for everyone while you watch a match). For other players the app copies the portrait from the screen, from the newest chat line or Dota's top bar (only while Dota is in front), compares it with the saved pictures and, when one clearly matches, shows the downloaded one. When none matches, or this is off, the screen copy is shown.",
        "names_note": "Uses Windows' built-in text recognition on your PC, only when the game sends no name. If "
                      "unsure, the hero or colour is shown. For names in another script (Cyrillic, Greek ...) add "
                      "that language in Windows (Settings > Time & language > Language & region) with its "
                      "\"Optical character recognition\" feature.",
        "names_unavailable": "Not available: this installation lacks the Windows text-recognition packages (see "
                             "requirements.txt).",
        "test_capture": "Calibrate portraits",
        "capture_countdown": "Switch to Dota 2… capturing in {n}",
        "capture_title": "Calibrate hero portraits",
        "capture_help": "Join a match (bots are fine), press “Capture” and switch to Dota. Move the sliders until "
                        "each box fits a portrait in the top bar; below you'll see how they get cropped. "
                        "Then press “Save”.",
        "capture_none": "The Dota 2 window wasn't found. Open it (borderless window) and try again.",
        "capture_black": "The capture came out black. Set Dota to “Borderless window” and capture again.",
        "calib_capture": "Capture", "calib_reset": "Reset", "calib_save": "Save",
        "calib_saved": "Calibration saved.", "calib_waiting": "No capture yet.",
        "cal_radiant_first_center": "Radiant position (player 0)", "cal_dire_first_center": "Dire position (player 5)",
        "cal_pitch": "Spacing between portraits", "cal_half_width": "Portrait width",
        "cal_top": "Top edge", "cal_bottom": "Bottom edge",
        "sec_updates": "Updates", "sw_check_updates": "Check for updates on startup",
        "engine_label_groq": "Groq (very fast · free plan)", "engine_label_openrouter": "OpenRouter (hundreds of models)",
        "engine_label_custom": "Own / local server (Ollama, LM Studio…)",
        "engine_hint_custom": "model name (e.g. qwen3:8b)", "engine_hint_chatgpt": "chosen automatically",
        "sec_langdetect": "Local language detection", "ld_detector": "Detector",
        "ld_desc": "Skips translating messages that are already in your language, so no request (or token) is spent on them. Your list of messages that are not translated is always applied first.",
        "sw_skip_local": "Don't send messages already in my language to the translator",
        "ld_fasttext": "fastText (recommended)", "ld_cld3": "CLD3 (skips more)",
        "ld_help_fasttext": "The most careful: it very rarely skips a message that needed translation (about 1 in 5,000 in our tests). It treats Russian written in Latin letters (e.g. 'ty carry ya support') as not English, so those messages are still translated. Small (1 MB) and fast.",
        "ld_help_cld3": "More permissive: it also skips English-looking text such as 'ty carry ya support' (Russian in Latin letters with English words), so more requests are saved. It is less reliable between similar languages (Spanish/Portuguese/Italian, Russian/Ukrainian): about 1 in 300 messages was wrongly skipped in our tests, so an occasional message may stay untranslated.",
        "ld_status_off": "Off", "ld_status_loading": "Loading…", "ld_status_ready": "Ready",
        "ld_status_unavailable": "Unavailable: messages are translated as usual ({error})",
        "ld_saved": "Requests saved this session: {n}",
        "ld_note": "Chinese targets (zh-CN, zh-TW) are always sent to the translator, because detectors cannot tell Simplified from Traditional. Uncertain, short or mixed messages are always translated.",
        "sw_tray_on_close": "Minimize to the system tray when closing (X)", "tray_open": "Open", "tray_exit": "Exit",
        "tray_hint": "Still running in the system tray. Right-click the icon to exit.",
        "btn_quit": "Quit",
        "ov_show_pending": "Show the original text while translating",
        "ov_pending_delay": "Time before \"…\" placeholder appears (if the translation takes longer than)",
        "ov_delay_now": "Immediately",
        "ov_show_unchanged": "Show lines that need no translation",
        "ov_unchanged_note": "Slang, names or text that is already in your language are not drawn on the overlay, but they stay in History and Live chat. If a translation fails, the line is shown marked \"(not translated)\".",
        "overlay_not_translated": "(not translated)",
        "check_now": "Check now", "current_version": "Installed version: {v}",
        "up_to_date": "You already have the latest version ({v}).", "update_check_failed": "Could not check: {err}",
        "update_title": "New version available",
        "update_text": "A new version of Dota Chat Translator is available: {new} (you have {cur}).",
        "update_now": "Update now", "update_later": "Later", "update_skip": "Skip this version",
        "update_open_page": "Open download page", "update_notes": "What's new",
        "update_downloading": "Downloading… {pct}%", "update_verifying": "Verifying…",
        "update_restarting": "Installing and restarting…",
        "update_failed": "The update failed: {err}\n\nYou can download it manually from GitHub.",
        "update_manual": "This copy can't update itself (it runs from source or its folder isn't writable). "
                         "The download page will open.",
        "preview_1": "иди мид, я на харде", "preview_2": "我们推塔吧",
    },
}

_current = "en"


def set_lang(code: str):
    global _current
    _current = code if code in STRINGS else "en"


def provider_text(kind: str, pid: str, default: str) -> str:
    """Localised provider label/hint ("label" | "hint"); the provider's own English text is the fallback."""
    key = f"engine_{kind}_{pid}"
    return STRINGS[_current].get(key) or STRINGS["en"].get(key) or default


def t(key: str, **kw) -> str:
    s = STRINGS[_current].get(key) or STRINGS["en"].get(key) or key
    return s.format(**kw) if kw else s

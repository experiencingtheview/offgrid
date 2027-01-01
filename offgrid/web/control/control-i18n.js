/* OffGrid Command Center: offline Spanish text for core navigation and panels.
 *
 * Spanish text is human-written plain data.  It needs no model, no network,
 * no account and no telemetry.  Only exact interface strings are translated.
 * Long help text and dynamic server messages can stay in English (roadmap).
 */
(() => {
  "use strict";

  // Command Center keeps no browser storage. Use ?lang=es or ?lang=en, or
  // follow the browser language when no explicit choice is in the URL.
  const ES = {
    "Skip to main content": "Saltar al contenido principal",
    "Command Center navigation": "Navegación del Command Center",
    "Command Center": "Centro de mando",
    "Local system · no cloud": "Sistema local · sin nube",
    "Sections": "Secciones",
    "Chat": "Chat",
    "Control": "Control",
    "Learn": "Aprender",
    "Field": "Campo",
    "Hub": "Concentrador",
    "Security & Drones": "Seguridad y drones",
    "Library": "Biblioteca",
    "Coding": "Programación",
    "System & Model": "Sistema y modelo",
    "Model: checking…": "Modelo: comprobando…",
    "State stays on this computer. Models load only when you ask.":
      "El estado se queda en esta computadora. Los modelos se cargan solo cuando usted lo pide.",
    "Open navigation": "Abrir navegación",
    "Ask your local guide.": "Pregunte a su guía local.",
    "Search local content": "Buscar contenido local",
    "Search topics, manuals, notes": "Buscar temas, manuales, notas",
    "Search": "Buscar",
    "Close": "Cerrar",
    "Refresh": "Actualizar",
    "Search results": "Resultados de búsqueda",
    "OffGrid Guide": "Guía de OffGrid",
    "Guide": "Guía",
    "Local help that adapts to your goals.": "Ayuda local que se adapta a sus objetivos.",
    "Chat memory use": "Uso de memoria del chat",
    "Chat memory": "Memoria del chat",
    "Messages kept in this local chat.": "Mensajes guardados en este chat local.",
    "Saved chats": "Chats guardados",
    "Filter saved chats": "Filtrar chats guardados",
    "Start new chat": "Iniciar chat nuevo",
    "Rename": "Renombrar",
    "Delete": "Eliminar",
    "Export Markdown": "Exportar Markdown",
    "Message to the OffGrid Guide": "Mensaje para la guía de OffGrid",
    "Ask a question or plan a task.": "Haga una pregunta o planifique una tarea.",
    "Send message": "Enviar mensaje",
    "Stop reply": "Detener respuesta",
    "Retry last reply": "Reintentar última respuesta",
    "Edit last message": "Editar último mensaje",
    "Clear chat": "Borrar chat",
    "In progress": "En curso",
    "Resume lesson": "Reanudar lección",
    "Your next game": "Su próximo juego",
    "Next game": "Próximo juego",
    "Start game lesson": "Iniciar lección de juego",
    "Practice weak spots": "Practicar puntos débiles",
    "Suggestions": "Sugerencias",
    "Learn & games": "Aprender y juegos",
    "Game templates": "Plantillas de juegos",
    "How the guide adapts": "Cómo se adapta la guía",
    "Open a lesson game and the guide learns your favorite ways to practice.":
      "Abra un juego de lección y la guía aprende sus formas favoritas de practicar.",
    "Local control": "Control local",
    "Your offline command center.": "Su centro de mando sin conexión.",
    "Everything here stays on this computer.": "Todo aquí se queda en esta computadora.",
    "Continue learning": "Seguir aprendiendo",
    "Model & limits": "Modelo y límites",
    "System limits": "Límites del sistema",
    "Chat route": "Ruta del chat",
    "Loading…": "Cargando…",
    "Shows the active route for Command Center chat.": "Muestra la ruta activa del chat del Command Center.",
    "Limits measured on this laptop.": "Límites medidos en esta computadora portátil.",
    "Embedded model": "Modelo integrado",
    "Not checked": "Sin comprobar",
    "Independent runtime. No Ollama required.": "Motor independiente. No requiere Ollama.",
    "Learning progress": "Progreso de aprendizaje",
    "Lessons built from your goals.": "Lecciones creadas a partir de sus objetivos.",
    "Security": "Seguridad",
    "Local checks only. Nothing is uploaded.": "Solo comprobaciones locales. No se sube nada.",
    "Model proof": "Prueba del modelo",
    "Not proven yet": "Aún no probado",
    "Check the model in System & Model.": "Compruebe el modelo en Sistema y modelo.",
    "Field readiness": "Preparación de campo",
    "Guard idle": "Guarda inactiva",
    "Manuals and project stay local.": "Los manuales y el proyecto se quedan en local.",
    "Quick sections": "Secciones rápidas",
    "Learn & play": "Aprender y jugar",
    "Field mode": "Modo campo",
    "Security & drones": "Seguridad y drones",
    "System & model": "Sistema y modelo",
    "Open backup settings": "Abrir ajustes de copia de seguridad",
    "Next missions": "Próximas misiones",
    "Local activity": "Actividad local",
    "XP": "XP",
    "Level": "Nivel",
    "Streak": "Racha",
    "0 days": "0 días",
    "Reviews due": "Repasos pendientes",
    "1 · Novice": "1 · Principiante",
    "Your mission path": "Su ruta de misiones",
    "Practice weak games": "Practicar juegos flojos",
    "New here? Start with 5 minutes": "¿Es nuevo? Empiece con 5 minutos",
    "No experience needed. Pick one short mission. You can change your path later.":
      "No se necesita experiencia. Elija una misión corta. Puede cambiar su ruta después.",
    "Progress and weak spots": "Progreso y puntos débiles",
    "Lesson options": "Opciones de lección",
    "Use embedded AI to generate richer lessons": "Usar la IA integrada para crear lecciones más completas",
    "Offline lesson bank always works.": "El banco de lecciones sin conexión siempre funciona.",
    "Cancel lesson start": "Cancelar inicio de lección",
    "Use offline lesson": "Usar lección sin conexión",
    "Lesson style": "Estilo de lección",
    "Match my profile": "Según mi perfil",
    "Mixed games": "Juegos variados",
    "Story quest": "Misión de historia",
    "Puzzle path": "Ruta de acertijos",
    "Hands-on mission": "Misión práctica",
    "Code lab": "Laboratorio de código",
    "Game template": "Plantilla de juego",
    "Auto (tailored to me)": "Automático (según mi perfil)",
    "Practice drill": "Ejercicio de práctica",
    "Topic": "Tema",
    "Weak spots from all topics": "Puntos débiles de todos los temas",
    "Game type": "Tipo de juego",
    "Length": "Duración",
    "2 checkpoints": "2 puntos de control",
    "4 checkpoints": "4 puntos de control",
    "6 checkpoints": "6 puntos de control",
    "Start practice": "Iniciar práctica",
    "Real project and review queue": "Proyecto real y cola de repaso",
    "Project template": "Plantilla de proyecto",
    "Choose a template (optional)": "Elija una plantilla (opcional)",
    "Or type your own project": "O escriba su propio proyecto",
    "example: fix the generator": "ejemplo: reparar el generador",
    "Set project": "Fijar proyecto",
    "Clear project": "Quitar proyecto",
    "Review queue": "Cola de repaso",
    "Planner: due and upcoming reviews. Start a review or postpone it by one day.":
      "Planificador: repasos pendientes y próximos. Inicie un repaso o pósterguelo un día.",
    "Add any topic": "Añadir cualquier tema",
    "Topic title": "Título del tema",
    "example: rainwater harvesting": "ejemplo: recogida de agua de lluvia",
    "What do you want to learn?": "¿Qué quiere aprender?",
    "(optional)": "(opcional)",
    "your goal, tools or situation": "su objetivo, herramientas o situación",
    "Domain": "Área",
    "Add topic": "Añadir tema",
    "Your custom topics": "Sus temas personalizados",
    "Data": "Datos",
    "Export data": "Exportar datos",
    "Reset progress": "Reiniciar progreso",
    "Delete learning data": "Eliminar datos de aprendizaje",
    "Start a mission": "Iniciar una misión",
    "Pick a topic from your path or add your own.": "Elija un tema de su ruta o añada uno propio.",
    "Offline": "Sin conexión",
    "Lesson": "Lección",
    "Read aloud": "Leer en voz alta",
    "Read story": "Leer historia",
    "Objectives": "Objetivos",
    "Safety first": "Primero la seguridad",
    "Worked example": "Ejemplo resuelto",
    "Think it through": "Pensarlo paso a paso",
    "Plain-word glossary": "Glosario en palabras simples",
    "Practice in the real world": "Practicar en el mundo real",
    "Field task": "Tarea de campo",
    "Steps": "Pasos",
    "I tried this safe step and noted what happened.":
      "Probé este paso seguro y anoté lo que pasó.",
    "Tools and materials": "Herramientas y materiales",
    "Task safety": "Seguridad de la tarea",
    "Sources and further reading": "Fuentes y lectura adicional",
    "Mission complete": "Misión completada",
    "Next mission": "Próxima misión",
    "Practice another": "Practicar otra",
    "Step": "Paso",
    "Submit answer": "Enviar respuesta",
    "Show hint": "Mostrar pista",
    "Offline emergency help": "Ayuda de emergencia sin conexión",
    "Review date": "Fecha de revisión",
    "Review date (UTC, blank for today)": "Fecha de revisión (UTC, vacío para hoy)",
    "Mark guidance reviewed": "Marcar guía como revisada",
    "Read-aloud speed": "Velocidad de lectura",
    "Local voice": "Voz local",
    "Checking…": "Comprobando…",
    "Large text": "Texto grande",
    "Print selected": "Imprimir seleccionados",
    "Choose items to print": "Elija elementos para imprimir",
    "One-click Field kit": "Kit de campo en un clic",
    "Backup file path": "Ruta del archivo de copia",
    "(optional, for example a .ocb file)": "(opcional, por ejemplo un archivo .ocb)",
    "Backup password": "Contraseña de la copia",
    "(optional, never saved)": "(opcional, nunca se guarda)",
    "Prepare field kit": "Preparar kit de campo",
    "Build a printable field packet": "Crear un paquete de campo imprimible",
    "Saved presets": "Ajustes guardados",
    "Saved preset": "Ajuste guardado",
    "No saved presets": "No hay ajustes guardados",
    "Preset name": "Nombre del ajuste",
    "For example: Winter kit": "Por ejemplo: Kit de invierno",
    "Use and build": "Usar y crear",
    "Save current choices": "Guardar opciones actuales",
    "Delete preset": "Eliminar ajuste",
    "Packet title": "Título del paquete",
    "OffGrid field packet": "Paquete de campo OffGrid",
    "Cards and checklists": "Tarjetas y listas",
    "Saved notes and manuals": "Notas y manuales guardados",
    "Manual lines per excerpt": "Líneas de manual por extracto",
    "Build packet": "Crear paquete",
    "Print packet": "Imprimir paquete",
    "Download HTML": "Descargar HTML",
    "Download Markdown": "Descargar Markdown",
    "Download text": "Descargar texto",
    "Stop audio": "Detener audio",
    "Field commands": "Comandos de campo",
    "Command": "Comando",
    "next, repeat, water, first aid": "siguiente, repetir, agua, primeros auxilios",
    "Run command": "Ejecutar comando",
    "Command help": "Ayuda de comandos",
    "Field checklists": "Listas de campo",
    "Saved guides": "Guías guardadas",
    "LAN peers": "Pares en la red local",
    "Saved devices on your private network.": "Dispositivos guardados en su red privada.",
    "Paired devices": "Dispositivos emparejados",
    "Device name": "Nombre del dispositivo",
    "Kitchen tablet": "Tableta de la cocina",
    "Create pairing code": "Crear código de emparejamiento",
    "One-time pairing code:": "Código de emparejamiento de un solo uso:",
    "Revoke all paired devices": "Revocar todos los dispositivos emparejados",
    "Guard and pause events": "Eventos de guarda y pausa",
    "Filter guard events": "Filtrar eventos de guarda",
    "Filter by kind or reason": "Filtrar por tipo o motivo",
    "Local hub notes": "Notas del concentrador local",
    "No cloud account is needed.": "No se necesita una cuenta en la nube.",
    "Pairing codes expire and can be revoked one device at a time.":
      "Los códigos de emparejamiento vencen y se pueden revocar de a un dispositivo.",
    "Use explicit TLS settings on Studio when using shared Wi-Fi.":
      "Use ajustes TLS explícitos en Studio cuando use Wi-Fi compartido.",
    "Security center": "Centro de seguridad",
    "Export report": "Exportar informe",
    "Run checks": "Ejecutar comprobaciones",
    "Checking local posture…": "Comprobando la postura local…",
    "AI security fix": "Corrección de seguridad con IA",
    "Start AI fix": "Iniciar corrección con IA",
    "Past fix runs": "Correcciones anteriores",
    "Clear history": "Borrar historial",
    "Checks": "Comprobaciones",
    "Action checklist": "Lista de acciones",
    "Add incident note": "Añadir nota de incidente",
    "Title": "Título",
    "example: unknown USB drive found": "ejemplo: se encontró una unidad USB desconocida",
    "Detail": "Detalle",
    "Severity": "Gravedad",
    "Info": "Información",
    "Low": "Baja",
    "Medium": "Media",
    "High": "Alta",
    "Critical": "Crítica",
    "Save note": "Guardar nota",
    "Recent events": "Eventos recientes",
    "Acknowledge all": "Confirmar todos",
    "Guided security actions": "Acciones de seguridad guiadas",
    "Run safety checks": "Ejecutar comprobaciones de seguridad",
    "Undo history": "Historial de deshacer",
    "Action log": "Registro de acciones",
    "Security & Drone Center": "Centro de seguridad y drones",
    "Drone fleet and safe missions": "Flota de drones y misiones seguras",
    "Read-only · no flight commands": "Solo lectura · sin comandos de vuelo",
    "Export mission report": "Exportar informe de misión",
    "Drones": "Drones",
    "Add drone": "Añadir dron",
    "Name": "Nombre",
    "Garden scout": "Explorador del jardín",
    "Kind": "Tipo",
    "Simulator": "Simulador",
    "Quadcopter": "Cuadricóptero",
    "Fixed wing": "Ala fija",
    "Rover": "Vehículo terrestre",
    "Camera": "Cámara",
    "Local endpoint": "Punto de conexión local",
    "(optional, private LAN only)": "(opcional, solo red local privada)",
    "Notes": "Notas",
    "Plan a mission": "Planificar una misión",
    "Drone": "Dron",
    "Waypoints": "Puntos de ruta",
    "(one lat,lon per line)": "(una latitud,longitud por línea)",
    "Altitude (m)": "Altitud (m)",
    "Speed (m/s)": "Velocidad (m/s)",
    "Purpose": "Propósito",
    "Payload": "Carga útil",
    "Sensor": "Sensor",
    "Mapping": "Mapeo",
    "Sample": "Muestra",
    "Supplies": "Suministros",
    "None": "Ninguno",
    "Plan mission": "Planificar misión",
    "Read-only live telemetry": "Telemetría en vivo de solo lectura",
    "Private-LAN telemetry URL": "URL de telemetría de red local privada",
    "Read live telemetry (read-only)": "Leer telemetría en vivo (solo lectura)",
    "Preflight inputs from live telemetry": "Datos de preflight de la telemetría en vivo",
    "Review these values. The next Preflight check uses them. Nothing is sent to the aircraft.":
      "Revise estos valores. La próxima comprobación de preflight los usa. No se envía nada a la aeronave.",
    "Battery (%)": "Batería (%)",
    "GPS satellites": "Satélites GPS",
    "Distance (m)": "Distancia (m)",
    "Link is up": "Enlace activo",
    "Home point is set": "Punto de origen fijado",
    "Missions and activity log": "Misiones y registro de actividad",
    "Missions": "Misiones",
    "Activity log": "Registro de actividad",
    "Information library": "Biblioteca de información",
    "Your offline references and notes.": "Sus referencias y notas sin conexión.",
    "Search library": "Buscar en la biblioteca",
    "example: water purification": "ejemplo: purificación de agua",
    "Reader": "Lector",
    "Choose a result or saved file.": "Elija un resultado o archivo guardado.",
    "Saved notes": "Notas guardadas",
    "Filter notes by title or tag": "Filtrar notas por título o etiqueta",
    "example: water": "ejemplo: agua",
    "Save or edit a note": "Guardar o editar una nota",
    "Water filter checklist": "Lista del filtro de agua",
    "Tags / collections": "Etiquetas / colecciones",
    "(comma separated)": "(separadas por comas)",
    "water, tools": "agua, herramientas",
    "Text": "Texto",
    "Write what you want to remember.": "Escriba lo que quiere recordar.",
    "Replace an existing note with the same name": "Reemplazar una nota existente con el mismo nombre",
    "Cancel edit": "Cancelar edición",
    "Restore draft": "Restaurar borrador",
    "Discard draft": "Descartar borrador",
    "Reload latest note": "Recargar la última nota",
    "Undo last edit": "Deshacer última edición",
    "Collections": "Colecciones",
    "Your own documents": "Sus propios documentos",
    "My manuals": "Mis manuales",
    "Import and search local files offline. Files stay on this computer.":
      "Importe y busque archivos locales sin conexión. Los archivos se quedan en esta computadora.",
    "Import a manual": "Importar un manual",
    "Local file path": "Ruta del archivo local",
    "Full path to a file on this computer": "Ruta completa de un archivo en esta computadora",
    "example: Generator guide": "ejemplo: Guía del generador",
    "Import manual": "Importar manual",
    "Batch import file or folder paths": "Importar rutas de archivos o carpetas en lote",
    "(one per line)": "(una por línea)",
    "One local file or folder path per line": "Una ruta de archivo o carpeta local por línea",
    "Import batch": "Importar lote",
    "Imported manuals": "Manuales importados",
    "Search my manuals": "Buscar en mis manuales",
    "Words to find": "Palabras a buscar",
    "example: oil change": "ejemplo: cambio de aceite",
    "Manual reader": "Lector de manuales",
    "Choose a manual or search result.": "Elija un manual o resultado de búsqueda.",
    "Recently deleted": "Eliminados recientemente",
    "Refresh trash": "Actualizar papelera",
    "Empty trash": "Vaciar papelera",
    "Coding section": "Sección de programación",
    "Workspace files and the local coding team.": "Archivos del espacio de trabajo y el equipo local de programación.",
    "Workspace files": "Archivos del espacio de trabajo",
    "New project": "Proyecto nuevo",
    "garden-log": "registro-jardin",
    "Blank": "En blanco",
    "Python": "Python",
    "Web page": "Página web",
    "Create": "Crear",
    "Open and edit a file": "Abrir y editar un archivo",
    "Workspace path": "Ruta del espacio de trabajo",
    "Open": "Abrir",
    "File content": "Contenido del archivo",
    "Open a file to view or edit it.": "Abra un archivo para verlo o editarlo.",
    "Save file": "Guardar archivo",
    "Create empty file": "Crear archivo vacío",
    "Rename file": "Renombrar archivo",
    "Delete file": "Eliminar archivo",
    "Run a coding task": "Ejecutar una tarea de programación",
    "Task": "Tarea",
    "Add a health check endpoint and a small test.": "Añada un punto de comprobación de salud y una prueba pequeña.",
    "Start the embedded model only if needed for this task":
      "Iniciar el modelo integrado solo si esta tarea lo necesita",
    "Run task": "Ejecutar tarea",
    "Recent runs": "Ejecuciones recientes",
    "Git view": "Vista de Git",
    "Refresh Git view": "Actualizar vista de Git",
    "Changed files": "Archivos modificados",
    "Recent commits": "Commits recientes",
    "Change workbench": "Mesa de cambios",
    "Describe the change you want.": "Describa el cambio que quiere.",
    "Target file": "Archivo de destino",
    "(optional, workspace path)": "(opcional, ruta del espacio de trabajo)",
    "example: app.py": "ejemplo: app.py",
    "Propose change": "Proponer cambio",
    "Hint only": "Solo sugerencia",
    "Export change summary": "Exportar resumen del cambio",
    "Pending changes": "Cambios pendientes",
    "Undo last change": "Deshacer último cambio",
    "Workbench history": "Historial de la mesa de cambios",
    "Run allowed tests": "Ejecutar pruebas permitidas",
    "Test path": "Ruta de prueba",
    "Test runner": "Ejecutor de pruebas",
    "Run tests": "Ejecutar pruebas",
    "Guided setup": "Configuración guiada",
    "These limits keep the model and data inside your laptop budget.":
      "Estos límites mantienen el modelo y los datos dentro del presupuesto de su computadora.",
    "RAM limit (GB)": "Límite de RAM (GB)",
    "Disk space limit (GB)": "Límite de espacio en disco (GB)",
    "CPU threads": "Hilos de CPU",
    "VRAM limit (GB)": "Límite de VRAM (GB)",
    "Max model size (GB)": "Tamaño máximo del modelo (GB)",
    "Allow local GPU use": "Permitir el uso de la GPU local",
    "Load model only when needed": "Cargar el modelo solo cuando se necesite",
    "Save limits": "Guardar límites",
    "Checking model runtime…": "Comprobando el motor del modelo…",
    "Start model": "Iniciar modelo",
    "Stop model": "Detener modelo",
    "Cancel download": "Cancelar descarga",
    "Clean partial downloads": "Limpiar descargas parciales",
    "Model disk use": "Uso de disco del modelo",
    "Model catalog": "Catálogo de modelos",
    "Test local chat": "Probar chat local",
    "Prompt": "Indicación",
    "Say hello and name one use for this control center.":
      "Salude y diga un uso para este centro de mando.",
    "Send test prompt": "Enviar indicación de prueba",
    "Model health and repair": "Salud y reparación del modelo",
    "Check model health": "Comprobar salud del modelo",
    "Repair bad file": "Reparar archivo dañado",
    "Allow one verified download to repair the bad file":
      "Permitir una descarga verificada para reparar el archivo dañado",
    "Model proof and guard": "Prueba y guarda del modelo",
    "Not proven yet.": "Aún no probado.",
    "Guard: not reported.": "Guarda: sin informar.",
    "Model key": "Clave del modelo",
    "current model": "modelo actual",
    "Prove model works": "Probar que el modelo funciona",
    "Local-network model": "Modelo de red local",
    "Allow a trusted local-network OffGrid machine": "Permitir una máquina OffGrid de confianza en la red local",
    "Mode": "Modo",
    "Embedded local model only": "Solo modelo local integrado",
    "Use a local-network machine when the local model is busy or stopped":
      "Usar una máquina de la red local cuando el modelo local esté ocupado o detenido",
    "Prefer a local-network machine, fall back to embedded":
      "Preferir una máquina de la red local y usar el integrado como alternativa",
    "Machine name": "Nombre de la máquina",
    "Best trusted machine": "Mejor máquina de confianza",
    "Save network model settings": "Guardar ajustes del modelo de red",
    "Loopback local-model endpoint (Ollama)": "Punto de conexión local para modelos (Ollama)",
    "Use a loopback local-model endpoint": "Usar un punto de conexión local para modelos",
    "Loopback base URL": "URL base local",
    "(OpenAI-compatible, ending in /v1)": "(compatible con OpenAI, termina en /v1)",
    "Model name": "Nombre del modelo",
    "Save loopback endpoint settings": "Guardar ajustes del punto local",
    "Check endpoint": "Comprobar punto de conexión",
    "First start": "Primer inicio",
    "Set up OffGrid": "Configurar OffGrid",
    "Close setup": "Cerrar configuración",
    "This runs once. You can change limits later in System & Model. Nothing downloads or starts here.":
      "Esto se ejecuta una vez. Puede cambiar los límites más tarde en Sistema y modelo. Aquí no se descarga ni se inicia nada.",
    "Limits": "Límites",
    "Load the model only when needed": "Cargar el modelo solo cuando se necesite",
    "What to learn first": "Qué aprender primero",
    "Choose your goals. Topics are never limited — type anything you want below.":
      "Elija sus objetivos. Los temas nunca tienen límite: escriba lo que quiera abajo.",
    "Starter topics": "Temas iniciales",
    "Hold Ctrl or Command to choose more than one.": "Mantenga Ctrl o Command para elegir más de uno.",
    "Any other topics": "Otros temas",
    "(one per line, unlimited)": "(uno por línea, sin límite)",
    "example: solar water pumping bicycle repair first aid": "ejemplo: bombeo de agua solar reparación de bicicletas primeros auxilios",
    "Lesson order": "Orden de las lecciones",
    "Recommended order from my goals and progress": "Orden recomendado según mis objetivos y progreso",
    "I choose the order": "Yo elijo el orden",
    "Topic to add to order": "Tema para añadir al orden",
    "Offline phrase drills": "Ejercicios de frases sin conexión",
    "Language lab": "Laboratorio de idiomas",
    "Scout": "Scout",
    "Learn practical phrases for emergencies, medical help, travel and safety from the offline phrasebook. Spanish is always included; add or remove optional language packs below. No account, model or network is needed.":
      "Aprenda frases prácticas para emergencias, ayuda médica, viajes y seguridad con el libro de frases sin conexión. El español siempre se incluye; agregue o quite paquetes de idiomas opcionales abajo. No se necesita cuenta, modelo ni red.",
    "Language packs": "Paquetes de idiomas",
    "Optional language packs are small data files. Spanish is always included. Removing a pack keeps your progress in learning.json; add it again to continue where you left off.":
      "Los paquetes de idiomas opcionales son archivos de datos pequeños. El español siempre se incluye. Quitar un paquete conserva su progreso en learning.json; agréguelo de nuevo para continuar donde lo dejó.",
    "Add pack": "Agregar paquete",
    "Remove pack": "Quitar paquete",
    "Installed": "Instalado",
    "Not installed": "No instalado",
    "Core course": "Curso principal",
    "Included": "Incluido",
    "Tier 1 only": "Solo Nivel 1",
    "Tier 2 and Tier 3 not available yet": "Nivel 2 y Nivel 3 aún no disponibles",
    "Tiers": "Niveles",
    "No tier available yet": "Ningún nivel disponible aún",
    "No language packs are available.": "No hay paquetes de idiomas disponibles.",
    "Updating language packs…": "Actualizando paquetes de idiomas…",
    "Language pack added.": "Paquete de idiomas agregado.",
    "Language pack removed. Your progress is saved.": "Paquete de idiomas quitado. Su progreso está guardado.",
    "Language packs could not update.": "No se pudieron actualizar los paquetes de idiomas.",
    "Course": "Curso",
    "Phrase lesson": "Lección de frases",
    "Language progress": "Progreso de idiomas",
    "Phrases mastered": "Frases dominadas",
    "Daily goal": "Meta diaria",
    "Start daily lesson": "Iniciar lección diaria",
    "Practice due phrases": "Practicar frases pendientes",
    "Daily Spanish lesson": "Lección diaria de español",
    "Spanish review drill": "Repaso de frases en español",
    "Spanish phrase lesson": "Lección de frases en español",
    "Play audio": "Reproducir audio",
    "Your answer": "Su respuesta",
    "Check answer": "Comprobar respuesta",
    "Show phrase": "Mostrar frase",
    "I said it": "Lo dije",
    "Try again": "Intentar de nuevo",
    "Next phrase": "Siguiente frase",
    "Finish lesson": "Terminar lección",
    "Reading": "Lectura",
    "Writing": "Escritura",
    "Listening": "Escuchar",
    "Speaking": "Hablar",
    "New": "Nueva",
    "Learning": "Aprendiendo",
    "Mastered": "Dominada",
    "Due for review": "Para repasar",
    "Practice phrases": "Practicar frases",
    "Practice phrases due for review.": "Practicar frases pendientes de repaso.",
    "No phrases are due for review yet.": "Todavía no hay frases pendientes de repaso.",
    "No phrases loaded yet.": "Todavía no hay frases cargadas.",
    "Phrase groups": "Grupos de frases",
    "Phrase mastery": "Dominio de frases",
    "Source: the human-written OffGrid phrasebook.": "Fuente: el libro de frases de OffGrid escrito por personas.",
    "Source: the OffGrid phrasebook.": "Fuente: el libro de frases de OffGrid.",
    "starter set": "conjunto inicial",
    "not reviewed by a native speaker": "no revisado por un hablante nativo",
    "phrases": "frases",
    "reviewed": "revisado",
    "mesh text": "texto de malla",
    "UTF-8 bytes": "bytes UTF-8",
    "day": "día",
    "days": "días",
    "of": "de",
    "Pronunciation guide": "Guía de pronunciación",
    "Fits in one mesh text": "Cabe en un texto de malla",
    "Building offline phrase drills…": "Preparando ejercicios de frases sin conexión…",
    "Lesson complete.": "Lección completada.",
    "Lesson complete": "Lección completada",
    "Lesson complete. Progress saved locally.": "Lección completada. El progreso se guardó en local.",
    "Preparing local speech…": "Preparando voz local…",
    "Finished audio.": "Audio terminado.",
    "Audio stopped.": "Audio detenido.",
    "Playing with local speech. A Spanish voice is not verified on phone hardware.":
      "Reproduciendo con voz local. La voz en español no está verificada en hardware de teléfono.",
    "A voice for this language is not available or verified. Use the pronunciation guide.":
      "La voz para este idioma no está disponible o no está verificada. Use la guía de pronunciación.",
    "Local speech is not available. Use the pronunciation guide.":
      "La voz local no está disponible. Use la guía de pronunciación.",
    "Write the phrase first.": "Escriba primero la frase.",
    "Language drills refreshed.": "Ejercicios de idiomas actualizados.",
    "Listening drills use the local voice or the written pronunciation guide. Voice playback, speech recognition and model translation are unverified roadmap items.":
      "Los ejercicios de escucha usan la voz local o la guía de pronunciación escrita. La reproducción de voz, el reconocimiento de voz y la traducción con modelo son elementos de hoja de ruta no verificados.",
    "Reading and writing drills work offline and were checked in a real Android phone browser. Listening uses the local voice or the written pronunciation guide. Speaking is a self-check. A Spanish voice and speech recognition are not verified on phone hardware.":
      "Los ejercicios de lectura y escritura funcionan sin conexión y se comprobaron en un navegador de teléfono Android real. La escucha usa la voz local o la guía de pronunciación escrita. El habla es una autoevaluación. La voz en español y el reconocimiento de voz no están verificados en hardware de teléfono.",
    "Emergency help": "Ayuda de emergencia",
    "Medical": "Médico",
    "Travel essentials": "Viaje esencial",
    "Safety": "Seguridad",
    "Group": "Grupo",
    "practice": "práctica",
    "mastered": "dominadas",
    "Add to order": "Añadir al orden",
    "Experience": "Experiencia",
    "Beginner": "Principiante",
    "Some experience": "Alguna experiencia",
    "Experienced": "Con experiencia",
    "Minutes per session": "Minutos por sesión",
    "10 minutes": "10 minutos",
    "15 minutes": "15 minutos",
    "25 minutes": "25 minutos",
    "45 minutes": "45 minutos",
    "Mixed (recommended)": "Mixto (recomendado)",
    "Story missions": "Misiones de historia",
    "Puzzles and order steps": "Acertijos y pasos en orden",
    "Hands-on plans": "Planes prácticos",
    "Code practice": "Práctica de código",
    "Your situation": "Su situación",
    "(optional, private, local only)": "(opcional, privado, solo local)",
    "example: small apartment, bike commute, solar battery, want to grow food":
      "ejemplo: apartamento pequeño, viaje en bicicleta, batería solar, quiero cultivar alimentos",
    "Region or country": "Región o país",
    "example: Kenya, Canada, UK": "ejemplo: Kenia, Canadá, Reino Unido",
    "Preferred units": "Unidades preferidas",
    "Metric": "Métrico",
    "Imperial": "Imperial",
    "Local emergency number": "Número de emergencia local",
    "example: 911, 112, 000": "ejemplo: 911, 112, 000",
    "OffGrid shows this as a reminder. It never calls or sends it anywhere.":
      "OffGrid lo muestra como recordatorio. Nunca lo llama ni lo envía a ningún lugar.",
    "Use safe defaults": "Usar valores seguros",
    "Save and enter Command Center": "Guardar y entrar al Command Center",
    "Operating system": "Sistema operativo",
    "CPU": "CPU",
    "threads": "hilos",
    "Memory": "Memoria",
    "Disk free": "Espacio libre en disco",
    "Graphics": "Gráficos",
    "None detected": "Ninguno detectado",
    "Unknown": "Desconocido",
    "Workspace": "Espacio de trabajo",
    "This computer": "Esta computadora",
    "Language": "Idioma",
    "English": "English",
    "Español": "Español",
    "Learn practical phrases for your real life first, then survival, travel, everyday and social language. Every language is an optional pack; choose the language you speak and the language you want to learn below. No account, model or network is needed.":
      "Aprenda frases prácticas para su vida real primero, y luego supervivencia, viaje, vida diaria y lenguaje social. Cada idioma es un paquete opcional; elija el idioma que habla y el idioma que quiere aprender abajo. No se necesita cuenta, modelo ni red.",
    "Hi, I'm Scout. Pick a phrase set and we'll practice together.":
      "Hola, soy Scout. Elija un grupo de frases y practicamos juntos.",
    "I speak": "Yo hablo",
    "I learn": "Aprendo",
    "No language packs are installed yet. Add a language you want to learn below, or choose one in setup.":
      "Todavía no hay paquetes de idiomas instalados. Agregue abajo un idioma que quiera aprender o elíjalo en la configuración.",
    "Life First": "Vida primero",
    "Every pack opens with words for your life: medical and emergency help, water, travel, food and local safety. Scout uses your local profile where one is saved.":
      "Cada paquete abre con palabras para su vida: ayuda médica y de emergencia, agua, viaje, comida y seguridad local. Scout usa su perfil local cuando hay uno guardado.",
    "Start Life First lesson": "Iniciar lección de Vida primero",
    "Scenario library": "Biblioteca de escenarios",
    "Role-play the learner's side of emergency, travel, daily and social situations. Emergency scenarios come right after Life First; daily and casual scenarios unlock with deeper tiers.":
      "Represente el papel del estudiante en situaciones de emergencia, viaje, vida diaria y sociales. Los escenarios de emergencia vienen justo después de Vida primero; los de vida diaria y casual se desbloquean con niveles más profundos.",
    "Every language is an optional small data file. Removing a pack keeps your progress in learning.json; add it again to continue where you left off.":
      "Cada idioma es un archivo de datos opcional y pequeño. Quitar un paquete conserva su progreso en learning.json; agréguelo de nuevo para continuar donde lo dejó.",
    "Depth tiers": "Niveles de profundidad",
    "Tier 1 is survival phrases. Deeper tiers arrive language by language. This panel reports what is shipped and what is still missing.":
      "El Nivel 1 son frases de supervivencia. Los niveles más profundos llegan idioma por idioma. Este panel informa lo que está incluido y lo que aún falta.",
    "Tiers 2, 3 and 4 not available yet": "Niveles 2, 3 y 4 aún no disponibles",
    "Base language": "Idioma base",
    "No language is loaded yet. Add a pack to open Life First.":
      "Todavía no hay un idioma cargado. Agregue un paquete para abrir Vida primero.",
    "Based on your saved local profile.": "Según su perfil local guardado.",
    "Using sensible off-grid and travel defaults. Add your local profile to tune this.":
      "Usando valores razonables para fuera de la red y viaje. Agregue su perfil local para ajustarlo.",
    "gap": "falta",
    "Still missing": "Aún falta",
    "No scenario is available for this language yet.":
      "Todavía no hay escenarios disponibles para este idioma.",
    "Scenarios": "Escenarios",
    "locked": "bloqueado",
    "Locked": "Bloqueado",
    "Play scenario": "Jugar escenario",
    "You play": "Usted hace",
    "Scout plays": "Scout hace",
    "turns": "turnos",
    "scenarios": "escenarios",
    "No tier report is loaded yet.": "Todavía no hay un informe de niveles cargado.",
    "Available": "Disponible",
    "Content present, practice not available": "Contenido presente, práctica no disponible",
    "Not available yet": "Aún no disponible",
    "Not yet": "Aún no",
    "Next tier": "Siguiente nivel",
    "Tier": "Nivel",
    "real": "real",
    "partial": "parcial",
    "architecture only": "solo arquitectura",
    "unverified for": "sin verificar para",
    "No language selected.": "Ningún idioma seleccionado.",
    "Emergency": "Emergencia",
    "Travel practical": "Viaje práctico",
    "Daily life": "Vida diaria",
    "Casual and social": "Casual y social",
    "Medical and emergency": "Médico y emergencia",
    "Power and water": "Energía y agua",
    "Travel and safety": "Viaje y seguridad",
    "Food": "Comida",
    "Safety and people": "Seguridad y personas",
    "Region and local rules": "Región y normas locales",
    "Rig and system": "Equipo y sistema",
    "Call for medical help": "Llamar para ayuda médica",
    "Warn others about danger": "Avisar del peligro",
    "Ask for medicine": "Pedir medicina",
    "Fire emergency": "Emergencia de incendio",
    "Accident on the road": "Accidente en el camino",
    "Lost on the road": "Perdido en el camino",
    "Find safe water and food": "Encontrar agua y comida segura",
    "Find medical help on a trip": "Buscar ayuda médica de viaje",
    "Shelter for the night": "Refugio para la noche",
    "Find directions": "Pedir indicaciones",
    "New pack is ready. Let's take a look together.":
      "El paquete nuevo está listo. Vamos a verlo juntos.",
    "I'll show one phrase at a time. No rush.":
      "Te mostraré una frase a la vez. Sin prisa.",
    "Let's look at this one together.": "Veamos esta juntos.",
    "Nice — you got it.": "Bien — lo lograste.",
    "No problem. Take another look. We will try again.":
      "No hay problema. Mira otra vez. Lo intentamos de nuevo.",
    "You said it clearly. Proud of you.": "Lo dijiste con claridad. Orgulloso de ti.",
    "Good session today. Rest well. Come back when you want.":
      "Buena sesión hoy. Descanse. Vuelva cuando quiera.",
    "All done for now. Scout is resting.": "Todo listo por ahora. Scout descansa.",
    "Hi, I'm Scout. Pick a mission and we'll learn together. No streaks, no pressure.":
      "Hola, soy Scout. Elige una misión y aprenderemos juntos. Sin rachas ni presión.",
    "Proud of you. Pick the next mission when you are ready.":
      "Orgulloso de ti. Elige la próxima misión cuando quieras.",
    "same language": "mismo idioma",
    "Base and target are the same language. Choose a different base language or add another pack to learn this one.":
      "El idioma base y el idioma de destino son el mismo. Elija otro idioma base o agregue otro paquete para aprender este.",
    "The non-player line is in English because a base-language script is not available yet.":
      "La línea del otro personaje está en inglés porque todavía no hay un guion en el idioma base."
  };

  const SUPPORTED = ["en", "es"];
  const LANGUAGE_LABELS = {
    en: "English", es: "Español", zh: "中文", hi: "हिन्दी", fr: "Français",
    ar: "العربية", bn: "বাংলা", pt: "Português", ru: "Русский", de: "Deutsch",
    ja: "日本語", it: "Italiano", ko: "한국어", tr: "Türkçe", vi: "Tiếng Việt",
    id: "Bahasa Indonesia", ur: "اردو", pl: "Polski"
  };
  const ATTRS = ["placeholder", "aria-label", "title", "alt"];
  const SKIP_TAGS = new Set(["SCRIPT", "STYLE", "NOSCRIPT", "CODE", "PRE", "TEXTAREA"]);
  const normalize = (value) => String(value == null ? "" : value).replace(/\s+/g, " ").trim();
  const normalizeCode = (value) => {
    const raw = String(value == null ? "" : value).trim().toLowerCase().split(/[-_]/)[0];
    return /^[a-z]{2,12}$/.test(raw) ? raw : "en";
  };
  let current = "en";

  const detect = () => {
    try {
      const params = new URLSearchParams(window.location.search || "");
      const fromUrl = params.get("lang");
      if (fromUrl) return normalizeCode(fromUrl);
    } catch (error) { /* keep looking */ }
    try {
      const navigatorCode = String(window.navigator.language || "").toLowerCase();
      if (navigatorCode.startsWith("es")) return "es";
      if (navigatorCode) return normalizeCode(navigatorCode);
    } catch (error) { /* keep looking */ }
    return "en";
  };

  current = detect();

  const lookup = (value) => {
    if (current !== "es") return null;
    const key = normalize(value);
    return Object.prototype.hasOwnProperty.call(ES, key) ? ES[key] : null;
  };

  const translateValue = (value) => {
    const raw = String(value == null ? "" : value);
    const match = raw.match(/^(\s*)([\s\S]*?)(\s*)$/);
    if (!match) return raw;
    const translated = lookup(match[2]);
    if (translated === null) return raw;
    return match[1] + translated + match[3];
  };

  const t = (value, fallback) => {
    const translated = lookup(value);
    if (translated !== null) return translated;
    return fallback === undefined ? String(value == null ? "" : value) : String(fallback);
  };

  let applying = false;
  const apply = (root) => {
    if (current !== "es") return;
    const base = root || document.body;
    if (!base) return;
    applying = true;
    try {
      if (base.nodeType === 3) {
        const next = translateValue(base.nodeValue);
        if (next !== base.nodeValue) base.nodeValue = next;
        return;
      }
      if (base.nodeType !== 1 && base.nodeType !== 9 && base.nodeType !== 11) return;
      if (base.nodeType === 1 && SKIP_TAGS.has(String(base.tagName || "").toUpperCase())) return;
      const walker = document.createTreeWalker(base, NodeFilter.SHOW_TEXT, {
        acceptNode(node) {
          const parent = node.parentElement;
          if (parent && SKIP_TAGS.has(String(parent.tagName || "").toUpperCase())) {
            return NodeFilter.FILTER_REJECT;
          }
          return normalize(node.nodeValue) ? NodeFilter.FILTER_ACCEPT : NodeFilter.FILTER_SKIP;
        }
      });
      let node = walker.nextNode();
      while (node) {
        const next = translateValue(node.nodeValue);
        if (next !== node.nodeValue) node.nodeValue = next;
        node = walker.nextNode();
      }
      const elements = base.querySelectorAll ? [base, ...base.querySelectorAll("*")] : [];
      for (const element of elements) {
        if (element.nodeType !== 1 || SKIP_TAGS.has(String(element.tagName || "").toUpperCase())) continue;
        for (const name of ATTRS) {
          if (!element.hasAttribute(name)) continue;
          const value = element.getAttribute(name);
          const next = lookup(value);
          if (next !== null && next !== value) element.setAttribute(name, next);
        }
      }
      if (base === document.body) {
        const nextTitle = lookup(document.title);
        if (nextTitle !== null) document.title = nextTitle;
      }
    } finally {
      applying = false;
    }
  };

  const observers = new WeakMap();
  const observe = (root) => {
    if (!root || typeof MutationObserver !== "function" || observers.has(root) || current !== "es") return;
    let observer = null;
    const flush = (records) => {
      if (applying || current !== "es") return;
      for (const record of records) {
        if (record.type === "childList") {
          record.addedNodes.forEach((node) => apply(node));
        } else if (record.type === "characterData") {
          const next = translateValue(record.target.nodeValue);
          if (next !== record.target.nodeValue) {
            applying = true;
            record.target.nodeValue = next;
            applying = false;
          }
        } else if (record.type === "attributes") {
          const element = record.target;
          const value = element.getAttribute(record.attributeName);
          const next = lookup(value);
          if (next !== null && next !== value) {
            applying = true;
            element.setAttribute(record.attributeName, next);
            applying = false;
          }
        }
      }
      if (observer) observer.takeRecords();
    };
    observer = new MutationObserver(flush);
    observer.observe(root, {
      childList: true,
      subtree: true,
      characterData: true,
      attributes: true,
      attributeFilter: ATTRS,
    });
    observers.set(root, observer);
  };

  const injectPicker = () => {
    if (!document.body || document.getElementById("offgrid-language-picker")) return;
    const host = document.querySelector(".topbar .top-chips") || document.querySelector(".topbar") || document.querySelector(".sidebar");
    if (!host) return;
    const box = document.createElement("div");
    box.id = "offgrid-language-picker";
    box.className = "offgrid-language-picker";
    const select = document.createElement("select");
    select.id = "offgrid-language-select";
    select.setAttribute("aria-label", t("Language"));
    const codes = SUPPORTED.slice();
    if (current && !codes.includes(current)) codes.push(current);
    for (const code of codes) {
      const option = document.createElement("option");
      option.value = code;
      option.textContent = LANGUAGE_LABELS[code] || code.toUpperCase();
      if (code === current) option.selected = true;
      select.appendChild(option);
    }
    select.addEventListener("change", () => setLang(select.value));
    box.appendChild(select);
    host.appendChild(box);
  };

  const setLang = (code) => {
    const next = normalizeCode(code);
    try {
      const url = new URL(window.location.href);
      url.searchParams.set("lang", next);
      window.location.href = url.pathname + url.search + url.hash;
    } catch (error) {
      window.location.reload();
    }
  };

  let started = false;
  const start = () => {
    if (started) return;
    started = true;
    if (document.documentElement) document.documentElement.lang = current;
    apply(document.body);
    injectPicker();
    // Only the shell is observed.  Main panels and logs can hold user text,
    // so their dynamic text is translated at the source instead.
    observe(document.querySelector(".sidebar"));
    observe(document.querySelector(".topbar"));
  };

  const boot = () => {
    let explicit = "";
    try {
      explicit = new URLSearchParams(window.location.search || "").get("lang") || "";
    } catch (error) { /* no URL choice */ }
    if (explicit) {
      current = normalizeCode(explicit);
      start();
      return;
    }
    if (typeof fetch !== "function") {
      start();
      return;
    }
    // Follow the language chosen in setup (base language) when no URL
    // override exists. Unknown translations fall back to English.
    let settled = false;
    const fallback = () => {
      if (settled) return;
      settled = true;
      current = detect();
      start();
    };
    const timer = setTimeout(fallback, 900);
    fetch("/api/language-choice", {
      headers: { Accept: "application/json" },
      credentials: "same-origin",
      cache: "no-store"
    })
      .then((response) => (response && response.ok ? response.json() : null))
      .then((data) => {
        if (settled) return;
        const chosen = data && data.language ? normalizeCode(data.language) : "";
        current = chosen || detect();
        settled = true;
        clearTimeout(timer);
        start();
      })
      .catch(() => {
        clearTimeout(timer);
        fallback();
      });
  };

  window.OffGridI18n = {
    lang: () => current,
    t,
    apply,
    observe,
    setLang,
    strings: ES,
    supported: SUPPORTED.slice(),
  };

  if (document.readyState === "loading" && !document.body) {
    document.addEventListener("DOMContentLoaded", boot, { once: true });
  } else {
    boot();
  }
})();

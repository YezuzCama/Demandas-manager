# Demandas-manager

Este proyecto, titulado Gestor de Demandas, es una herramienta de automatización en Python diseñada para abogados o despachos jurídicos que necesitan digitalizar, organizar y catalogar expedientes de forma inteligente.A grandes rasgos, el script toma una carpeta desordenada de Google Drive y la convierte en una base de datos local estructurada y fácil de consultar.Aquí tienes los puntos clave de lo que hace el código:

1. Conexión y Descarga (Cloud to Local)Integración con Google Drive: Utiliza la API de Google (vía PyDrive2) para autenticarse y descargar carpetas completas de forma recursiva.Extracción de IDs: El usuario solo necesita pegar el enlace de la carpeta de Drive y el programa identifica automáticamente el ID para empezar la descarga.
2. Procesamiento Inteligente de DocumentosLectura y OCR: Intenta extraer texto directamente de los PDFs con pdfplumber. 
Si el archivo es una imagen o un escaneo de mala calidad, activa automáticamente un motor de OCR (Tesseract) para "leer" el contenido visualmente.Parsing Heurístico: Busca patrones específicos en el texto para extraer datos críticos:Nombre del demandado.Número de expediente.Fecha de la demanda.
Monto económico reclamado.Estado o municipio.
3. Organización y EstandarizaciónRenombrado Automático: Cambia los nombres de archivos genéricos por un formato estandarizado: YYYY-MM-DD_Nombre_Demandado_ExpedienteXXXX.pdf.Estructura de Carpetas: Clasifica los archivos físicamente en una jerarquía de Año / Mes (ej. Demandas/2026/Marzo/).Base de Datos: Guarda todos los metadatos extraídos en un archivo de SQLite (demandas.db), lo que permite búsquedas rápidas sin tener que abrir los archivos.
4. Interfaz de Usuario (GUI)Incluye una ventana básica construida en Tkinter que permite:Lanzar el proceso de descarga y organización.
Visualizar una lista de todas las demandas registradas.Abrir los archivos directamente con el visor de PDF del sistema con un solo clic.
Tecnologías Principales utilizadas:ComponenteLibreríasInterfazTkinterBase de DatosSQLite3NubePyDrive2 (Google Drive API)Procesamiento PDFpdfplumber, PyMuPDF (fitz)Visión ArtificialTesseract OCR (pytesseract)

#!/usr/bin/env python3
"""
gestor_demandas.py

Script para:
- Conectar a Google Drive (OAuth2) y descargar una carpeta completa.
- Organizar archivos en estructura Demandas/<Año>/<Mes>/ basada en fecha.
- Extraer datos (parsing + OCR) de PDFs.
- Renombrar archivos con formato YYYY-MM-DD_Nombre_Demandado_ExpedienteXXXX.pdf.
- Guardar metadatos en SQLite.
- Interfaz básica con Tkinter para listar y abrir archivos.

Requisitos: ver instrucciones en el README (Tesseract, credentials.json, pip install ...).
"""

import os
import re
import sys
import shutil
import sqlite3
import datetime
from pathlib import Path
from tkinter import Tk, Button, Listbox, END, filedialog, messagebox, simpledialog
import logging

# Google Drive
from pydrive2.auth import GoogleAuth
from pydrive2.drive import GoogleDrive

# PDF / OCR
import pdfplumber
from PIL import Image
import pytesseract
import fitz  # PyMuPDF

# ---------- Config ----------
DB_FILE = "demandas.db"
TMP_DIR_NAME = "__tmp_drive_download"
MONTHS = {
    1: "Enero", 2: "Febrero", 3: "Marzo", 4: "Abril", 5: "Mayo", 6: "Junio",
    7: "Julio", 8: "Agosto", 9: "Septiembre", 10: "Octubre", 11: "Noviembre", 12: "Diciembre"
}

# Logging
logging.basicConfig(level=logging.INFO,
                    format='%(asctime)s %(levelname)s: %(message)s')

# ---------- Database ----------


def init_db(db_path=DB_FILE):
    conn = sqlite3.connect(db_path)
    c = conn.cursor()
    c.execute('''
        CREATE TABLE IF NOT EXISTS demandas (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            nombre_demandado TEXT,
            expediente TEXT,
            estado_municipio TEXT,
            fecha_demanda TEXT,
            monto TEXT,
            ruta_archivo TEXT
        )
    ''')
    conn.commit()
    return conn

# ---------- Google Drive helpers ----------


def auth_drive(credentials_path="credentials.json"):
    """
    Autentica usando PyDrive2. Requiere credentials.json (OAuth client).
    Guarda/recarga credenciales automáticamente.
    """
    gauth = GoogleAuth()
    # intenta cargar credenciales guardadas
    if os.path.exists("credentials.json"):
        try:
            gauth.LoadCredentialsFile("credentials.json")
        except Exception:
            logging.debug(
                "No se pudo cargar credentials.json con PyDrive2, se procederá a auth interactiva.")
    # flujo interactivo si no hay credenciales válidas
    if gauth.credentials is None:
        gauth.LocalWebserverAuth()  # abre navegador
    elif gauth.access_token_expired:
        gauth.Refresh()
    else:
        gauth.Authorize()
    gauth.SaveCredentialsFile("credentials.json")
    drive = GoogleDrive(gauth)
    return drive


def folder_id_from_url(url):
    """
    Extrae folder id de un enlace de Drive.
    Soporta /folders/<id> y ?id=<id>
    """
    if not url:
        return None
    m = re.search(r'/folders/([a-zA-Z0-9_-]+)', url)
    if m:
        return m.group(1)
    m = re.search(r'id=([a-zA-Z0-9_-]+)', url)
    if m:
        return m.group(1)
    return None


def download_folder_recursive(drive, folder_id, dest_path):
    """
    Descarga recursivamente todos los archivos y subcarpetas de folder_id a dest_path.
    """
    os.makedirs(dest_path, exist_ok=True)
    query = f"'{folder_id}' in parents and trashed=false"
    file_list = drive.ListFile({'q': query}).GetList()
    for f in file_list:
        title = f.get('title')
        mime = f.get('mimeType')
        file_id = f.get('id')
        try:
            if mime == 'application/vnd.google-apps.folder':
                subdir = os.path.join(dest_path, title)
                download_folder_recursive(drive, file_id, subdir)
            else:
                out_path = os.path.join(dest_path, title)
                # Si el archivo ya existe, añade sufijo para evitar sobreescritura
                out_path = unique_path(out_path)
                logging.info(f"Descargando: {title} -> {out_path}")
                f.GetContentFile(out_path)
        except Exception as e:
            logging.error(f"Error descargando {title}: {e}")


def unique_path(path):
    """
    Si path existe, genera uno con sufijo _1, _2, ...
    """
    p = Path(path)
    if not p.exists():
        return str(p)
    base = p.stem
    ext = p.suffix
    parent = p.parent
    i = 1
    while True:
        candidate = parent / f"{base}_{i}{ext}"
        if not candidate.exists():
            return str(candidate)
        i += 1

# ---------- PDF text extraction (pdfplumber + OCR fallback) ----------


def extract_text_from_pdf(pdf_path):
    """
    Intenta extraer texto con pdfplumber; si falla o el texto es muy corto, usa OCR por página (PyMuPDF + pytesseract).
    """
    text = ""
    try:
        with pdfplumber.open(pdf_path) as pdf:
            for page in pdf.pages:
                page_text = page.extract_text() or ""
                text += page_text + "\n"
    except Exception as e:
        logging.warning(f"pdfplumber falló para {pdf_path}: {e}")

    # si el texto extraído es muy corto, usar OCR
    if len(text.strip()) < 50:
        logging.info(f"Texto insuficiente, aplicando OCR a {pdf_path}")
        text = ocr_pdf_with_pymupdf(pdf_path)
    return text


def ocr_pdf_with_pymupdf(pdf_path, dpi=200, lang='spa'):
    """
    Renderiza cada página con PyMuPDF (fitz) y aplica pytesseract.
    """
    text = ""
    try:
        doc = fitz.open(pdf_path)
        for page in doc:
            pix = page.get_pixmap(dpi=dpi)
            mode = "RGB" if pix.n < 4 else "RGBA"
            img = Image.frombytes(mode, [pix.width, pix.height], pix.samples)
            page_text = pytesseract.image_to_string(img, lang=lang)
            text += page_text + "\n"
    except Exception as e:
        logging.error(f"OCR falló para {pdf_path}: {e}")
    return text

# ---------- Parsing heurístico de campos ----------


def parse_fields_from_text(text):
    """
    Heurísticas para extraer:
    - nombre_demandado
    - expediente
    - estado_municipio
    - fecha_demanda
    - monto

    Ajusta las expresiones regulares según tus plantillas reales.
    """
    # Normalizar espacios
    t = re.sub(r'\s+', ' ', text)

    # Nombre demandado: busca etiquetas comunes
    nombre = first_group(
        r'(?:Nombre del demandad[oa]|Demandado|Demandada)[:\s\-]*([A-ZÁÉÍÓÚÑ][\w\s\.\-\,]{2,200})', t, flags=re.I)
    if not nombre:
        nombre = "Desconocido"

    # Expediente: números, guiones, letras
    expediente = first_group(
        r'(?:Expediente|No\.? de expediente|Folio)[:\s]*([A-Z0-9\-\/]{3,50})', t, flags=re.I)
    if not expediente:
        expediente = "Desconocido"

    # Fecha: varios formatos dd/mm/yyyy, yyyy-mm-dd, etc.
    fecha = first_group(r'(\d{1,2}[\/\-]\d{1,2}[\/\-]\d{2,4})', t)
    fecha_iso = None
    if fecha:
        fecha_iso = normalize_date_string(fecha)

    # Monto: busca $ y números
    monto = first_group(r'\$\s*([0-9\.,]+)', t)
    if not monto:
        monto = "Desconocido"

    # Estado o municipio: etiquetas simples
    estado = first_group(
        r'(?:Estado|Municipio)[:\s]*([A-ZÁÉÍÓÚÑ\w\s\-]{2,80})', t, flags=re.I)
    if not estado:
        estado = "Desconocido"

    return {
        'nombre': nombre.strip(),
        'expediente': expediente.strip(),
        'fecha': fecha_iso,
        'monto': monto.strip(),
        'estado': estado.strip()
    }


def first_group(pattern, text, flags=0):
    m = re.search(pattern, text, flags)
    return m.group(1).strip() if m else None


def normalize_date_string(s):
    """
    Intenta convertir fechas comunes a ISO YYYY-MM-DD.
    """
    s = s.replace('.', '/').replace('-', '/')
    parts = s.split('/')
    try:
        if len(parts) == 3:
            d, m, y = parts
            d = int(d)
            m = int(m)
            y = int(y)
            if y < 100:  # 2-digit year
                y += 2000
            dt = datetime.date(y, m, d)
            return dt.isoformat()
    except Exception:
        pass
    # fallback: intenta parseo con fromisoformat
    try:
        return datetime.date.fromisoformat(s).isoformat()
    except Exception:
        return None

# ---------- Organización y renombrado ----------


def sanitize_filename(name):
    # elimina caracteres inválidos
    return re.sub(r'[\\/:"*?<>|]+', '_', name)


def organize_file_and_record(src_path, dest_base, conn):
    """
    - Extrae texto
    - Extrae campos
    - Determina fecha (campo o mtime)
    - Crea carpeta Year/Month
    - Renombra y mueve archivo
    - Inserta registro en DB
    """
    src = Path(src_path)
    if not src.exists():
        logging.warning(f"Archivo no encontrado: {src_path}")
        return

    # Extraer texto
    text = extract_text_from_pdf(str(src))
    fields = parse_fields_from_text(text)

    # Determinar fecha
    fecha_iso = fields.get('fecha')
    if fecha_iso:
        try:
            dt = datetime.date.fromisoformat(fecha_iso)
        except Exception:
            dt = datetime.date.fromtimestamp(src.stat().st_mtime)
    else:
        dt = datetime.date.fromtimestamp(src.stat().st_mtime)

    year = dt.year
    month_name = MONTHS.get(dt.month, f"Mes{dt.month}")

    # Crear carpeta destino
    dest_dir = Path(dest_base) / "Demandas" / str(year) / month_name
    dest_dir.mkdir(parents=True, exist_ok=True)

    # Formato de nombre: YYYY-MM-DD_Nombre_Demandado_ExpedienteXXXX.pdf
    nombre_safe = sanitize_filename(fields['nombre'].replace(
        ' ', '_')) if fields['nombre'] else "Desconocido"
    expediente_safe = sanitize_filename(
        fields['expediente']) if fields['expediente'] else "Desconocido"
    new_filename = f"{dt.isoformat()}_{nombre_safe}_Expediente{expediente_safe}{src.suffix.lower()}"
    new_path = dest_dir / new_filename
    new_path = Path(unique_path(str(new_path)))

    # Mover archivo
    try:
        shutil.move(str(src), str(new_path))
        logging.info(f"Movido: {src} -> {new_path}")
    except Exception as e:
        logging.error(f"No se pudo mover {src} a {new_path}: {e}")
        return

    # Insertar en DB
    c = conn.cursor()
    c.execute('''
        INSERT INTO demandas (nombre_demandado, expediente, estado_municipio, fecha_demanda, monto, ruta_archivo)
        VALUES (?, ?, ?, ?, ?, ?)
    ''', (fields['nombre'], fields['expediente'], fields['estado'], dt.isoformat(), fields['monto'], str(new_path)))
    conn.commit()

# ---------- Interfaz básica (Tkinter) ----------


class DemandasApp:
    def __init__(self, root, conn):
        self.conn = conn
        self.root = root
        root.title("Gestor de Demandas")
        root.geometry("900x600")

        Button(root, text="Descargar y procesar carpeta Drive",
               command=self.process_drive_folder).pack(pady=6)
        Button(root, text="Refrescar listado",
               command=self.refresh_list).pack(pady=2)

        self.listbox = Listbox(root, width=140, height=30)
        self.listbox.pack(padx=8, pady=8)

        Button(root, text="Abrir archivo seleccionado",
               command=self.open_selected).pack(pady=6)

        self.refresh_list()

    def process_drive_folder(self):
        # Pedir URL de Drive
        url = simpledialog.askstring(
            "Carpeta Drive", "Pega el enlace de la carpeta de Google Drive:")
        if not url:
            return
        folder_id = folder_id_from_url(url)
        if not folder_id:
            messagebox.showerror(
                "Error", "No se pudo extraer el ID de la carpeta desde la URL.")
            return

        # Pedir carpeta destino local
        dest = filedialog.askdirectory(
            title="Selecciona carpeta destino local")
        if not dest:
            return

        # Autenticación y descarga
        try:
            drive = auth_drive()
        except Exception as e:
            messagebox.showerror(
                "Auth error", f"No se pudo autenticar con Google Drive: {e}")
            return

        tmp_dir = Path(dest) / TMP_DIR_NAME
        if tmp_dir.exists():
            shutil.rmtree(tmp_dir)
        tmp_dir.mkdir(parents=True, exist_ok=True)

        try:
            download_folder_recursive(drive, folder_id, str(tmp_dir))
        except Exception as e:
            messagebox.showerror(
                "Download error", f"Error descargando carpeta: {e}")
            return

        # Procesar archivos descargados
        processed = 0
        for f in tmp_dir.rglob("*"):
            if f.is_file():
                # Procesar solo PDFs por ahora; puedes ampliar a .docx con python-docx si lo deseas
                if f.suffix.lower() == ".pdf":
                    try:
                        organize_file_and_record(str(f), dest, self.conn)
                        processed += 1
                    except Exception as e:
                        logging.error(f"Error procesando {f}: {e}")
                else:
                    # mover otros archivos a carpeta general dentro de Demandas
                    other_dest = Path(dest) / "Demandas" / "Otros"
                    other_dest.mkdir(parents=True, exist_ok=True)
                    try:
                        shutil.move(str(f), str(other_dest / f.name))
                    except Exception:
                        pass

        # limpiar tmp
        try:
            shutil.rmtree(tmp_dir)
        except Exception:
            pass

        messagebox.showinfo(
            "Completado", f"Procesados {processed} archivos PDF.")
        self.refresh_list()

    def refresh_list(self):
        self.listbox.delete(0, END)
        c = self.conn.cursor()
        for row in c.execute("SELECT id, nombre_demandado, expediente, fecha_demanda, ruta_archivo FROM demandas ORDER BY fecha_demanda DESC"):
            display = f"{row[0]} | {row[1]} | {row[2]} | {row[3]} | {row[4]}"
            self.listbox.insert(END, display)

    def open_selected(self):
        sel = self.listbox.curselection()
        if not sel:
            return
        line = self.listbox.get(sel[0])
        path = line.split("|")[-1].strip()
        try:
            if sys.platform.startswith('win'):
                os.startfile(path)
            elif sys.platform.startswith('darwin'):
                os.system(f'open "{path}"')
            else:
                os.system(f'xdg-open "{path}"')
        except Exception as e:
            messagebox.showerror("Error", f"No se pudo abrir el archivo: {e}")

# ---------- Main ----------


def main():
    conn = init_db()
    root = Tk()
    app = DemandasApp(root, conn)
    root.mainloop()
    conn.close()


if __name__ == "__main__":
    main()

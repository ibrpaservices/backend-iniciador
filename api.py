from fastapi import FastAPI, HTTPException, Request
from pydantic import BaseModel
import gspread
from oauth2client.service_account import ServiceAccountCredentials
import os
import json
import hashlib
import hmac
import smtplib
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.mime.base import MIMEBase
from email import encoders
import base64
from datetime import datetime

app = FastAPI()

# =========================================================
# CONFIGURACIÓN Y CONSTANTES (Traídas de tu GAS)
# =========================================================

# ID de tu Hoja de Cálculo (Es más seguro usar ID que nombre)
SPREADSHEET_ID = "1aVGQzGrodyQYVxZfyC6Qig9OM4DIDZpyaPQwQM5O0bM"
HOJA_CLIENTES = "Clientes"
HOJA_RUTAS = "Rutas"
HOJA_REPORTES = "Reportes"

# Credenciales de Seguridad
SECRET_KEY = "NujKyjNzvVnQRVe5Sm9HaRuV7wzTqgDqSjRUb9JTtoyuV3ddyngPFHppZA4EkZKknri5XSeXPxYQooxKDmNyKiV52Uj3jphg7gfvupJKKgCtq5yfmM72kbtdcyQRe4LE"
MASTER_KEY_FERNET = "R6B73CEp-YtVP1KecmsOSW7xBbEbO1ZNpisR-By7wMw="

# Configuración de Email (SMTP)
EMAIL_SOPORTE = "ibrpaservices@gmail.com"
# Estas variables las pondremos en Vercel (Environment Variables)
SMTP_USER = os.environ.get("SMTP_USER") # Tu correo gmail completo
SMTP_PASS = os.environ.get("SMTP_PASS") # Tu contraseña de aplicación (NO la normal)

# Modelo de datos para el reporte de error (POST)
class ReporteModel(BaseModel):
    accion: str
    cliente_id: str = "No especificado"
    version: str = "Desconocida"
    timestamp: str = None
    mensaje_usuario: str = "Sin mensaje"
    logs: str = "No hay logs"
    captura: str = None # Base64 string

# =========================================================
# FUNCIONES AUXILIARES
# =========================================================

def conectar_sheet(nombre_hoja):
    """Conecta a Google Sheets usando credenciales de entorno"""
    creds_json = json.loads(os.environ.get("GOOGLE_CREDS"))
    scope = ["https://spreadsheets.google.com/feeds", "https://www.googleapis.com/auth/drive"]
    creds = ServiceAccountCredentials.from_json_keyfile_dict(creds_json, scope)
    client = gspread.authorize(creds)
    # Abrimos por ID para mayor precisión
    sheet = client.open_by_key(SPREADSHEET_ID).worksheet(nombre_hoja)
    return sheet

def firmar_respuesta(cliente_id, status):
    """Replica tu función firmarRespuesta de GAS"""
    mensaje = f"{str(cliente_id).strip()}{str(status).strip()}"
    firma = hmac.new(
        SECRET_KEY.encode('utf-8'),
        mensaje.encode('utf-8'),
        hashlib.sha256
    ).hexdigest()
    return firma

def enviar_email_smtp(data: ReporteModel):
    """Replica tu función enviarEmailReporte pero usando SMTP estándar"""
    if not SMTP_USER or not SMTP_PASS:
        print("ERROR: Faltan credenciales SMTP")
        return

    msg = MIMEMultipart()
    msg['From'] = SMTP_USER
    msg['To'] = EMAIL_SOPORTE
    msg['Subject'] = f"[REPORTE ERROR] {data.cliente_id} - {datetime.now().strftime('%d/%m/%Y %H:%M')}"

    # Cuerpo HTML (Copiado de tu GAS y adaptado a Python f-string)
    html_body = f"""
    <div style="font-family: Arial, sans-serif; color: #333; max-width: 800px; margin: 0 auto;">
      <div style="background-color: #020B1C; color: white; padding: 20px; border-radius: 5px 5px 0 0;">
        <h1 style="margin: 0; color: #FFC107;">🔧 IB RPA - Reporte de Error</h1>
      </div>
      <div style="background-color: #f9f9f9; padding: 20px; border-left: 4px solid #1B99AA;">
        <h2 style="color: #D32F2F; margin-top: 0;">⚠ Nuevo Reporte Recibido (Vía Python API)</h2>
        <p><strong>Cliente ID:</strong> {data.cliente_id}</p>
        <p><strong>Versión:</strong> {data.version}</p>
        <hr>
        <h3>Mensaje:</h3>
        <p>{data.mensaje_usuario}</p>
        <div style="background-color: #333; color: #00FF00; padding: 10px; font-family: monospace;">
            <pre>{data.logs[-500:] if data.logs else "Sin logs"}</pre>
        </div>
      </div>
    </div>
    """
    msg.attach(MIMEText(html_body, 'html'))

    # Adjunto 1: Logs
    if data.logs:
        part_logs = MIMEBase('application', "octet-stream")
        part_logs.set_payload(data.logs.encode('utf-8'))
        encoders.encode_base64(part_logs)
        part_logs.add_header('Content-Disposition', 'attachment; filename="logs_sistema.txt"')
        msg.attach(part_logs)

    # Adjunto 2: Captura (Decodificar Base64)
    if data.captura and len(data.captura) > 100 and "ERROR" not in data.captura:
        try:
            img_data = base64.b64decode(data.captura)
            part_img = MIMEBase('image', 'jpeg')
            part_img.set_payload(img_data)
            encoders.encode_base64(part_img)
            part_img.add_header('Content-Disposition', 'attachment; filename="captura.jpg"')
            msg.attach(part_img)
        except Exception as e:
            print(f"Error adjuntando imagen: {e}")

    # Enviar
    try:
        server = smtplib.SMTP('smtp.gmail.com', 587)
        server.starttls()
        server.login(SMTP_USER, SMTP_PASS)
        server.sendmail(SMTP_USER, EMAIL_SOPORTE, msg.as_string())
        server.quit()
    except Exception as e:
        print(f"Error SMTP: {e}")

# =========================================================
# RUTAS DE LA API
# =========================================================

@app.get("/")
def home():
    return {"status": "Online", "system": "IB RPA Python Backend"}

# --- MANEJO DE GET (Validar y Rutas) ---
@app.get("/api")
def api_get(accion: str, id: str = None, hwid: str = None, app: str = None):
    
    # 1. VALIDAR / GET_KEY
    if accion == "validar" or accion == "get_key":
        if not id:
            return {"status": "error", "message": "ID no proporcionado"}

        try:
            hoja = conectar_sheet(HOJA_CLIENTES)
            datos = hoja.get_all_records()
            
            cliente = None
            fila_index = 0
            
            # Busqueda de cliente
            for i, row in enumerate(datos):
                # Usamos nombre de columna "cliente_id" como en tu GAS
                if str(row.get("cliente_id")).strip() == str(id).strip():
                    cliente = row
                    fila_index = i + 2 # Header es fila 1, gspread usa indice base-1
                    break
            
            if not cliente:
                return {"status": "error", "message": "Licencia no válida."}

            # --- LÓGICA DE HWID (Porteada de GAS) ---
            if hwid:
                # Columnas en Excel (Verifica que los nombres sean exactos en tu header)
                # Tu GAS busca indices, aquí usamos diccionarios que es más seguro
                max_dispositivos = cliente.get("MAX_DISPOSITIVOS")
                if not max_dispositivos: max_dispositivos = 1
                
                lista_hwid_raw = str(cliente.get("HWID_REGISTRADOS", ""))
                lista_hwids = [h.strip() for h in lista_hwid_raw.split("|") if h.strip()]

                if str(hwid).strip() in lista_hwids:
                    pass # Ya existe, todo bien
                else:
                    # Es nuevo, verificamos cupo
                    if len(lista_hwids) < int(max_dispositivos):
                        # Agregamos
                        lista_hwids.append(str(hwid).strip())
                        nuevo_valor = "'" + "|".join(lista_hwids) # La comilla fuerza texto en Excel
                        
                        # Actualizamos la celda específica. 
                        # IMPORTANTE: Necesitamos saber el número de columna de HWID_REGISTRADOS
                        # gspread find es costoso, asumiremos la lógica o buscaremos headers
                        cell = hoja.find("HWID_REGISTRADOS")
                        col_num = cell.col
                        hoja.update_cell(fila_index, col_num, nuevo_valor)
                    else:
                        return {
                            "status": "error", 
                            "message": f"MAX_DEVICE_REACHED: Se alcanzó el límite de ({max_dispositivos}) dispositivos."
                        }
            # ----------------------------------------

            # Si pasa, firmamos
            status = "success"
            firma = firmar_respuesta(id, status)
            
            return {
                "status": status,
                "signature": firma,
                "data": cliente 
            }

        except Exception as e:
            return {"status": "error", "message": str(e)}

    # 2. RUTA (Descargar)
    elif accion == "ruta":
        try:
            hoja = conectar_sheet(HOJA_RUTAS)
            rutas = hoja.get_all_records()
            
            app_data = None
            for row in rutas:
                if str(row.get("nombre_app")).strip() == str(app).strip():
                    app_data = row
                    break
            
            if app_data:
                return {
                    "status": "success",
                    "key": MASTER_KEY_FERNET, # <--- Tu llave maestra aquí
                    "data": {
                        "url_codigo_raw": app_data.get("url_codigo_raw"),
                        "hash_sha256": app_data.get("hash_sha256")
                    }
                }
            else:
                return {"status": "error", "message": "App no encontrada"}
        except Exception as e:
            return {"status": "error", "message": str(e)}

    return {"status": "error", "message": "Acción desconocida"}

# --- MANEJO DE POST (Reportes) ---
@app.post("/api")
def api_post(reporte: ReporteModel):
    # En FastAPI, POST recibe el cuerpo JSON automáticamente validado por el Modelo
    
    if reporte.accion == "reportar_error":
        try:
            # 1. Enviar Email
            enviar_email_smtp(reporte)
            
            # 2. Registrar en Hoja Reportes
            try:
                hoja = conectar_sheet(HOJA_REPORTES)
                fila = [
                    datetime.now().strftime("%d/%m/%Y %H:%M:%S"),
                    reporte.cliente_id,
                    reporte.version,
                    reporte.mensaje_usuario[:100], # Cortar mensaje largo
                    "Recibido API Python",
                    datetime.now().isoformat()
                ]
                hoja.append_row(fila)
            except Exception as e_sheet:
                print(f"Error escribiendo en sheet reportes: {e_sheet}")

            return {"status": "success", "message": "Reporte procesado"}
        
        except Exception as e:
            return {"status": "error", "message": str(e)}

    return {"status": "error", "message": "Accion POST desconocida"}
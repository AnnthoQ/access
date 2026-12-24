"""Sigue la carga de WhatsApp Web en el navegador: carga, QR y chats.

Usa UI Automation, la API de accesibilidad de Windows. Solo mira la dirección de la
página y qué tipos de elementos hay (botones, imágenes, barras de progreso); no lee
mensajes ni contactos. El QR se recorta de la ventana y solo vive en memoria.
"""

import ctypes
import time
from ctypes import wintypes

import comtypes
import comtypes.client
from PIL import Image

comtypes.client.GetModule("UIAutomationCore.dll")
from comtypes.gen import UIAutomationClient as UIA  # noqa: E402

CLASES_NAVEGADOR = {"Chrome_WidgetWin_1", "MozillaWindowClass"}
DESCENDIENTES = 4
PROP_TIPO, PROP_VALOR = 30003, 30045
TIPO_BOTON, TIPO_IMAGEN, TIPO_LISTA = 50000, 50006, 50008
TIPO_PROGRESO, TIPO_CUADRICULA, TIPO_DOCUMENTO = 50012, 50028, 50030

ESPERA_QR_S = 20  # login visible pero sin QR: se enseña la web
ESPERA_ESCANEO_S = 300  # tiempo para escanear antes de enseñar la web
ESPERA_CHATS_S = 120  # tras escanear, la primera carga de chats es lenta

user32 = ctypes.WinDLL("user32")
gdi32 = ctypes.WinDLL("gdi32")
_CALLBACK = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
user32.GetDC.argtypes, user32.GetDC.restype = [wintypes.HWND], wintypes.HDC
user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
user32.PrintWindow.argtypes = [wintypes.HWND, wintypes.HDC, wintypes.UINT]
gdi32.CreateCompatibleDC.argtypes, gdi32.CreateCompatibleDC.restype = [wintypes.HDC], wintypes.HDC
gdi32.CreateCompatibleBitmap.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int]
gdi32.CreateCompatibleBitmap.restype = wintypes.HBITMAP
gdi32.SelectObject.argtypes, gdi32.SelectObject.restype = [wintypes.HDC, wintypes.HGDIOBJ], wintypes.HGDIOBJ
gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
gdi32.DeleteDC.argtypes = [wintypes.HDC]
gdi32.GetDIBits.argtypes = [
    wintypes.HDC, wintypes.HBITMAP, wintypes.UINT, wintypes.UINT,
    ctypes.c_void_p, ctypes.c_void_p, wintypes.UINT,
]  # fmt: skip


def _ventanas_whatsapp() -> list[int]:
    """Ventanas de navegador con WhatsApp en el título, de la más cercana al frente a la más lejana."""
    encontradas = []

    @_CALLBACK
    def revisar(hwnd, _):
        if user32.IsWindowVisible(hwnd):
            titulo = ctypes.create_unicode_buffer(300)
            clase = ctypes.create_unicode_buffer(100)
            user32.GetWindowTextW(hwnd, titulo, 300)
            user32.GetClassNameW(hwnd, clase, 100)
            if clase.value in CLASES_NAVEGADOR and "whatsapp" in titulo.value.lower():
                encontradas.append(hwnd)
        return True

    user32.EnumWindows(revisar, 0)
    return encontradas


def _recortar_ventana(hwnd, caja) -> Image.Image | None:
    """Imagen de una zona (en coordenadas de pantalla) de la ventana, aunque esté tapada."""
    r = wintypes.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(r))
    ancho, alto = r.right - r.left, r.bottom - r.top
    izq, arriba, der, abajo = caja
    if izq < r.left or arriba < r.top or der > r.right or abajo > r.bottom:
        return None  # el QR no cabe entero en la ventana

    pantalla = user32.GetDC(None)
    dc = gdi32.CreateCompatibleDC(pantalla)
    mapa = gdi32.CreateCompatibleBitmap(pantalla, ancho, alto)
    previo = gdi32.SelectObject(dc, mapa)
    try:
        if not user32.PrintWindow(hwnd, dc, 2):  # 2: incluye lo que pinta la GPU
            return None
        gdi32.SelectObject(dc, previo)
        # BITMAPINFOHEADER: 32 bits, filas de arriba abajo
        cabecera = (ctypes.c_uint32 * 10)(40, ancho, (-alto) & 0xFFFFFFFF, 1 | (32 << 16))
        datos = ctypes.create_string_buffer(ancho * alto * 4)
        if not gdi32.GetDIBits(dc, mapa, 0, alto, datos, cabecera, 0):
            return None
    finally:
        gdi32.DeleteObject(mapa)
        gdi32.DeleteDC(dc)
        user32.ReleaseDC(None, pantalla)
    entera = Image.frombuffer("RGB", (ancho, alto), datos, "raw", "BGRX", 0, 1)
    recorte = entera.crop((izq - r.left, arriba - r.top, der - r.left, abajo - r.top)).convert("L")
    oscuro, claro = recorte.getextrema()
    return recorte if claro - oscuro > 120 else None  # sin contraste no es un QR


def esperar_whatsapp(limite_s: float, cancelado, al_cambiar=lambda fase, imagen: None) -> bool:
    """Espera hasta que se vean los chats. Devuelve False si se agota el tiempo o se cancela.

    Avisa con al_cambiar("qr", imagen) cada vez que sale un QR nuevo, y con
    al_cambiar("entrando", None) cuando ya se escaneó.
    """
    comtypes.CoInitialize()
    uia = comtypes.client.CreateObject(UIA.CUIAutomation, interface=UIA.IUIAutomation)

    def tipo(valor):
        return uia.CreatePropertyCondition(PROP_TIPO, valor)

    def hay(doc, valor) -> bool:
        return bool(doc.FindFirst(DESCENDIENTES, tipo(valor)))

    def caja_qr(doc):
        """El QR es la única imagen grande y cuadrada de la página de login."""
        imagenes = doc.FindAll(DESCENDIENTES, tipo(TIPO_IMAGEN))
        for i in range(imagenes.Length):
            r = imagenes.GetElement(i).CurrentBoundingRectangle
            ancho, alto = r.right - r.left, r.bottom - r.top
            if ancho >= 90 and abs(ancho - alto) <= ancho * 0.05:
                return r.left, r.top, r.right, r.bottom
        return None

    def mirar(hwnd):
        """(fase, caja del QR), o None si esta ventana no es WhatsApp Web."""
        documentos = uia.ElementFromHandle(hwnd).FindAll(DESCENDIENTES, tipo(TIPO_DOCUMENTO))
        for i in range(documentos.Length):
            doc = documentos.GetElement(i)
            if "web.whatsapp.com" in str(doc.GetCurrentPropertyValue(PROP_VALOR)):
                # Mientras carga hay una barra de progreso y ningún botón.
                if hay(doc, TIPO_PROGRESO) or not hay(doc, TIPO_BOTON):
                    return "cargando", None
                # El login trae la lista de pasos; los chats, una cuadrícula.
                if hay(doc, TIPO_LISTA) and not hay(doc, TIPO_CUADRICULA):
                    return "login", caja_qr(doc)
                return "chats", None
        return None

    fin = time.monotonic() + limite_s
    chats_seguidos = 0
    sin_qr_desde = None
    ultimo_qr = None
    entrando = False
    while time.monotonic() < fin and not cancelado():
        visto = hwnd = None
        for hwnd in _ventanas_whatsapp():
            try:
                visto = mirar(hwnd)
            except comtypes.COMError:
                continue  # la página cambió mientras se leía
            if visto:
                break
        fase, caja = visto or (None, None)

        chats_seguidos = chats_seguidos + 1 if fase == "chats" else 0
        if chats_seguidos == 3:  # estable, no un estado de paso
            return True

        if fase == "login":
            qr = _recortar_ventana(hwnd, caja) if caja else None
            if qr:
                sin_qr_desde = None
                if ultimo_qr is None:
                    fin = time.monotonic() + ESPERA_ESCANEO_S
                if ultimo_qr is None or qr.tobytes() != ultimo_qr.tobytes():
                    ultimo_qr = qr  # WhatsApp lo renueva cada poco
                    al_cambiar("qr", qr)
            else:
                sin_qr_desde = sin_qr_desde or time.monotonic()
                if time.monotonic() - sin_qr_desde > ESPERA_QR_S:
                    return False  # caducó o no se puede capturar: mejor enseñar la web
        elif fase and ultimo_qr and not entrando:
            entrando = True
            fin = time.monotonic() + ESPERA_CHATS_S
            al_cambiar("entrando", None)
        time.sleep(0.3)
    return False

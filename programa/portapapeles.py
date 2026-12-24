"""Portapapeles de Windows para contraseñas: fuera del historial (Win+V) y de la nube."""

import ctypes
import time
from ctypes import wintypes

user32 = ctypes.WinDLL("user32")
kernel32 = ctypes.WinDLL("kernel32")
kernel32.GlobalAlloc.argtypes, kernel32.GlobalAlloc.restype = [wintypes.UINT, ctypes.c_size_t], wintypes.HGLOBAL
kernel32.GlobalLock.argtypes, kernel32.GlobalLock.restype = [wintypes.HGLOBAL], ctypes.c_void_p
kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
user32.OpenClipboard.argtypes = [wintypes.HWND]
user32.SetClipboardData.argtypes, user32.SetClipboardData.restype = [wintypes.UINT, wintypes.HANDLE], wintypes.HANDLE
user32.RegisterClipboardFormatW.argtypes = [wintypes.LPCWSTR]

TEXTO = 13  # CF_UNICODETEXT
PRIVADOS = (
    "ExcludeClipboardContentFromMonitorProcessing",
    "CanIncludeInClipboardHistory",
    "CanUploadToCloudClipboard",
)


def _abrir():
    for _ in range(20):  # otro programa puede tenerlo ocupado un instante
        if user32.OpenClipboard(None):
            return
        time.sleep(0.02)
    raise OSError("El portapapeles está ocupado.")


def _poner(formato: int, datos: bytes):
    bloque = kernel32.GlobalAlloc(0x0002, len(datos))
    ctypes.memmove(kernel32.GlobalLock(bloque), datos, len(datos))
    kernel32.GlobalUnlock(bloque)
    if not user32.SetClipboardData(formato, bloque):
        raise OSError("No se pudo escribir en el portapapeles.")


def copiar(texto: str) -> int:
    """Copia el texto y devuelve una marca para poder borrarlo después."""
    _abrir()
    try:
        user32.EmptyClipboard()
        for nombre in PRIVADOS:
            _poner(user32.RegisterClipboardFormatW(nombre), bytes(4))
        _poner(TEXTO, texto.encode("utf-16-le") + b"\0\0")
    finally:
        user32.CloseClipboard()
    return user32.GetClipboardSequenceNumber()


def borrar(marca: int) -> None:
    """Vacía el portapapeles, salvo que ya se haya copiado otra cosa."""
    if user32.GetClipboardSequenceNumber() == marca:
        _abrir()
        user32.EmptyClipboard()
        user32.CloseClipboard()


def pegando() -> bool:
    """True mientras se pulsa Ctrl+V. Solo se consulta durante un inicio de sesión."""
    return bool(user32.GetAsyncKeyState(0x11) & 0x8000 and user32.GetAsyncKeyState(0x56) & 0x8000)

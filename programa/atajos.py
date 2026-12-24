"""Teclas globales de Windows: funcionan aunque el foco esté en otro programa."""

import ctypes
import queue
import threading
from ctypes import wintypes

INSERT, ESC = 0x2D, 0x1B
_SIN_REPETIR = 0x4000
_WM_HOTKEY, _WM_MENU, _WM_QUIT = 0x0312, 0x8001, 0x0012

user32 = ctypes.WinDLL("user32")
user32.PostThreadMessageW.argtypes = [wintypes.DWORD, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]


def _teclas_menu() -> dict[int, str]:
    """Números de la fila superior y del teclado numérico, y Esc."""
    teclas = {ESC: "esc"}
    for n in range(10):
        teclas[0x30 + n] = teclas[0x60 + n] = str(n)
    return teclas


class Atajos:
    """Insert está siempre activo; los números y Esc, solo mientras el menú está abierto."""

    def __init__(self):
        self.cola = queue.Queue()  # "insert", "esc", "0".."9"
        self._preparado = threading.Event()
        self.disponible = False
        self._hilo = threading.Thread(target=self._escuchar, daemon=True)
        self._hilo.start()
        self._preparado.wait(3)

    def menu(self, abierto: bool):
        user32.PostThreadMessageW(self._hilo.native_id, _WM_MENU, int(abierto), 0)

    def cerrar(self):
        user32.PostThreadMessageW(self._hilo.native_id, _WM_QUIT, 0, 0)

    def _escuchar(self):
        # Windows exige registrar y soltar las teclas desde el mismo hilo que las recibe
        msg, teclas = wintypes.MSG(), _teclas_menu()
        user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 0)  # crea la cola de mensajes
        self.disponible = bool(user32.RegisterHotKey(None, INSERT, _SIN_REPETIR, INSERT))
        self._preparado.set()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == _WM_HOTKEY:
                self.cola.put("insert" if msg.wParam == INSERT else teclas[msg.wParam])
            elif msg.message == _WM_MENU:
                for codigo in teclas:
                    if msg.wParam:
                        user32.RegisterHotKey(None, codigo, _SIN_REPETIR, codigo)
                    else:
                        user32.UnregisterHotKey(None, codigo)

"""Intro animada sobre la pantalla desenfocada mientras se abre WhatsApp Web.

Escribe HOLA y el logotipo de ANNTHO, abre WhatsApp y quita el desenfoque cuando ya cargó.
Si no hay sesión, un teléfono hace el gesto de escanear y el QR sale sobre el desenfoque.
Esc cierra la intro antes de tiempo.
"""

import ctypes
import sys
import threading
import time
import tkinter as tk
import webbrowser

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageGrab, ImageOps, ImageTk

URL = "https://web.whatsapp.com/"
LIMITE_S = 45  # si WhatsApp no carga en este tiempo, se quita la intro igualmente

COLOR_MARCA = "#f1f2f5"  # el blanco del logotipo en la web
OPACIDAD_MAX = 0.996  # con 1.0 el navegador se cree tapado y deja de cargar

# Logotipo ANNTHO completo, copiado del SVG de la web. Alto 1, ancho 6.76.
LOGOTIPO = (
    "M0.000 1.000L1.120 1.000L0.560 0.000Z"
    "M0.324 0.810L0.796 0.810L0.560 0.389Z"
    "M1.240 1.000L1.440 1.000L1.440 0.300L2.040 1.000L2.240 1.000L2.240 0.000L2.040 0.000L2.040 0.700L1.440 0.000L1.240 0.000Z"
    "M2.360 1.000L2.560 1.000L2.560 0.300L3.160 1.000L3.360 1.000L3.360 0.000L3.160 0.000L3.160 0.700L2.560 0.000L2.360 0.000Z"
    "M3.480 0.000L3.480 0.200L3.850 0.200L3.850 1.000L4.050 1.000L4.050 0.200L4.420 0.200L4.420 0.000Z"
    "M4.540 1.000L4.740 1.000L4.740 0.595L5.340 0.595L5.340 1.000L5.540 1.000L5.540 0.000L5.340 0.000L5.340 0.405L4.740 0.405L4.740 0.000L4.540 0.000Z"
    "M6.420 1.000L6.473 0.996L6.525 0.983L6.574 0.963L6.620 0.935L6.660 0.900L6.695 0.860L6.723 0.814L6.743 0.765L6.756 0.713L6.760 0.660L6.760 0.340L6.756 0.287L6.743 0.235L6.723 0.186L6.695 0.140L6.660 0.100L6.620 0.065L6.574 0.037L6.525 0.017L6.473 0.004L6.420 0.000L6.000 0.000L5.947 0.004L5.895 0.017L5.846 0.037L5.800 0.065L5.760 0.100L5.725 0.140L5.697 0.186L5.677 0.235L5.664 0.287L5.660 0.340L5.660 0.660L5.664 0.713L5.677 0.765L5.697 0.814L5.725 0.860L5.760 0.900L5.800 0.935L5.846 0.963L5.895 0.983L5.947 0.996L6.000 1.000Z"
    "M6.410 0.800L6.435 0.798L6.460 0.790L6.482 0.778L6.502 0.762L6.518 0.742L6.530 0.720L6.538 0.695L6.540 0.670L6.540 0.330L6.538 0.305L6.530 0.280L6.518 0.258L6.502 0.238L6.482 0.222L6.460 0.210L6.435 0.202L6.410 0.200L6.010 0.200L5.985 0.202L5.960 0.210L5.938 0.222L5.918 0.238L5.902 0.258L5.890 0.280L5.882 0.305L5.880 0.330L5.880 0.670L5.882 0.695L5.890 0.720L5.902 0.742L5.918 0.762L5.938 0.778L5.960 0.790L5.985 0.798L6.010 0.800Z"
)
SEPARACION = 0.12  # la misma que hay entre las letras del logotipo

# Momentos de la animación, en segundos: (inicio, tiempo por letra)
T_SALUDO, PASO_SALUDO = 0.45, 0.13
T_NOMBRE, PASO_NOMBRE = 1.25, 0.24

# Fase del QR, contada desde que se captura: el teléfono entra, escanea y se va
T_TEL_ENTRA, T_ESCANEO, T_TEL_SALE, T_QR_FIJO = 0.3, 1.1, 2.7, 3.4


def leer_logotipo() -> list[list[list[tuple[float, float]]]]:
    """Separa el SVG en letras; cada letra es [contorno, hueco opcional]."""
    letras = []
    for parte in LOGOTIPO.split("M")[1:]:
        puntos = [tuple(map(float, p.split())) for p in parte.rstrip("Z").split("L")]
        if letras and min(x for x, _ in puntos) < max(x for x, _ in letras[-1][0]):
            letras[-1].append(puntos)  # cae dentro de la letra anterior: es su hueco
        else:
            letras.append([puntos])
    return letras


def componer_saludo(marca) -> list:
    """HOLA con las letras del propio logotipo; la L, que no está en él, sigue su grosor."""
    a, _, _, _, h, o = marca
    ele = [[(0, 0), (0.2, 0), (0.2, 0.8), (0.72, 0.8), (0.72, 1), (0, 1)]]
    palabra, x = [], 0.0
    for letra in (h, o, ele, a):
        izq, der = min(p[0] for p in letra[0]), max(p[0] for p in letra[0])
        palabra.append([[(px - izq + x, py) for px, py in trazo] for trazo in letra])
        x += der - izq + SEPARACION
    return palabra


def suave(x: float) -> float:
    x = min(max(x, 0.0), 1.0)
    return 1 - (1 - x) ** 3


def dibujar_letra(letra, alto: int) -> Image.Image:
    """Dibuja una letra blanca y maciza sobre fondo transparente."""
    ss = 4  # se dibuja más grande y se reduce, para bordes suaves
    izq, der = min(x for x, _ in letra[0]), max(x for x, _ in letra[0])
    tam = (max(1, round((der - izq) * alto)), alto)
    mascara = Image.new("L", (tam[0] * ss, tam[1] * ss), 0)
    lapiz = ImageDraw.Draw(mascara)
    for i, trazo in enumerate(letra):
        lapiz.polygon([((x - izq) * alto * ss, y * alto * ss) for x, y in trazo], fill=0 if i else 255)
    imagen = Image.new("RGBA", tam, COLOR_MARCA)
    imagen.putalpha(mascara.resize(tam, Image.Resampling.LANCZOS))
    return imagen


def dibujar_telefono(alto: int) -> Image.Image:
    """Teléfono en trazo blanco con el visor de escaneo en la pantalla."""
    ss = 3
    w, h = int(alto * 0.5) * ss, alto * ss
    g = max(2, round(alto * 0.012)) * ss
    imagen = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    lapiz = ImageDraw.Draw(imagen)
    lapiz.rounded_rectangle((g, g, w - g, h - g), radius=w * 0.15, fill="#08080b", outline=COLOR_MARCA, width=g)
    lapiz.rounded_rectangle((w * 0.38, h * 0.045, w * 0.62, h * 0.066), radius=h * 0.011, fill=COLOR_MARCA)
    lapiz.rounded_rectangle((w * 0.35, h * 0.945, w * 0.65, h * 0.953), radius=h * 0.004, fill=COLOR_MARCA)
    lado, brazo = w * 0.66, w * 0.14
    x0, y0 = (w - lado) / 2, (h - lado) / 2
    for x, dx in ((x0, 1), (x0 + lado, -1)):
        for y, dy in ((y0, 1), (y0 + lado, -1)):
            lapiz.line([(x + dx * brazo, y), (x, y), (x, y + dy * brazo)], fill=COLOR_MARCA, width=g, joint="curve")
    return imagen.resize((w // ss, h // ss), Image.Resampling.LANCZOS)


def dibujar_tarjeta(qr: Image.Image, lado: int) -> Image.Image:
    """El QR ampliado sobre una tarjeta blanca, con el margen que necesitan las cámaras."""
    margen = round(lado * 0.075)
    tarjeta = Image.new("RGBA", (lado, lado), "white")
    grande = ImageOps.autocontrast(qr).resize((lado - 2 * margen,) * 2, Image.Resampling.LANCZOS)
    tarjeta.paste(grande.convert("RGBA"), (margen, margen))
    forma = Image.new("L", (lado * 3, lado * 3), 0)
    ImageDraw.Draw(forma).rounded_rectangle((0, 0, lado * 3 - 1, lado * 3 - 1), radius=lado * 0.12, fill=255)
    tarjeta.putalpha(forma.resize((lado, lado), Image.Resampling.LANCZOS))
    return tarjeta


def monitor_actual() -> tuple[int, int, int, int]:
    """Límites (izq, arriba, der, abajo) del monitor donde está el ratón."""
    from ctypes import wintypes

    class Info(ctypes.Structure):
        _fields_ = [("tam", wintypes.DWORD), ("monitor", wintypes.RECT), ("trabajo", wintypes.RECT), ("f", wintypes.DWORD)]

    user32 = ctypes.WinDLL("user32")
    user32.MonitorFromPoint.argtypes = [wintypes.POINT, wintypes.DWORD]
    user32.MonitorFromPoint.restype = wintypes.HMONITOR
    user32.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.POINTER(Info)]
    punto = wintypes.POINT()
    user32.GetCursorPos(ctypes.byref(punto))
    info = Info(tam=ctypes.sizeof(Info))
    user32.GetMonitorInfoW(user32.MonitorFromPoint(punto, 2), ctypes.byref(info))
    m = info.monitor
    return m.left, m.top, m.right, m.bottom


class Intro:
    def __init__(self):
        izq, arriba, der, abajo = monitor_actual()
        self.w, self.h = der - izq, abajo - arriba
        # La captura solo vive en memoria; se desenfoca reducida, que es mucho más rápido.
        foto = ImageGrab.grab(bbox=(izq, arriba, der, abajo), all_screens=True).convert("RGB")
        chica = foto.resize((self.w // 4, self.h // 4), Image.Resampling.BOX).filter(ImageFilter.GaussianBlur(7))
        fondo = ImageEnhance.Brightness(chica.resize((self.w, self.h), Image.Resampling.BICUBIC)).enhance(0.45)

        self.raiz = tk.Tk()
        self.raiz.withdraw()
        self.raiz.overrideredirect(True)
        self.raiz.attributes("-topmost", True, "-alpha", 0.0)
        self.raiz.geometry(f"{self.w}x{self.h}{izq:+d}{arriba:+d}")
        self.lienzo = tk.Canvas(self.raiz, width=self.w, height=self.h, highlightthickness=0, bg="black", cursor="none")
        self.lienzo.pack()
        self.fondo = ImageTk.PhotoImage(fondo)
        self.lienzo.create_image(0, 0, image=self.fondo, anchor="nw")

        marca = leer_logotipo()
        saludo = componer_saludo(marca)
        ancho_marca = max(x for x, _ in marca[-1][0])
        alto = int(min(self.h * 0.13, self.w * 0.6 / ancho_marca))
        chico = int(alto * 0.27)
        cx, cy = self.w / 2, self.h / 2
        self.saludo = self._colocar(saludo, chico, cx, cy - alto * 0.5 - chico * 2.2, T_SALUDO, PASO_SALUDO)
        self.nombre = self._colocar(marca, alto, cx, cy - alto * 0.5, T_NOMBRE, PASO_NOMBRE)
        self.cursor = self.lienzo.create_rectangle(0, 0, 0, 0, fill=COLOR_MARCA, outline="", state="hidden")
        self.t_estado = T_NOMBRE + PASO_NOMBRE * len(marca) + 0.4

        self.alto, self.y_nombre = alto, cy - alto * 0.5
        self.y_estado, self.y_barra = cy + alto * 1.02, cy + alto * 1.35
        fuente = ("Bahnschrift Light", -max(14, int(alto * 0.17)))
        self.estado = self.lienzo.create_text(cx, self.y_estado, text="", fill=COLOR_MARCA, font=fuente)
        self.riel = self.lienzo.create_rectangle(0, 0, 0, 0, fill="#4a4c55", outline="", state="hidden")
        self.barra = self.lienzo.create_rectangle(0, 0, 0, 0, fill=COLOR_MARCA, outline="", state="hidden")

        # Con QR, la marca sube para dejarle sitio a la tarjeta
        self.sube = self.saludo[0]["y"] - self.h * 0.1
        self.lado = int(min(self.h * 0.38, self.w * 0.62))
        self.y_tarjeta = self.y_nombre + alto - self.sube + self.h * 0.06
        self.y_estado_qr = self.y_tarjeta + self.lado + self.h * 0.06
        self.tarjeta = self.lienzo.create_image(round(cx - self.lado / 2), round(self.y_tarjeta), anchor="nw")
        self.foto_tel = ImageTk.PhotoImage(dibujar_telefono(int(self.lado * 1.12)))
        self.telefono = self.lienzo.create_image(cx, self.h * 2, image=self.foto_tel)
        self.linea = self.lienzo.create_rectangle(0, 0, 0, 0, fill=COLOR_MARCA, outline="", state="hidden")
        pequena = ("Bahnschrift Light", -max(12, int(alto * 0.12)))
        self.ayuda = self.lienzo.create_text(
            cx, self.y_estado_qr + self.h * 0.045, fill="#b4b6bf", font=pequena, justify="center", state="hidden",
            text="WhatsApp  ›  Dispositivos vinculados  ›  Vincular un dispositivo\nEsc para ver la web",
        )  # fmt: skip
        self.qr = self.qr_pintado = self.img_tarjeta = self.foto_tarjeta = None
        self.visto_tarjeta = 0
        self.escaneado = False
        self.t_qr = self.t_vuelve = None

        self.lanzado = self.opaca = False
        self.listo = threading.Event()  # WhatsApp cargó, falló o se agotó el tiempo
        self.cargo = self.abierto = False
        self.t_listo = None
        self.t_salida = None

    def _colocar(self, palabra, alto, cx, y, inicio, paso):
        x0 = cx - max(x for x, _ in palabra[-1][0]) * alto / 2
        letras = []
        for i, letra in enumerate(palabra):
            x = round(x0 + min(px for px, _ in letra[0]) * alto)
            letras.append({
                "imagen": dibujar_letra(letra, alto), "foto": None, "visto": 0, "x": x, "y": round(y),
                "t": inicio + i * paso, "paso": paso,
                "item": self.lienzo.create_image(x, round(y), anchor="nw"),
            })  # fmt: skip
        return letras

    def cerrar(self, _=None):
        if self.t_salida is None:
            self.t_salida = time.perf_counter() - self.t0

    def _al_cambiar(self, fase, imagen):
        """Llega desde el hilo que vigila WhatsApp; aquí solo se anota."""
        if fase == "qr":
            self.qr = imagen
        else:
            self.escaneado = True

    def _lanzar(self):
        """En un hilo aparte: abre WhatsApp y espera a que cargue."""
        try:
            self.abierto = webbrowser.open_new_tab(URL)
            if self.abierto:
                time.sleep(2)  # que la pestaña nueva pase al frente
                from whatsapp_listo import esperar_whatsapp

                self.cargo = esperar_whatsapp(LIMITE_S, lambda: self.t_salida is not None, self._al_cambiar)
        except Exception as error:  # la intro nunca debe quedarse tapando la pantalla
            print(f"No se pudo comprobar si WhatsApp cargó: {error}", file=sys.stderr)
        finally:
            self.listo.set()

    def _animar_letras(self, t):
        """Descubre cada letra de izquierda a derecha."""
        for l in self.saludo + self.nombre:
            total = l["imagen"].width
            ancho = round(total * suave((t - l["t"]) / l["paso"]))
            if ancho != l["visto"]:
                l["visto"] = ancho
                l["foto"] = ImageTk.PhotoImage(l["imagen"].crop((0, 0, ancho, l["imagen"].height)))
                self.lienzo.itemconfigure(l["item"], image=l["foto"])

    def _animar_cursor(self, t):
        """La barra blanca que va escribiendo la marca."""
        if not T_NOMBRE - 0.35 < t < self.t_estado - 0.15:
            self.lienzo.itemconfigure(self.cursor, state="hidden")
            return
        x = self.nombre[0]["x"]
        for l in self.nombre:
            if l["visto"]:
                x = l["x"] + l["visto"]
        y = round(self.y_nombre)
        self.lienzo.coords(self.cursor, x, y, x + max(2, round(self.alto * 0.11)), y + self.alto)
        self.lienzo.itemconfigure(self.cursor, state="normal")

    def _animar_estado(self, t):
        if t < self.t_estado:
            return
        if not self.lanzado:
            self.lanzado = True
            threading.Thread(target=self._lanzar, daemon=True).start()
        if self.listo.is_set() and self.t_listo is None and t > self.t_estado + 1:
            self.t_listo = t
        if self.qr and self.t_qr is None and self.t_listo is None and t > self.t_estado + 1:
            self.t_qr = t
        if self.t_qr is not None and self.t_vuelve is None and (self.escaneado or self.t_listo):
            self.t_vuelve = t

        sitio = self._animar_qr(t) if self.t_qr is not None else 0.0
        en_qr = self.t_qr is not None and self.t_vuelve is None
        fase = ((t - self.t_estado) / 1.4) % 1
        a, b = max(0, fase * 1.35 - 0.35), min(1, fase * 1.35)
        visibles = 99
        if self.t_listo is not None:
            texto = "WHATSAPP LISTO" if self.cargo else "ABRIENDO"
            a, b = 0, suave((t - self.t_listo) / 0.4)
            if t > self.t_listo + 0.7:
                self.cerrar()
        elif self.t_vuelve is not None:
            texto = "INICIANDO SESIÓN"
        elif en_qr:
            texto = "ESCANEA CON TU TELÉFONO" if t - self.t_qr > T_TEL_SALE else "PREPARANDO QR"
        else:
            texto, visibles = "INICIANDO WHATSAPP", int((t - self.t_estado) / 0.035)

        baja = (self.y_estado_qr - self.y_estado) * sitio
        cx, ancho = self.w / 2, self.alto * 2.6
        izq, grueso, y = cx - ancho / 2, max(2, int(self.alto * 0.02)), self.y_barra + baja
        self.lienzo.coords(self.estado, cx, self.y_estado + baja)
        self.lienzo.itemconfigure(self.estado, text="\u2009 ".join(texto[:visibles]))
        self.lienzo.coords(self.riel, izq, y, izq + ancho, y + grueso)
        self.lienzo.coords(self.barra, izq + ancho * a, y, izq + ancho * b, y + grueso)
        for item in (self.riel, self.barra):
            self.lienzo.itemconfigure(item, state="hidden" if en_qr else "normal")

    def _animar_qr(self, t) -> float:
        """Teléfono y tarjeta del QR. Devuelve cuánto sitio se ha hecho (0-1)."""
        q = t - self.t_qr
        vuelve = 0.0 if self.t_vuelve is None else suave((t - self.t_vuelve) / 0.7)
        sitio = suave(q / 0.7) * (1 - vuelve)
        for l in self.saludo + self.nombre:
            self.lienzo.coords(l["item"], l["x"], round(l["y"] - self.sube * sitio))

        # Teléfono: sube desde abajo, escanea en dos pasadas y se vuelve a ir
        cx, cy = self.w / 2, self.y_tarjeta + self.lado / 2
        fuera = self.h + self.foto_tel.height()
        dentro = suave((q - T_TEL_ENTRA) / (T_ESCANEO - T_TEL_ENTRA))
        sale = min(max((q - T_TEL_SALE) / (T_QR_FIJO - T_TEL_SALE), 0), 1) ** 2
        y_tel = fuera + (cy - fuera) * dentro * (1 - sale)
        if self.t_vuelve is not None:
            y_tel = fuera
        self.lienzo.coords(self.telefono, cx, round(y_tel))
        escaneando = T_ESCANEO < q < T_TEL_SALE and self.t_vuelve is None
        if escaneando:
            pasada = (q - T_ESCANEO) / (T_TEL_SALE - T_ESCANEO) * 2
            p = pasada if pasada <= 1 else 2 - pasada
            p = p * p * (3 - 2 * p)
            medio = self.foto_tel.width() * 0.33
            y = cy - medio * 0.9 + medio * 1.8 * p
            self.lienzo.coords(self.linea, cx - medio, y, cx + medio, y + max(2, self.alto * 0.025))
        self.lienzo.itemconfigure(self.linea, state="normal" if escaneando else "hidden")

        # Tarjeta: se descubre de arriba abajo mientras el teléfono se va
        if self.qr is not self.qr_pintado:
            self.qr_pintado = self.qr
            self.img_tarjeta, self.visto_tarjeta = dibujar_tarjeta(self.qr, self.lado), -1
        visto = 0 if self.t_vuelve is not None else round(self.lado * suave((q - T_TEL_SALE) / 0.7))
        if visto != self.visto_tarjeta:
            self.visto_tarjeta = visto
            self.foto_tarjeta = ImageTk.PhotoImage(self.img_tarjeta.crop((0, 0, self.lado, visto))) if visto else ""
            self.lienzo.itemconfigure(self.tarjeta, image=self.foto_tarjeta)
        fija = q > T_QR_FIJO and self.t_vuelve is None
        self.lienzo.itemconfigure(self.ayuda, state="normal" if fija else "hidden")
        return sitio

    def _fallo(self, *error):
        """Si la animación falla, se quita de en medio en vez de tapar la pantalla."""
        print(f"La intro falló: {error[1]!r}", file=sys.stderr)
        self.t_salida = 0.0
        self.raiz.destroy()

    def _cuadro(self):
        t = time.perf_counter() - self.t0
        # El navegador se queda con el teclado, así que Esc se consulta directamente
        if ctypes.windll.user32.GetAsyncKeyState(0x1B) & 0x8000:
            self.cerrar()
        if self.t_salida is not None:
            p = (t - self.t_salida) / 0.6
            if p >= 1:
                self.raiz.destroy()
                return
            self.raiz.attributes("-alpha", OPACIDAD_MAX * (1 - p) ** 2)
        else:
            if not self.opaca:  # cambiar la opacidad redibuja todo: solo mientras aparece
                self.raiz.attributes("-alpha", OPACIDAD_MAX * suave(t / 0.5))
                self.opaca = t >= 0.5
            self._animar_letras(t)
            self._animar_cursor(t)
            self._animar_estado(t)
        self.raiz.after(15, self._cuadro)

    def ejecutar(self) -> int:
        self.raiz.deiconify()
        self.raiz.focus_force()
        self.raiz.report_callback_exception = self._fallo
        self.t0 = time.perf_counter()
        self.raiz.after(0, self._cuadro)
        self.raiz.mainloop()
        if not self.lanzado:  # se cerró la intro antes de abrir WhatsApp
            self.abierto = webbrowser.open_new_tab(URL)
        if self.cargo:
            print("WhatsApp cargó y se quitó la intro.")
        elif self.abierto:
            print("WhatsApp se abrió, pero no se confirmó que terminara de cargar.")
        else:
            print("No se pudo abrir WhatsApp.", file=sys.stderr)
        return 0 if self.abierto else 1


def main() -> int:
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)  # medidas reales en cada monitor
    except (AttributeError, OSError):
        pass
    try:
        intro = Intro()
    except (tk.TclError, OSError) as error:
        print(f"No se pudo mostrar la intro: {error}", file=sys.stderr)
        return 0 if webbrowser.open_new_tab(URL) else 1
    return intro.ejecutar()


if __name__ == "__main__":
    sys.exit(main())

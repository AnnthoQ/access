"""Programa principal: acceso a la bóveda, intro con WhatsApp y menú con la tecla Insert."""

import ctypes
import queue
import sys
import threading
import time
import tkinter as tk
import webbrowser
from ctypes import wintypes
from pathlib import Path

from PIL import Image, ImageTk

import abrir_apps
import portapapeles
from atajos import Atajos
from boveda import LARGO_MINIMO, Boveda, ErrorBoveda
from celular import Encuentro

FONDO, CAJA, LINEA = "#0b0b0e", "#17171c", "#33343c"
BLANCO, GRIS, ROJO = abrir_apps.COLOR_MARCA, "#9a9da8", "#ff7272"
FUENTE = "Bahnschrift"
SERVICIOS = {
    "Instagram": "https://www.instagram.com/accounts/login/",
    "Xbox": "https://login.live.com/",
}
MARCA_CUENTA = Path.home() / ".anntho_boveda"  # solo indica que aquí ya se creó una cuenta
ESPERA_PEGAR_S = 90
VIDA_QR_S = 240  # el buzón borra los mensajes a los 5 minutos
MENU_VISIBLE_MS = 8000  # sin pulsar nada, el menú se esconde solo


def logotipo(alto: int) -> ImageTk.PhotoImage:
    letras = abrir_apps.leer_logotipo()
    imagen = Image.new("RGBA", (round(6.76 * alto) + 2, alto))
    for letra in letras:
        imagen.paste(abrir_apps.dibujar_letra(letra, alto), (round(min(x for x, _ in letra[0]) * alto), 0))
    return ImageTk.PhotoImage(imagen)


def boton(padre, texto, accion, fuerte=False, tam=11):
    fondo, color = (BLANCO, "#0b0b0e") if fuerte else (CAJA, BLANCO)
    return tk.Button(
        padre, text=texto, command=accion, bg=fondo, fg=color, activebackground=LINEA, activeforeground=BLANCO,
        disabledforeground=GRIS, relief="flat", bd=0, padx=12, pady=6, font=(FUENTE, tam), cursor="hand2",
    )  # fmt: skip


def campo(padre, etiqueta, valor="", oculto=False) -> tk.Entry:
    tk.Label(padre, text=etiqueta, bg=FONDO, fg=GRIS, font=(FUENTE, 10)).pack(anchor="w", pady=(10, 3))
    entrada = tk.Entry(
        padre, bg=CAJA, fg=BLANCO, insertbackground=BLANCO, relief="flat", font=(FUENTE, 13), width=32,
        highlightthickness=1, highlightbackground=LINEA, highlightcolor=BLANCO, show="•" if oculto else "",
    )  # fmt: skip
    entrada.insert(0, valor)
    entrada.pack(fill="x", ipady=6)
    return entrada


def en_segundo_plano(ventana, trabajo, al_terminar):
    """Ejecuta `trabajo` sin congelar la ventana y llama a al_terminar(resultado, error)."""
    cola = queue.Queue()

    def correr():
        try:
            cola.put((trabajo(), None))
        except ErrorBoveda as error:
            cola.put((None, str(error)))
        except Exception as error:
            cola.put((None, f"Error inesperado: {type(error).__name__}"))

    def mirar():
        try:
            resultado = cola.get_nowait()
        except queue.Empty:
            ventana.after(60, mirar)
        else:
            al_terminar(*resultado)

    threading.Thread(target=correr, daemon=True).start()
    mirar()


class VistaQR:
    """Dibuja un QR en `padre`, espera al celular y llama a al_llegar(encuentro, secreto)."""

    def __init__(self, padre, boveda, modo, al_llegar):
        self.padre, self.boveda, self.modo, self.al_llegar = padre, boveda, modo, al_llegar
        self.qr = tk.Label(padre, bg="white", bd=0)
        self.qr.pack(pady=(14, 10))
        self.numero = tk.Label(padre, bg=FONDO, fg=BLANCO, font=(FUENTE, 20))
        self.numero.pack()
        self.aviso = tk.Label(
            padre, bg=FONDO, fg=GRIS, font=(FUENTE, 10), wraplength=320,
            text="Comprueba que tu celular muestra este mismo número.",
        )  # fmt: skip
        self.aviso.pack(pady=(2, 12))
        self.renovar()

    def vivo(self) -> bool:
        return bool(self.qr.winfo_exists())

    def renovar(self):
        self.encuentro, self.desde = Encuentro(self.modo), time.monotonic()
        self.foto = ImageTk.PhotoImage(self.encuentro.imagen(300))
        self.qr.configure(image=self.foto)
        self.numero.configure(text=self.encuentro.numero)
        self.preguntar()

    def preguntar(self):
        encuentro = self.encuentro
        en_segundo_plano(self.padre, lambda: self.boveda.recoger(encuentro.id), self.responder)

    def responder(self, mensaje, error):
        if not self.vivo():
            return
        if mensaje:
            try:
                return self.al_llegar(self.encuentro, self.encuentro.abrir(mensaje))
            except ValueError:
                self.aviso.configure(text="Ese código no era válido. Escanea el nuevo.", fg=ROJO)
                return self.renovar()
        if error:
            self.aviso.configure(text=error, fg=ROJO)
        if time.monotonic() - self.desde > VIDA_QR_S:
            return self.renovar()
        self.padre.after(4000 if error else 1200, lambda: self.vivo() and self.preguntar())


class Acceso:
    """Ventana inicial: crear la cuenta la primera vez, o entrar."""

    def __init__(self, boveda: Boveda):
        self.boveda, self.dentro = boveda, False
        self.raiz = tk.Tk()
        self.raiz.title("ANNTHO")
        self.raiz.configure(bg=FONDO, padx=44, pady=34)
        self.raiz.resizable(False, False)
        self.logo = logotipo(34)
        tk.Label(self.raiz, image=self.logo, bg=FONDO).pack(pady=(0, 18))
        self.marco = tk.Frame(self.raiz, bg=FONDO)
        self.marco.pack(fill="x")
        self.raiz.bind("<Return>", lambda _: self.enviar())
        self.pintar_qr()
        self.raiz.update_idletasks()
        w, h = self.raiz.winfo_reqwidth(), self.raiz.winfo_reqheight()
        x, y = (self.raiz.winfo_screenwidth() - w) // 2, (self.raiz.winfo_screenheight() - h) // 2
        self.raiz.geometry(f"+{x}+{y}")
        self.raiz.lift()
        self.raiz.focus_force()

    def pintar_qr(self, aviso=""):
        self.vaciar()
        tk.Label(self.marco, text="Escanea con tu celular", bg=FONDO, fg=BLANCO, font=(FUENTE, 17)).pack()
        self.vista = VistaQR(self.marco, self.boveda, "entrar", self.llego_celular)
        if aviso:
            self.vista.aviso.configure(text=aviso, fg=ROJO)
        boton(self.marco, "Usar contraseña maestra", lambda: self.pintar(not MARCA_CUENTA.exists())).pack(fill="x")

    def llego_celular(self, _, secreto):
        self.vista.aviso.configure(text="Huella recibida. Entrando…", fg=BLANCO)

        def fin(_, error):
            if error:
                return self.pintar_qr(error)
            self.dentro = True
            self.raiz.destroy()

        en_segundo_plano(self.raiz, lambda: self.boveda.entrar_con_celular(secreto), fin)

    def vaciar(self):
        self.principal = None  # sin formulario a la vista
        for hijo in self.marco.winfo_children():
            hijo.destroy()

    def pintar(self, creando, correo="", aviso="", color=GRIS):
        self.creando = creando
        self.vaciar()
        titulo = "Crea tu cuenta" if creando else "Entra a tu bóveda"
        tk.Label(self.marco, text=titulo, bg=FONDO, fg=BLANCO, font=(FUENTE, 17)).pack(anchor="w")
        self.correo = campo(self.marco, "Correo", correo)
        self.maestra = campo(self.marco, "Contraseña maestra", oculto=True)
        self.repetida = campo(self.marco, "Repite la contraseña maestra", oculto=True) if creando else None
        if creando and not aviso:
            aviso = f"Mínimo {LARGO_MINIMO} caracteres. Apúntala en un lugar seguro:\nsi la olvidas, nadie puede recuperar tus datos."
        self.aviso = tk.Label(
            self.marco, text=aviso, bg=FONDO, fg=color, font=(FUENTE, 10), justify="left", wraplength=360
        )
        self.aviso.pack(anchor="w", pady=(12, 12))
        self.principal = boton(self.marco, "Crear cuenta" if creando else "Entrar", self.enviar, True, 13)
        self.principal.pack(fill="x")
        otro = "Ya tengo cuenta" if creando else "Crear una cuenta"
        self.otro = boton(self.marco, otro, lambda: self.pintar(not creando, self.correo.get()))
        self.otro.pack(fill="x", pady=(8, 0))
        boton(self.marco, "Entrar con el celular", self.pintar_qr).pack(fill="x", pady=(8, 0))
        (self.maestra if correo else self.correo).focus_set()

    def decir(self, texto, color=ROJO):
        self.aviso.configure(text=texto, fg=color)

    def ocupado(self, si):
        for b in (self.principal, self.otro):
            b.configure(state="disabled" if si else "normal")

    def enviar(self):
        if not self.principal or self.principal["state"] == "disabled":
            return
        correo, maestra, creando = self.correo.get().strip(), self.maestra.get(), self.creando
        if "@" not in correo or not maestra:
            return self.decir("Escribe tu correo y la contraseña maestra.")
        if creando and len(maestra) < LARGO_MINIMO:
            return self.decir(f"La contraseña maestra necesita al menos {LARGO_MINIMO} caracteres.")
        if creando and maestra != self.repetida.get():
            return self.decir("Las dos contraseñas no coinciden.")
        self.ocupado(True)
        self.decir("Creando tu cuenta…" if creando else "Entrando…", GRIS)

        def trabajo():
            if creando and not self.boveda.crear_cuenta(correo, maestra):
                return "confirmar"
            self.boveda.entrar(correo, maestra)
            return "dentro"

        def fin(resultado, error):
            if error:
                self.ocupado(False)
                return self.decir(error)
            try:
                MARCA_CUENTA.touch()
            except OSError:
                pass
            if resultado == "confirmar":
                texto = "Cuenta creada. Abre el correo que te llegó, confirma con el enlace y vuelve aquí para entrar."
                return self.pintar(False, correo, texto, BLANCO)
            self.dentro = True
            self.raiz.destroy()

        en_segundo_plano(self.raiz, trabajo, fin)

    def ejecutar(self) -> bool:
        self.raiz.mainloop()
        return self.dentro


class Menu:
    """Barra que se abre con Insert: 1 Instagram, 2 Xbox, 0 para gestionar las credenciales."""

    def __init__(self, boveda: Boveda):
        self.boveda = boveda
        self.raiz = tk.Tk()
        self.raiz.withdraw()
        self.raiz.title("ANNTHO")
        self.raiz.overrideredirect(True)
        self.raiz.attributes("-topmost", True)
        self.raiz.configure(bg=LINEA)
        self.logo = logotipo(11)
        self.cuerpo = tk.Frame(self.raiz, bg=FONDO)
        self.cuerpo.pack(padx=1, pady=1)
        self.raiz.update_idletasks()
        # La barra no roba el foco: el cursor sigue en el campo donde se va a pegar
        ventana = ctypes.windll.user32.GetAncestor(self.raiz.winfo_id(), 2)
        estilo = ctypes.windll.user32.GetWindowLongW(ventana, -20)
        ctypes.windll.user32.SetWindowLongW(ventana, -20, estilo | 0x08000000)
        self.modo = "oculto"  # oculto, barra, aviso, pegar o gestion
        self.paso = None  # (cuenta, "usuario" | "contraseña", marca del portapapeles, desde)
        self.soltado = True
        self.editor = self.reloj = None
        self.atajos = Atajos()
        if self.atajos.disponible:
            self.avisar("Pulsa Insert para abrir el menú", 5000)
        else:
            self.gestionar("Otro programa usa la tecla Insert")
        self.raiz.after(30, self.escuchar)

    def cuentas(self) -> list[dict]:
        """Instagram y Xbox siempre primero; luego, las que se hayan añadido."""
        guardadas = {c["nombre"]: c for c in self.boveda.cuentas}
        fijas = [
            guardadas.get(n) or {"nombre": n, "url": url, "usuario": "", "clave": ""} for n, url in SERVICIOS.items()
        ]
        return fijas + [c for n, c in guardadas.items() if n not in SERVICIOS]

    # --- Teclas ---

    def escuchar(self):
        try:
            while True:
                self.tecla(self.atajos.cola.get_nowait())
        except queue.Empty:
            pass
        self.raiz.after(30, self.escuchar)

    def tecla(self, tecla):
        if tecla == "insert":
            if self.modo == "pegar":
                self.terminar("Cancelado")
            elif self.modo in ("oculto", "aviso"):
                self.barra()
            else:
                self.esconder()
        elif self.modo == "barra":
            if tecla == "esc":
                self.esconder()
            elif tecla == "0":
                self.gestionar()
            elif int(tecla) <= len(self.cuentas()):
                self.elegir(self.cuentas()[int(tecla) - 1])

    def elegir(self, cuenta):
        if cuenta["usuario"]:
            self.iniciar(cuenta)
        else:  # todavía no está guardada
            self.esconder()
            self.editar(cuenta)

    # --- Vistas ---

    def preparar(self, modo, margen=(12, 7)):
        if self.reloj:
            self.raiz.after_cancel(self.reloj)
            self.reloj = None
        if (modo == "barra") != (self.modo == "barra"):
            self.atajos.menu(modo == "barra")
        self.modo = modo
        for hijo in self.cuerpo.winfo_children():
            hijo.destroy()
        self.cuerpo.configure(padx=margen[0], pady=margen[1])

    def mostrar(self, ms=None):
        """Abajo y en el centro, encima de la barra de tareas."""
        self.raiz.update_idletasks()
        area = wintypes.RECT()
        ctypes.windll.user32.SystemParametersInfoW(0x30, 0, ctypes.byref(area), 0)
        x = (area.left + area.right - self.raiz.winfo_reqwidth()) // 2
        y = area.bottom - self.raiz.winfo_reqheight() - 14
        self.raiz.geometry(f"+{x}+{y}")
        self.raiz.deiconify()
        if ms:
            self.reloj = self.raiz.after(ms, self.esconder)

    def esconder(self):
        self.preparar("oculto")
        self.raiz.withdraw()

    def texto(self, texto, color=BLANCO, tam=10, hueco=0):
        etiqueta = tk.Label(self.cuerpo, text=texto, bg=FONDO, fg=color, font=(FUENTE, tam))
        etiqueta.pack(side="left", padx=(hueco, 0))
        return etiqueta

    def barra(self):
        self.preparar("barra")
        tk.Label(self.cuerpo, image=self.logo, bg=FONDO).pack(side="left", padx=(0, 4))
        opciones = [(str(i), c["nombre"], lambda c=c: self.elegir(c)) for i, c in enumerate(self.cuentas()[:9], 1)]
        for numero, nombre, accion in opciones + [("0", "Gestionar", self.gestionar)]:
            tenue = numero == "0"
            for etiqueta in (
                self.texto(numero, GRIS, hueco=12),
                self.texto(nombre, GRIS if tenue else BLANCO, hueco=2),
            ):
                etiqueta.configure(cursor="hand2")
                etiqueta.bind("<Button-1>", lambda _, a=accion: a())
        self.mostrar(MENU_VISIBLE_MS)

    def avisar(self, texto, ms=2500):
        self.preparar("aviso")
        tk.Label(self.cuerpo, image=self.logo, bg=FONDO).pack(side="left", padx=(0, 4))
        self.texto(texto, hueco=10)
        self.mostrar(ms)

    def gestionar(self, aviso=""):
        self.preparar("gestion", (16, 14))
        cabecera = tk.Frame(self.cuerpo, bg=FONDO)
        cabecera.pack(fill="x", pady=(0, 8))
        tk.Label(cabecera, image=self.logo, bg=FONDO).pack(side="left", padx=(0, 60))
        boton(cabecera, "Ocultar", self.esconder, tam=9).pack(side="right")
        for cuenta in self.cuentas():
            fila = tk.Frame(self.cuerpo, bg=FONDO)
            fila.pack(fill="x", pady=2)
            tk.Label(fila, text=cuenta["nombre"], bg=FONDO, fg=BLANCO, font=(FUENTE, 11)).pack(side="left", padx=(0, 24))
            texto = "Editar" if cuenta["usuario"] else "Guardar credencial"
            boton(fila, texto, lambda c=cuenta: self.editar(c), tam=10).pack(side="right")
        nueva = {"nombre": "", "url": "https://", "usuario": "", "clave": ""}
        boton(self.cuerpo, "+ Añadir otra", lambda: self.editar(nueva), tam=10).pack(fill="x", pady=(8, 2))
        boton(self.cuerpo, "Vincular celular", self.vincular, tam=10).pack(fill="x", pady=2)
        boton(self.cuerpo, "Cerrar programa", self.salir, tam=10).pack(fill="x", pady=2)
        if aviso:
            tk.Label(self.cuerpo, text=aviso, bg=FONDO, fg=GRIS, font=(FUENTE, 10)).pack(anchor="w", pady=(8, 0))
        self.mostrar()

    # --- Celular ---

    def vincular(self):
        """Muestra el QR, compara números y guarda el acceso de ese celular."""
        if self.editor and self.editor.winfo_exists():
            self.editor.destroy()
        self.esconder()
        v = self.editor = tk.Toplevel(self.raiz, bg=FONDO, padx=36, pady=26)
        v.title("Vincular celular")
        v.resizable(False, False)
        v.attributes("-topmost", True)
        marco = tk.Frame(v, bg=FONDO)
        marco.pack()

        def cambiar(titulo, numero, texto):
            for hijo in marco.winfo_children():
                hijo.destroy()
            tk.Label(marco, text=titulo, bg=FONDO, fg=BLANCO, font=(FUENTE, 17)).pack()
            if numero:
                tk.Label(marco, text=numero, bg=FONDO, fg=BLANCO, font=(FUENTE, 30)).pack(pady=12)
            aviso = tk.Label(marco, text=texto, bg=FONDO, fg=GRIS, font=(FUENTE, 11), wraplength=320)
            aviso.pack(pady=(4, 14))
            return aviso

        def llego(encuentro, secreto):
            aviso = cambiar(
                "¿Ves este número en tu celular?", encuentro.confirmacion,
                "Si no coincide, otra persona escaneó el código: pulsa No.",
            )  # fmt: skip

            def si():
                for b in botones:
                    b.configure(state="disabled")
                aviso.configure(text="Vinculando…")
                en_segundo_plano(self.raiz, lambda: self.boveda.vincular_celular(secreto), fin)

            def fin(_, error):
                if not v.winfo_exists():
                    return
                if error:
                    for b in botones:
                        b.configure(state="normal")
                    return aviso.configure(text=error, fg=ROJO)
                v.destroy()
                self.avisar("Celular vinculado. Ya puedes entrar con tu huella", 5000)

            botones = [boton(marco, "Sí, coincide", si, True, 12), boton(marco, "No", v.destroy, tam=12)]
            for b in botones:
                b.pack(fill="x", pady=3)

        tk.Label(marco, text="Vincula tu celular", bg=FONDO, fg=BLANCO, font=(FUENTE, 17)).pack()
        VistaQR(marco, self.boveda, "vincular", llego)

        def quitar():
            def listo(_, error):
                if v.winfo_exists():
                    v.destroy()
                self.avisar(error or "Celulares desvinculados", 4000)

            en_segundo_plano(self.raiz, self.boveda.desvincular_celulares, listo)

        todos = boton(marco, "Desvincular todos los celulares", lambda: todos.configure(
            text="Pulsa otra vez para desvincular", fg=ROJO, command=quitar
        ), tam=10)  # fmt: skip
        todos.pack(fill="x")
        v.update_idletasks()
        x, y = (v.winfo_screenwidth() - v.winfo_reqwidth()) // 2, (v.winfo_screenheight() - v.winfo_reqheight()) // 2
        v.geometry(f"+{x}+{y}")
        v.focus_force()

    # --- Guardar ---

    def editar(self, cuenta):
        if self.editor and self.editor.winfo_exists():
            self.editor.destroy()
        fijo, existe = cuenta["nombre"] in SERVICIOS, cuenta in self.boveda.cuentas
        v = self.editor = tk.Toplevel(self.raiz, bg=FONDO, padx=30, pady=24)
        v.title(cuenta["nombre"] or "Nueva credencial")
        v.resizable(False, False)
        v.attributes("-topmost", True)
        tk.Label(v, text=cuenta["nombre"] or "Nueva credencial", bg=FONDO, fg=BLANCO, font=(FUENTE, 16)).pack(anchor="w")
        nombre = None if fijo else campo(v, "Nombre", cuenta["nombre"])
        url = None if fijo else campo(v, "Página de inicio de sesión", cuenta["url"])
        usuario = campo(v, "Usuario, correo o teléfono", cuenta["usuario"])
        clave = campo(v, "Contraseña", cuenta["clave"], oculto=True)
        ver = tk.BooleanVar(v)
        tk.Checkbutton(
            v, text="Mostrar contraseña", variable=ver, command=lambda: clave.configure(show="" if ver.get() else "•"),
            bg=FONDO, fg=GRIS, selectcolor=CAJA, activebackground=FONDO, activeforeground=BLANCO, font=(FUENTE, 10),
        ).pack(anchor="w", pady=(8, 0))  # fmt: skip
        aviso = tk.Label(v, text="Se cifra en esta compu antes de subirse.", bg=FONDO, fg=GRIS, font=(FUENTE, 10))
        aviso.pack(anchor="w", pady=10)

        def subir(cuentas, hecho):
            for b in botones:
                b.configure(state="disabled")
            aviso.configure(text="Guardando…", fg=GRIS)

            def fin(_, error):
                if error:
                    aviso.configure(text=error, fg=ROJO)
                    for b in botones:
                        b.configure(state="normal")
                    return
                v.destroy()
                self.avisar(hecho)

            en_segundo_plano(self.raiz, lambda: self.boveda.guardar(cuentas), fin)

        def guardar():
            nueva = {
                "nombre": cuenta["nombre"] if fijo else nombre.get().strip(),
                "url": cuenta["url"] if fijo else url.get().strip(),
                "usuario": usuario.get().strip(),
                "clave": clave.get(),
            }
            if not all(nueva.values()):
                return aviso.configure(text="Completa todos los campos.", fg=ROJO)
            if not nueva["url"].startswith("https://") or len(nueva["url"]) < 12:
                return aviso.configure(text="La página debe empezar por https://", fg=ROJO)
            otras = [c for c in self.boveda.cuentas if c is not cuenta]
            if any(c["nombre"] == nueva["nombre"] for c in otras) or (not fijo and nueva["nombre"] in SERVICIOS):
                return aviso.configure(text="Ya hay una credencial con ese nombre.", fg=ROJO)
            subir(otras + [nueva], f"{nueva['nombre']}: guardado y cifrado")

        botones = [boton(v, "Guardar", guardar, True, 12)]
        if existe:
            quitar = [c for c in self.boveda.cuentas if c is not cuenta]
            borrar = boton(v, "Borrar", lambda: borrar.configure(
                text="Pulsa otra vez para borrar", fg=ROJO, command=lambda: subir(quitar, f"{cuenta['nombre']}: borrado")
            ))  # fmt: skip
            botones.append(borrar)
        for b in botones:
            b.pack(fill="x", pady=(0, 6))
        v.bind("<Return>", lambda _: botones[0]["state"] == "normal" and guardar())
        v.update_idletasks()
        x, y = (v.winfo_screenwidth() - v.winfo_reqwidth()) // 2, (v.winfo_screenheight() - v.winfo_reqheight()) // 2
        v.geometry(f"+{x}+{y}")
        v.focus_force()
        (usuario if fijo else nombre).focus_set()

    # --- Iniciar sesión: el programa copia, el usuario pega ---

    def iniciar(self, cuenta):
        webbrowser.open_new_tab(cuenta["url"])
        self.copiar(cuenta, "usuario")
        self.raiz.after(40, self.vigilar)

    def copiar(self, cuenta, que):
        marca = portapapeles.copiar(cuenta["usuario"] if que == "usuario" else cuenta["clave"])
        self.paso, self.soltado = (cuenta, que, marca, time.monotonic()), False
        self.preparar("pegar")
        nombre, orden = ("Usuario copiado", "pégalo") if que == "usuario" else ("Contraseña copiada", "pégala")
        self.texto(cuenta["nombre"], GRIS)
        self.texto(f"{nombre}, {orden}", tam=12, hueco=10)
        self.texto("Ctrl+V", GRIS, hueco=8)
        boton(self.cuerpo, "Ya está", self.avanzar, tam=9).pack(side="left", padx=(14, 4))
        boton(self.cuerpo, "✕", lambda: self.terminar("Cancelado"), tam=9).pack(side="left")
        self.mostrar()

    def vigilar(self):
        if not self.paso:
            return
        pulsado = portapapeles.pegando()
        if not pulsado:
            self.soltado = True
        if time.monotonic() - self.paso[3] > ESPERA_PEGAR_S:
            self.terminar("Se borró el portapapeles por seguridad")
        elif pulsado and self.soltado:
            self.soltado = False
            paso = self.paso
            # Se da tiempo a que la página lea el portapapeles antes de cambiarlo
            self.raiz.after(700, lambda: self.paso is paso and self.avanzar())
        self.raiz.after(40, self.vigilar)

    def avanzar(self):
        if self.paso[1] == "usuario":
            self.copiar(self.paso[0], "contraseña")
        else:
            self.terminar("Listo. Portapapeles borrado")

    def terminar(self, aviso):
        portapapeles.borrar(self.paso[2])
        self.paso = None
        self.avisar(aviso)

    def salir(self):
        if self.paso:
            portapapeles.borrar(self.paso[2])
        self.atajos.cerrar()
        self.raiz.destroy()

    def ejecutar(self):
        self.raiz.mainloop()


def main() -> int:
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except (AttributeError, OSError):
        pass
    boveda = Boveda()
    if not Acceso(boveda).ejecutar():
        return 1
    abrir_apps.main()
    Menu(boveda).ejecutar()
    return 0


if __name__ == "__main__":
    sys.exit(main())

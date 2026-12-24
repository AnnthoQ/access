"""Bóveda de credenciales: cifrado en este equipo y copia cifrada en Supabase.

De la contraseña maestra salen dos claves distintas (Argon2id + HKDF):
  - la de acceso, que es lo único que ve Supabase para iniciar sesión;
  - la de cifrado (AES-256-GCM), que nunca sale de este equipo.
Si se olvida la contraseña maestra, los datos no se pueden recuperar (salvo desde un
celular vinculado, que guarda acceso a esas dos claves en un sobre cifrado).
"""

import base64
import hashlib
import json
import os
import urllib.error
import urllib.request

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.hashes import SHA256
from cryptography.hazmat.primitives.kdf.argon2 import Argon2id
from cryptography.hazmat.primitives.kdf.hkdf import HKDFExpand

from celular import claves_del_sobre

SUPABASE_URL = "https://pvgdkcadqakfercyguhd.supabase.co"
# Clave publicable: está hecha para ir dentro de las apps. Los datos los protegen RLS y el cifrado.
SUPABASE_CLAVE = "sb_publishable_tDrJG5es83T4E2YgECrFZQ_qCNxhiKZ"
LARGO_MINIMO = 12


class ErrorBoveda(Exception):
    """Error con un mensaje que se puede enseñar al usuario."""


def derivar_claves(correo: str, maestra: str) -> tuple[str, bytes]:
    """(clave de acceso para Supabase, clave de cifrado). Cambiar algo aquí deja fuera a las cuentas existentes."""
    sal = hashlib.sha256(b"anntho-boveda-v1|" + correo.encode()).digest()
    raiz = Argon2id(salt=sal, length=32, iterations=3, lanes=4, memory_cost=128 * 1024).derive(maestra.encode())
    acceso = HKDFExpand(SHA256(), 32, b"acceso").derive(raiz)
    return base64.urlsafe_b64encode(acceso).decode(), HKDFExpand(SHA256(), 32, b"cifrado").derive(raiz)


class Boveda:
    def __init__(self, url: str = SUPABASE_URL):
        self.url = url
        self.cuentas: list[dict] = []
        self._version = 0  # 0: todavía no hay nada guardado
        self._token = self._refresco = self._usuario = None
        self._clave = b""
        self._correo = self._acceso = ""

    # --- Supabase ---

    def _pedir(self, metodo, ruta, cuerpo=None, con_sesion=False, reintento=True):
        cabeceras = {"apikey": SUPABASE_CLAVE, "Content-Type": "application/json", "Prefer": "return=representation"}
        if con_sesion:
            cabeceras["Authorization"] = f"Bearer {self._token}"
        datos = None if cuerpo is None else json.dumps(cuerpo).encode()
        pedido = urllib.request.Request(self.url + ruta, data=datos, headers=cabeceras, method=metodo)
        try:
            with urllib.request.urlopen(pedido, timeout=20) as respuesta:
                return json.loads(respuesta.read() or b"null")
        except urllib.error.HTTPError as error:
            if error.code == 401 and con_sesion and reintento:  # la sesión dura una hora
                self._abrir_sesion("refresh_token", {"refresh_token": self._refresco})
                return self._pedir(metodo, ruta, cuerpo, True, False)
            try:
                detalle = json.loads(error.read())
            except ValueError:
                detalle = {}
            raise ErrorBoveda(self._explicar(error.code, detalle)) from None
        except OSError:
            raise ErrorBoveda("No hay conexión con Supabase. Revisa tu internet.") from None

    @staticmethod
    def _explicar(codigo, detalle) -> str:
        motivo = detalle.get("error_code") or detalle.get("code") or ""
        conocidos = {
            "invalid_credentials": "Correo o contraseña maestra incorrectos.",
            "email_not_confirmed": "Falta confirmar tu correo: abre el enlace que te llegó y vuelve a entrar.",
            "user_already_exists": "Ese correo ya tiene cuenta.",
            "email_address_invalid": "Ese correo no es válido.",
            "over_email_send_rate_limit": "Supabase ha enviado demasiados correos. Espera una hora y reintenta.",
            "23505": "La bóveda cambió en otro equipo. Cierra y vuelve a entrar.",
        }
        return conocidos.get(str(motivo), f"Supabase respondió con un error ({codigo} {motivo}).")

    def _abrir_sesion(self, tipo, cuerpo):
        sesion = self._pedir("POST", f"/auth/v1/token?grant_type={tipo}", cuerpo)
        self._token, self._refresco = sesion["access_token"], sesion["refresh_token"]
        self._usuario = sesion["user"]["id"]

    # --- Cuenta ---

    def crear_cuenta(self, correo: str, maestra: str) -> bool:
        """Crea la cuenta. True si ya se puede entrar; False si hay que confirmar el correo."""
        correo = correo.strip().lower()
        acceso, _ = derivar_claves(correo, maestra)
        r = self._pedir("POST", "/auth/v1/signup", {"email": correo, "password": acceso})
        usuario = r.get("user") or r
        if usuario.get("identities") == []:  # así responde Supabase si el correo ya existe
            nombre, _, dominio = correo.partition("@")
            raise ErrorBoveda(f"Ese correo ya se usa en DBL. Prueba con {nombre}+boveda@{dominio}: te llega igual.")
        return "access_token" in r

    def entrar(self, correo: str, maestra: str) -> None:
        correo = correo.strip().lower()
        self._entrar(correo, *derivar_claves(correo, maestra))

    def _entrar(self, correo, acceso, clave):
        self._correo, self._acceso, self._clave = correo, acceso, clave
        self._abrir_sesion("password", {"email": correo, "password": acceso})
        filas = self._pedir("GET", "/rest/v1/boveda?select=datos,version", con_sesion=True)
        if filas:
            self.cuentas = self._descifrar(filas[0]["datos"])
            self._version = filas[0]["version"]

    # --- Celular ---

    def recoger(self, id_buzon: str) -> str | None:
        """Mensaje que dejó el celular, si ya llegó. Solo se puede recoger una vez."""
        return self._pedir("POST", "/rest/v1/rpc/boveda_recoger", {"p_id": id_buzon})

    def entrar_con_celular(self, secreto: bytes) -> None:
        id_sobre, clave = claves_del_sobre(secreto)
        sobre = self._pedir("POST", "/rest/v1/rpc/boveda_sobre", {"p_id": id_sobre})
        if not sobre:
            raise ErrorBoveda("Ese celular ya no está vinculado. Entra con la contraseña maestra.")
        crudo = base64.b64decode(sobre)
        try:
            datos = json.loads(AESGCM(clave).decrypt(crudo[:12], crudo[12:], id_sobre.encode()))
        except InvalidTag:
            raise ErrorBoveda("No se pudo abrir el acceso de ese celular.") from None
        self._entrar(datos["correo"], datos["acceso"], base64.b64decode(datos["clave"]))

    def vincular_celular(self, secreto: bytes) -> None:
        id_sobre, clave = claves_del_sobre(secreto)
        datos = {"correo": self._correo, "acceso": self._acceso, "clave": base64.b64encode(self._clave).decode()}
        nonce = os.urandom(12)
        cifrado = AESGCM(clave).encrypt(nonce, json.dumps(datos).encode(), id_sobre.encode())
        sobre = base64.b64encode(nonce + cifrado).decode()
        self._pedir("POST", "/rest/v1/boveda_celular", {"id": id_sobre, "datos": sobre}, con_sesion=True)

    def celulares(self) -> int:
        return len(self._pedir("GET", "/rest/v1/boveda_celular?select=id", con_sesion=True))

    def desvincular_celulares(self) -> None:
        self._pedir("DELETE", f"/rest/v1/boveda_celular?user_id=eq.{self._usuario}", con_sesion=True)

    # --- Datos ---

    def _contexto(self) -> bytes:
        return f"anntho-boveda-v1|{self._usuario}".encode()

    def _cifrar(self, cuentas) -> str:
        nonce = os.urandom(12)
        texto = json.dumps(cuentas, ensure_ascii=False).encode()
        return base64.b64encode(nonce + AESGCM(self._clave).encrypt(nonce, texto, self._contexto())).decode()

    def _descifrar(self, datos: str) -> list[dict]:
        crudo = base64.b64decode(datos)
        try:
            return json.loads(AESGCM(self._clave).decrypt(crudo[:12], crudo[12:], self._contexto()))
        except InvalidTag:
            raise ErrorBoveda("No se pudo descifrar la bóveda. No se ha cambiado nada.") from None

    def guardar(self, cuentas: list[dict]) -> None:
        """Sube la lista completa cifrada; solo cambia la copia local si Supabase la aceptó."""
        cuerpo = {"datos": self._cifrar(cuentas), "version": self._version + 1}
        if self._version == 0:
            self._pedir("POST", "/rest/v1/boveda", cuerpo, con_sesion=True)
        else:
            ruta = f"/rest/v1/boveda?user_id=eq.{self._usuario}&version=eq.{self._version}"
            if not self._pedir("PATCH", ruta, cuerpo, con_sesion=True):
                raise ErrorBoveda("La bóveda cambió en otro equipo. Cierra y vuelve a entrar.")
        self._version += 1
        self.cuentas = cuentas

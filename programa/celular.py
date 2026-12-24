"""Acceso con el celular: QR en la compu, huella en el teléfono.

La compu crea una clave de un solo uso y la enseña en el QR. El celular, tras la huella,
obtiene un secreto y lo devuelve cifrado para esa clave por un buzón de Supabase.
Ese secreto abre el sobre con las claves de la bóveda; ni Supabase ni quien
fotografíe el QR pueden leerlo.
"""

import base64
import hashlib

import segno
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.hashes import SHA256
from cryptography.hazmat.primitives.kdf.hkdf import HKDF, HKDFExpand
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from PIL import Image

PAGINA = "https://annthoq.github.io/access/"  # la huella queda ligada a esta dirección


def seis_cifras(datos: bytes) -> str:
    n = f"{int.from_bytes(hashlib.sha256(datos).digest()[:4], 'big') % 1_000_000:06d}"
    return f"{n[:3]} {n[3:]}"


class Encuentro:
    """Un QR de un solo uso. modo: "entrar" o "vincular"."""

    def __init__(self, modo: str):
        self.modo = modo
        self._privada = ec.generate_private_key(ec.SECP256R1())
        self.publica = self._privada.public_key().public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)
        self.id = hashlib.sha256(self.publica).hexdigest()
        self.numero = seis_cifras(self.publica)
        self.confirmacion = ""  # al vincular, debe coincidir con la que muestra el celular
        self.enlace = f"{PAGINA}#m={modo}&k={base64.urlsafe_b64encode(self.publica).decode().rstrip('=')}"

    def imagen(self, lado: int) -> Image.Image:
        matriz = [list(fila) for fila in segno.make(self.enlace, error="m", micro=False).matrix]
        n, margen = len(matriz), 4
        chica = Image.new("L", (n + 2 * margen,) * 2, 255)
        for y, fila in enumerate(matriz):
            for x, valor in enumerate(fila):
                if valor:
                    chica.putpixel((x + margen, y + margen), 0)
        escala = max(1, lado // chica.width)  # múltiplo exacto: bordes nítidos
        return chica.resize((chica.width * escala,) * 2, Image.Resampling.NEAREST)

    def abrir(self, mensaje: str) -> bytes:
        """Descifra el secreto que mandó el celular. Lanza ValueError si no es válido."""
        try:
            crudo = base64.b64decode(mensaje, validate=True)
            suya, nonce, cifrado = crudo[:65], crudo[65:77], crudo[77:]
            comun = self._privada.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), suya))
            info = f"anntho-buzon-v1|{self.modo}".encode()
            clave = HKDF(SHA256(), 32, salt=self.publica + suya, info=info).derive(comun)
            secreto = AESGCM(clave).decrypt(nonce, cifrado, None)
        except (ValueError, InvalidTag):
            raise ValueError("mensaje no válido") from None
        if len(secreto) != 32:
            raise ValueError("mensaje no válido")
        self.confirmacion = seis_cifras(self.publica + suya)
        return secreto


def claves_del_sobre(secreto: bytes) -> tuple[str, bytes]:
    """(identificador del sobre en Supabase, clave que lo abre)."""
    return (
        HKDFExpand(SHA256(), 32, b"anntho-sobre-id").derive(secreto).hex(),
        HKDFExpand(SHA256(), 32, b"anntho-sobre-clave").derive(secreto),
    )

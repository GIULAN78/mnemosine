# -*- coding: utf-8 -*-
"""Crea le icone di Mnemosine (blu piatto + lettera M in oro metallizzato).
Se in futuro avrai un'immagine tua, sostituisci i tre file in static/icons/."""
import os
import sys

from PIL import Image, ImageDraw, ImageFont, ImageOps

BLU = (20, 59, 143)
ORO_ALTO = "#ffd04d"
ORO_BASSO = "#c8971f"
CARTELLA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static", "icons")
FONT_POSSIBILI = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf",
    "/usr/share/fonts/dejavu/DejaVuSerif-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSerif-Bold.ttf",
]


def trova_font(dimensione):
    for percorso in FONT_POSSIBILI:
        if os.path.exists(percorso):
            return ImageFont.truetype(percorso, dimensione)
    sys.exit("Nessun font trovato: installa fonts-dejavu-core (sudo apt install fonts-dejavu-core).")


def lamina(maschera):
    """Riempie la maschera con un gradiente d'oro dall'alto verso il basso."""
    sfumatura = Image.linear_gradient("L").resize(maschera.size)
    oro = ImageOps.colorize(sfumatura, black=ORO_ALTO, white=ORO_BASSO).convert("RGBA")
    oro.putalpha(maschera)
    return oro


def disegna(lato, scala, tondo):
    immagine = Image.new("RGBA", (lato, lato), BLU + (255,))
    contenuto = int(lato * scala)
    margine = (lato - contenuto) // 2

    # cerchio d'oro (anello)
    anello = Image.new("L", (lato, lato), 0)
    d = ImageDraw.Draw(anello)
    spessore = max(4, lato // 48)
    d.ellipse([margine, margine, lato - margine, lato - margine], outline=255, width=spessore)
    immagine.alpha_composite(lamina(anello))

    # lettera M
    font = trova_font(int(contenuto * 0.62))
    lettera = Image.new("L", (lato, lato), 0)
    d = ImageDraw.Draw(lettera)
    d.text((lato / 2, lato / 2), "M", font=font, fill=255, anchor="mm")
    immagine.alpha_composite(lamina(lettera))

    if tondo:
        maschera = Image.new("L", (lato, lato), 0)
        ImageDraw.Draw(maschera).rounded_rectangle([0, 0, lato, lato], radius=lato // 5, fill=255)
        ritagliata = Image.new("RGBA", (lato, lato), (0, 0, 0, 0))
        ritagliata.paste(immagine, (0, 0), maschera)
        return ritagliata
    return immagine


def main():
    os.makedirs(CARTELLA, exist_ok=True)
    normale = disegna(512, 0.86, tondo=True)
    normale.save(os.path.join(CARTELLA, "icon-512.png"))
    normale.resize((192, 192), Image.LANCZOS).save(os.path.join(CARTELLA, "icon-192.png"))
    # maschera adattiva: sfondo pieno a tutto campo, contenuto nella zona sicura (80%)
    disegna(512, 0.62, tondo=False).save(os.path.join(CARTELLA, "maskable-512.png"))
    print("Icone create in", CARTELLA)


if __name__ == "__main__":
    main()

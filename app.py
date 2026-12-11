# -*- coding: utf-8 -*-
"""
MNEMOSINE - la biblioteca immateriale
Madre delle Muse e dea della memoria: qui si custodisce ciò che si è letto
e ciò che si vorrà leggere.

Configurazione (variabili d'ambiente, anche da file .env):
  SECRET_KEY                chiave di sessione (obbligatoria in produzione)
  DATABASE_URL              Postgres in produzione; se assente usa SQLite locale
  GOOGLE_CLIENT_ID          accesso con Google
  GOOGLE_CLIENT_SECRET
  GOOGLE_BOOKS_API_KEY      facoltativa, riduce i limiti di quota della ricerca libri
  ALEXANDRIA_SITE_URL       facoltativa: se assente il collegamento con Alexandria non esiste
  ALEXANDRIA_SEARCH_PATH    facoltativa, default /libreria?q={q}
  ALEXANDRIA_OPERA_PATH     facoltativa, default /opera/{id}
  ANDROID_PACKAGE_NAME      pacchetto Android (Play Store), per assetlinks.json
  ANDROID_SHA256_FINGERPRINTS  impronte SHA-256 separate da virgola
  CONTACT_EMAIL             contatto pubblico mostrato nelle pagine legali
"""
import json
import os
import re
import secrets
import time
from datetime import date, datetime, timedelta, timezone
from functools import wraps
from urllib.parse import quote

import requests
from authlib.integrations.flask_client import OAuth
from dotenv import load_dotenv
from flask import (Flask, Response, abort, flash, g, jsonify, redirect,
                   render_template, request, send_from_directory, session,
                   url_for)
from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import UniqueConstraint, func, or_
from werkzeug.middleware.proxy_fix import ProxyFix

load_dotenv()

BASE_DIR = os.path.abspath(os.path.dirname(__file__))


# ----------------------------------------------------------------------------
# Configurazione
# ----------------------------------------------------------------------------
def _url_database():
    url = os.environ.get("DATABASE_URL", "").strip()
    if not url:
        return "sqlite:///" + os.path.join(BASE_DIR, "mnemosine.db")
    # il driver è psycopg2: senza indicarlo SQLAlchemy 2.1 cercherebbe psycopg 3
    for prefisso in ("postgres://", "postgresql://"):
        if url.startswith(prefisso):
            return "postgresql+psycopg2://" + url[len(prefisso):]
    return url


def _chiave_segreta():
    chiave = os.environ.get("SECRET_KEY", "").strip()
    if chiave:
        return chiave
    cartella = os.path.join(BASE_DIR, "instance")
    percorso = os.path.join(cartella, ".secret_key")
    os.makedirs(cartella, exist_ok=True)
    if os.path.exists(percorso):
        with open(percorso, "r", encoding="utf-8") as f:
            valore = f.read().strip()
            if valore:
                return valore
    valore = secrets.token_hex(32)
    with open(percorso, "w", encoding="utf-8") as f:
        f.write(valore)
    os.chmod(percorso, 0o600)
    return valore


app = Flask(__name__)
app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)
app.config.update(
    SECRET_KEY=_chiave_segreta(),
    SQLALCHEMY_DATABASE_URI=_url_database(),
    SQLALCHEMY_TRACK_MODIFICATIONS=False,
    SQLALCHEMY_ENGINE_OPTIONS={"pool_pre_ping": True},
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.environ.get(
        "COOKIE_SECURE", "1" if os.environ.get("RENDER") else "0") == "1",
    PERMANENT_SESSION_LIFETIME=timedelta(days=365),
    MAX_CONTENT_LENGTH=5 * 1024 * 1024,
    JSON_AS_ASCII=False,
)

db = SQLAlchemy(app)

oauth = OAuth(app)
google = oauth.register(
    name="google",
    client_id=os.environ.get("GOOGLE_CLIENT_ID"),
    client_secret=os.environ.get("GOOGLE_CLIENT_SECRET"),
    server_metadata_url="https://accounts.google.com/.well-known/openid-configuration",
    client_kwargs={"scope": "openid email profile"},
)

ALEXANDRIA_SITE_URL = os.environ.get("ALEXANDRIA_SITE_URL", "").strip().rstrip("/")
ALEXANDRIA_SEARCH_PATH = os.environ.get("ALEXANDRIA_SEARCH_PATH", "/libreria?q={q}")
ALEXANDRIA_OPERA_PATH = os.environ.get("ALEXANDRIA_OPERA_PATH", "/opera/{id}")
CONTACT_EMAIL = os.environ.get("CONTACT_EMAIL", "").strip()

# Colori del marchio (blu piatto, oro metallizzato, avorio)
TEMA = {
    "sfondo": "#143b8f",
    "testata": "#0d2a78",
    "oro_chiaro": "#ffd04d",
    "oro_scuro": "#c8971f",
    "avorio": "#fffdf6",
}

STATI = [
    ("desiderato", "Desiderato"),
    ("da_leggere", "Da leggere"),
    ("in_lettura", "In lettura"),
    ("letto", "Letto"),
    ("abbandonato", "Abbandonato"),
]
FORMATI = [
    ("cartaceo", "Cartaceo"),
    ("ebook", "Ebook"),
    ("audiolibro", "Audiolibro"),
]
ORDINI = [
    ("recenti", "Aggiunti di recente"),
    ("titolo", "Titolo (A-Z)"),
    ("autore", "Autore (A-Z)"),
    ("voto", "Voto più alto"),
    ("lettura", "Letti di recente"),
]
STATI_SET = {k for k, _ in STATI}
FORMATI_SET = {k for k, _ in FORMATI}
ETICHETTE_STATO = dict(STATI)
ETICHETTE_FORMATO = dict(FORMATI)

CATEGORIE_BASE = [
    "Narrativa", "Classici", "Romanzi storici", "Giallo e thriller", "Horror",
    "Fantasy e fantascienza", "Rosa e sentimentale", "Avventura", "Umorismo",
    "Racconti", "Mitologia ed epica", "Poesia", "Teatro", "Fumetti e graphic novel",
    "Ragazzi", "Saggistica", "Storia", "Biografie e memorie", "Filosofia",
    "Scritti personali", "Libri personali",
]
PALETTE = [
    "#c8971f", "#0d2a78", "#2a7f8e", "#a0522d", "#6b3fa0",
    "#2e7d32", "#b23a48", "#5c6bc0", "#8d6e63", "#00838f",
]
MAX_CATEGORIE = 200
MAX_LIBRI_IMPORT = 5000


def adesso():
    return datetime.now(timezone.utc).replace(tzinfo=None)


# ----------------------------------------------------------------------------
# Modelli
# ----------------------------------------------------------------------------
libro_categoria = db.Table(
    "libro_categoria",
    db.Column("libro_id", db.Integer,
              db.ForeignKey("libro.id", ondelete="CASCADE"), primary_key=True),
    db.Column("categoria_id", db.Integer,
              db.ForeignKey("categoria.id", ondelete="CASCADE"), primary_key=True),
)


class Utente(db.Model):
    __tablename__ = "utente"
    id = db.Column(db.Integer, primary_key=True)
    google_id = db.Column(db.String(64), unique=True, index=True)
    email = db.Column(db.String(320), unique=True, index=True, nullable=False)
    nome = db.Column(db.String(200))
    foto_url = db.Column(db.String(600))
    alexandria_attivo = db.Column(db.Boolean, default=False, nullable=False)
    creato_il = db.Column(db.DateTime, default=adesso, nullable=False)
    ultimo_accesso = db.Column(db.DateTime, default=adesso)

    libri = db.relationship("Libro", back_populates="utente",
                            cascade="all, delete-orphan")
    categorie = db.relationship("Categoria", back_populates="utente",
                                cascade="all, delete-orphan")


class Categoria(db.Model):
    __tablename__ = "categoria"
    __table_args__ = (UniqueConstraint("utente_id", "nome", name="uq_categoria_utente_nome"),)
    id = db.Column(db.Integer, primary_key=True)
    utente_id = db.Column(db.Integer, db.ForeignKey("utente.id", ondelete="CASCADE"),
                          nullable=False, index=True)
    nome = db.Column(db.String(60), nullable=False)
    colore = db.Column(db.String(7), default="#c8971f", nullable=False)

    utente = db.relationship("Utente", back_populates="categorie")
    libri = db.relationship("Libro", secondary=libro_categoria,
                            back_populates="categorie")


class Libro(db.Model):
    __tablename__ = "libro"
    id = db.Column(db.Integer, primary_key=True)
    utente_id = db.Column(db.Integer, db.ForeignKey("utente.id", ondelete="CASCADE"),
                          nullable=False, index=True)
    titolo = db.Column(db.String(300), nullable=False)
    autore = db.Column(db.String(300))
    isbn = db.Column(db.String(20))
    copertina_url = db.Column(db.String(600))
    formato = db.Column(db.String(20), default="cartaceo", nullable=False)
    stato = db.Column(db.String(20), default="da_leggere", nullable=False, index=True)
    voto = db.Column(db.Integer)
    note = db.Column(db.Text)
    pagine = db.Column(db.Integer)
    anno = db.Column(db.Integer)
    data_inizio = db.Column(db.Date)
    data_fine = db.Column(db.Date)
    google_id = db.Column(db.String(40))
    alexandria_id = db.Column(db.String(40))
    creato_il = db.Column(db.DateTime, default=adesso, nullable=False)
    aggiornato_il = db.Column(db.DateTime, default=adesso, onupdate=adesso)

    utente = db.relationship("Utente", back_populates="libri")
    categorie = db.relationship("Categoria", secondary=libro_categoria,
                                back_populates="libri", order_by="Categoria.nome")

    def to_dict(self):
        return {
            "id": self.id,
            "titolo": self.titolo,
            "autore": self.autore,
            "isbn": self.isbn,
            "copertina_url": self.copertina_url,
            "formato": self.formato,
            "stato": self.stato,
            "stato_etichetta": ETICHETTE_STATO.get(self.stato, self.stato),
            "voto": self.voto,
            "note": self.note,
            "pagine": self.pagine,
            "anno": self.anno,
            "data_inizio": self.data_inizio.isoformat() if self.data_inizio else None,
            "data_fine": self.data_fine.isoformat() if self.data_fine else None,
            "google_id": self.google_id,
            "alexandria_id": self.alexandria_id,
            "categorie": [c.nome for c in self.categorie],
        }


def inizializza_database():
    with app.app_context():
        try:
            db.create_all()
        except Exception:
            # più processi che avviano insieme: le tabelle le crea il primo
            db.session.rollback()
            db.create_all()


inizializza_database()


# ----------------------------------------------------------------------------
# Utilità
# ----------------------------------------------------------------------------
def utente_corrente():
    if "utente_corrente" not in g:
        uid = session.get("uid")
        g.utente_corrente = db.session.get(Utente, uid) if uid else None
    return g.utente_corrente


def login_richiesto(f):
    @wraps(f)
    def interno(*args, **kwargs):
        if not utente_corrente():
            if request.path.startswith("/api/"):
                return jsonify(errore="Accesso richiesto"), 401
            destinazione = request.full_path if request.query_string else request.path
            return redirect(url_for("accedi", next=destinazione))
        return f(*args, **kwargs)
    return interno


def token_csrf():
    if "csrf" not in session:
        session["csrf"] = secrets.token_urlsafe(32)
    return session["csrf"]


def _destinazione_sicura(valore):
    if valore and valore.startswith("/") and not valore.startswith("//") \
            and "\\" not in valore:
        return valore
    return url_for("home")


def _testo(valore, massimo):
    if valore is None:
        return ""
    return str(valore).strip()[:massimo]


def _intero(valore, minimo, massimo):
    try:
        x = int(str(valore).strip())
    except (TypeError, ValueError):
        return None
    return x if minimo <= x <= massimo else None


def _data(valore):
    try:
        return date.fromisoformat(str(valore).strip())
    except (TypeError, ValueError):
        return None


def _url_immagine(valore):
    v = _testo(valore, 600)
    if v.startswith("http://"):
        v = "https://" + v[len("http://"):]
    return v if v.startswith("https://") else ""


def _colore(valore, predefinito="#c8971f"):
    v = _testo(valore, 7)
    return v if re.fullmatch(r"#[0-9a-fA-F]{6}", v) else predefinito


def _auto_date(libro):
    oggi = date.today()
    if libro.stato == "in_lettura" and not libro.data_inizio:
        libro.data_inizio = oggi
    if libro.stato == "letto" and not libro.data_fine:
        libro.data_fine = oggi


def _libro_mio(libro_id):
    libro = db.session.get(Libro, libro_id)
    if not libro or libro.utente_id != utente_corrente().id:
        abort(404)
    return libro


def _categoria_mia(categoria_id):
    categoria = db.session.get(Categoria, categoria_id)
    if not categoria or categoria.utente_id != utente_corrente().id:
        abort(404)
    return categoria


def _categorie_da(utente, ids=(), nomi=()):
    """Restituisce le categorie dell'utente scelte per id e/o per nome (creando le nuove)."""
    esistenti = Categoria.query.filter_by(utente_id=utente.id).all()
    per_id = {c.id: c for c in esistenti}
    per_nome = {c.nome.lower(): c for c in esistenti}
    scelte = []
    for v in ids:
        try:
            c = per_id.get(int(v))
        except (TypeError, ValueError):
            c = None
        if c is not None and c not in scelte:
            scelte.append(c)
    for nome in nomi:
        nome = _testo(nome, 60)
        if not nome:
            continue
        c = per_nome.get(nome.lower())
        if c is None:
            if len(per_nome) >= MAX_CATEGORIE:
                continue
            c = Categoria(utente_id=utente.id, nome=nome,
                          colore=PALETTE[len(per_nome) % len(PALETTE)])
            db.session.add(c)
            per_nome[nome.lower()] = c
        if c not in scelte:
            scelte.append(c)
    return scelte


def _applica_dati(libro, dati):
    """Valida e applica i campi di un libro (da modulo o da importazione). Restituisce gli errori."""
    errori = []
    titolo = _testo(dati.get("titolo"), 300)
    if not titolo:
        errori.append("Il titolo è obbligatorio.")
    libro.titolo = titolo
    libro.autore = _testo(dati.get("autore"), 300) or None
    libro.isbn = re.sub(r"[^0-9Xx]", "", _testo(dati.get("isbn"), 30))[:13] or None
    libro.copertina_url = _url_immagine(dati.get("copertina_url")) or None

    formato = _testo(dati.get("formato"), 20)
    libro.formato = formato if formato in FORMATI_SET else "cartaceo"
    stato = _testo(dati.get("stato"), 20)
    libro.stato = stato if stato in STATI_SET else "da_leggere"

    libro.voto = _intero(dati.get("voto"), 1, 5)
    libro.note = _testo(dati.get("note"), 5000) or None
    libro.pagine = _intero(dati.get("pagine"), 1, 20000)
    libro.anno = _intero(dati.get("anno"), -3000, 2100)
    libro.data_inizio = _data(dati.get("data_inizio"))
    libro.data_fine = _data(dati.get("data_fine"))
    libro.google_id = _testo(dati.get("google_id"), 40) or None
    libro.alexandria_id = _testo(dati.get("alexandria_id"), 40) or None

    if libro.data_inizio and libro.data_fine and libro.data_fine < libro.data_inizio:
        errori.append("La data di fine lettura non può precedere quella di inizio.")
    _auto_date(libro)
    return errori


def alexandria_attiva():
    u = utente_corrente()
    return bool(ALEXANDRIA_SITE_URL and u and u.alexandria_attivo)


def link_alexandria_cerca(libro):
    if not alexandria_attiva():
        return None
    titolo = libro["titolo"] if isinstance(libro, dict) else libro.titolo
    autore = libro["autore"] if isinstance(libro, dict) else libro.autore
    termini = quote(" ".join(p for p in (titolo, autore) if p))
    return ALEXANDRIA_SITE_URL + ALEXANDRIA_SEARCH_PATH.replace("{q}", termini)


def link_alexandria_opera(libro):
    if not alexandria_attiva() or not libro.alexandria_id:
        return None
    return ALEXANDRIA_SITE_URL + ALEXANDRIA_OPERA_PATH.replace(
        "{id}", quote(str(libro.alexandria_id)))


@app.context_processor
def contesto():
    return {
        "STATI": STATI,
        "FORMATI": FORMATI,
        "ORDINI": ORDINI,
        "ETICHETTE_STATO": ETICHETTE_STATO,
        "ETICHETTE_FORMATO": ETICHETTE_FORMATO,
        "TEMA": TEMA,
        "utente": utente_corrente(),
        "csrf_token": token_csrf,
        "alexandria_disponibile": bool(ALEXANDRIA_SITE_URL),
        "alexandria_attiva": alexandria_attiva(),
        "link_alexandria_cerca": link_alexandria_cerca,
        "link_alexandria_opera": link_alexandria_opera,
        "email_contatto": CONTACT_EMAIL,
        "anno_corrente": date.today().year,
    }


@app.template_filter("data_it")
def filtro_data_it(valore):
    return valore.strftime("%d/%m/%Y") if valore else ""


@app.before_request
def controlla_csrf():
    if request.method in ("POST", "PUT", "PATCH", "DELETE"):
        inviato = request.headers.get("X-CSRF-Token") or request.form.get("csrf") or ""
        atteso = session.get("csrf", "")
        if not atteso or not secrets.compare_digest(inviato.encode(), atteso.encode()):
            if request.path.startswith("/api/"):
                return jsonify(errore="Sessione scaduta: ricarica la pagina."), 400
            abort(400)


@app.after_request
def intestazioni(risposta):
    risposta.headers.setdefault("X-Content-Type-Options", "nosniff")
    risposta.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    risposta.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
    return risposta


def _errore(codice, messaggio):
    if request.path.startswith("/api/"):
        return jsonify(errore=messaggio), codice
    return render_template("errore.html", codice=codice, messaggio=messaggio), codice


@app.errorhandler(400)
def errore_400(_):
    return _errore(400, "Richiesta non valida o sessione scaduta. Ricarica la pagina e riprova.")


@app.errorhandler(404)
def errore_404(_):
    return _errore(404, "Questa pagina non esiste, o la memoria non la conserva più.")


@app.errorhandler(413)
def errore_413(_):
    return _errore(413, "Il file è troppo grande.")


@app.errorhandler(500)
def errore_500(_):
    db.session.rollback()
    return _errore(500, "Qualcosa è andato storto. Riprova tra poco.")


# ----------------------------------------------------------------------------
# Accesso con Google
# ----------------------------------------------------------------------------
@app.route("/accedi")
def accedi():
    if utente_corrente():
        return redirect(_destinazione_sicura(request.args.get("next")))
    session["dopo_accesso"] = _destinazione_sicura(request.args.get("next"))
    return render_template("benvenuto.html",
                           google_configurato=bool(os.environ.get("GOOGLE_CLIENT_ID")))


@app.route("/accedi/google")
def accedi_google():
    if not os.environ.get("GOOGLE_CLIENT_ID") or not os.environ.get("GOOGLE_CLIENT_SECRET"):
        flash("L'accesso con Google non è ancora configurato.", "errore")
        return redirect(url_for("accedi"))
    return google.authorize_redirect(url_for("google_ritorno", _external=True))


@app.route("/accedi/google/ritorno")
def google_ritorno():
    try:
        token = google.authorize_access_token()
        info = token.get("userinfo") or google.userinfo()
    except Exception:
        flash("Accesso non riuscito. Riprova.", "errore")
        return redirect(url_for("accedi"))

    sub = info.get("sub")
    email = (info.get("email") or "").strip().lower()
    if not sub or not email or info.get("email_verified") is False:
        flash("Google non ha fornito un indirizzo email verificato.", "errore")
        return redirect(url_for("accedi"))

    u = Utente.query.filter_by(google_id=sub).first() \
        or Utente.query.filter_by(email=email).first()
    nuovo = u is None
    if nuovo:
        u = Utente(google_id=sub, email=email)
        db.session.add(u)
    u.google_id = u.google_id or sub
    u.nome = _testo(info.get("name"), 200) or u.nome
    u.foto_url = _url_immagine(info.get("picture")) or u.foto_url
    u.ultimo_accesso = adesso()
    db.session.flush()
    if nuovo:
        for i, nome in enumerate(CATEGORIE_BASE):
            db.session.add(Categoria(utente_id=u.id, nome=nome,
                                     colore=PALETTE[i % len(PALETTE)]))
    db.session.commit()

    destinazione = _destinazione_sicura(session.get("dopo_accesso"))
    session.clear()
    session.permanent = True
    session["uid"] = u.id
    token_csrf()
    return redirect(destinazione)


@app.route("/esci", methods=["POST"])
def esci():
    session.clear()
    return redirect(url_for("home"))


# ----------------------------------------------------------------------------
# Biblioteca
# ----------------------------------------------------------------------------
@app.route("/")
def home():
    u = utente_corrente()
    if not u:
        return render_template("benvenuto.html",
                               google_configurato=bool(os.environ.get("GOOGLE_CLIENT_ID")))

    stato = request.args.get("stato", "")
    formato = request.args.get("formato", "")
    categoria_id = _intero(request.args.get("categoria"), 1, 2**31 - 1)
    q = _testo(request.args.get("q"), 100)
    ordine = request.args.get("ordine", "recenti")

    qy = Libro.query.filter_by(utente_id=u.id)
    if stato in STATI_SET:
        qy = qy.filter(Libro.stato == stato)
    if formato in FORMATI_SET:
        qy = qy.filter(Libro.formato == formato)
    if categoria_id:
        qy = qy.filter(Libro.categorie.any(Categoria.id == categoria_id))
    if q:
        modello = "%" + q.replace("%", r"\%").replace("_", r"\_") + "%"
        qy = qy.filter(or_(
            Libro.titolo.ilike(modello, escape="\\"),
            Libro.autore.ilike(modello, escape="\\"),
            Libro.isbn.ilike(modello, escape="\\"),
            Libro.note.ilike(modello, escape="\\"),
        ))

    if ordine == "titolo":
        qy = qy.order_by(func.lower(Libro.titolo))
    elif ordine == "autore":
        qy = qy.order_by(func.lower(func.coalesce(Libro.autore, "")), func.lower(Libro.titolo))
    elif ordine == "voto":
        qy = qy.order_by(Libro.voto.desc().nulls_last(), func.lower(Libro.titolo))
    elif ordine == "lettura":
        qy = qy.order_by(Libro.data_fine.desc().nulls_last(), Libro.creato_il.desc())
    else:
        ordine = "recenti"
        qy = qy.order_by(Libro.creato_il.desc(), Libro.id.desc())

    libri = qy.all()
    conteggi = dict(db.session.query(Libro.stato, func.count(Libro.id))
                    .filter(Libro.utente_id == u.id).group_by(Libro.stato).all())
    categorie = Categoria.query.filter_by(utente_id=u.id).order_by(func.lower(Categoria.nome)).all()

    return render_template(
        "biblioteca.html", libri=libri, categorie=categorie,
        conteggi=conteggi, totale=sum(conteggi.values()),
        filtri={"stato": stato, "formato": formato, "categoria": categoria_id or "",
                "q": q, "ordine": ordine},
    )


def _form_libro(libro):
    u = utente_corrente()
    nuovo = libro is None
    categorie = Categoria.query.filter_by(utente_id=u.id).order_by(func.lower(Categoria.nome)).all()
    errori = []

    if request.method == "POST":
        if nuovo:
            libro = Libro(utente_id=u.id)
        with db.session.no_autoflush:
            errori = _applica_dati(libro, request.form)
        if not errori:
            if nuovo:
                doppione = Libro.query.filter(
                    Libro.utente_id == u.id,
                    func.lower(Libro.titolo) == libro.titolo.lower()).first()
                if doppione:
                    flash("Nota: nella biblioteca c'era già un libro con lo stesso titolo.", "attenzione")
                db.session.add(libro)
            libro.categorie = _categorie_da(
                u, ids=request.form.getlist("categorie"),
                nomi=(request.form.get("nuove_categorie") or "").split(","))
            db.session.commit()
            flash("Mnemosine ricorderà «%s»." % libro.titolo, "ok")
            return redirect(url_for("libro_dettaglio", libro_id=libro.id))
        selezionate = {_intero(v, 1, 2**31 - 1) for v in request.form.getlist("categorie")}
        vista = libro
    elif nuovo:
        stato = request.args.get("stato", "")
        formato = request.args.get("formato", "")
        vista = {
            "id": None,
            "titolo": _testo(request.args.get("titolo"), 300),
            "autore": _testo(request.args.get("autore"), 300),
            "isbn": _testo(request.args.get("isbn"), 20),
            "copertina_url": _url_immagine(request.args.get("copertina_url")),
            "formato": formato if formato in FORMATI_SET else "cartaceo",
            "stato": stato if stato in STATI_SET else "da_leggere",
            "voto": None, "note": "",
            "pagine": _intero(request.args.get("pagine"), 1, 20000),
            "anno": _intero(request.args.get("anno"), -3000, 2100),
            "data_inizio": None, "data_fine": None,
            "google_id": _testo(request.args.get("google_id"), 40),
            "alexandria_id": _testo(request.args.get("alexandria_id"), 40),
        }
        selezionate = set()
    else:
        vista = libro
        selezionate = {c.id for c in libro.categorie}

    return render_template("libro_form.html", libro=vista, categorie=categorie,
                           selezionate=selezionate, errori=errori, nuovo=nuovo)


@app.route("/libro/nuovo", methods=["GET", "POST"])
@login_richiesto
def libro_nuovo():
    return _form_libro(None)


@app.route("/libro/<int:libro_id>")
@login_richiesto
def libro_dettaglio(libro_id):
    return render_template("libro.html", libro=_libro_mio(libro_id))


@app.route("/libro/<int:libro_id>/modifica", methods=["GET", "POST"])
@login_richiesto
def libro_modifica(libro_id):
    return _form_libro(_libro_mio(libro_id))


@app.route("/libro/<int:libro_id>/elimina", methods=["POST"])
@login_richiesto
def libro_elimina(libro_id):
    libro = _libro_mio(libro_id)
    titolo = libro.titolo
    db.session.delete(libro)
    db.session.commit()
    flash("«%s» è stato rimosso dalla biblioteca." % titolo, "ok")
    return redirect(url_for("home"))


@app.route("/api/libro/<int:libro_id>/rapido", methods=["POST"])
@login_richiesto
def api_libro_rapido(libro_id):
    libro = _libro_mio(libro_id)
    dati = request.get_json(silent=True) or {}
    if "stato" in dati:
        if dati["stato"] not in STATI_SET:
            return jsonify(errore="Stato non valido."), 400
        libro.stato = dati["stato"]
        _auto_date(libro)
    if "voto" in dati:
        if dati["voto"] in (None, 0, ""):
            libro.voto = None
        else:
            voto = _intero(dati["voto"], 1, 5)
            if voto is None:
                return jsonify(errore="Voto non valido."), 400
            libro.voto = voto
    db.session.commit()
    return jsonify(libro.to_dict())


# ----------------------------------------------------------------------------
# Categorie
# ----------------------------------------------------------------------------
@app.route("/categorie")
@login_richiesto
def categorie():
    u = utente_corrente()
    righe = (db.session.query(Categoria, func.count(libro_categoria.c.libro_id))
             .outerjoin(libro_categoria, libro_categoria.c.categoria_id == Categoria.id)
             .filter(Categoria.utente_id == u.id)
             .group_by(Categoria.id)
             .order_by(func.lower(Categoria.nome)).all())
    return render_template("categorie.html", righe=righe, palette=PALETTE)


@app.route("/categorie/nuova", methods=["POST"])
@login_richiesto
def categoria_nuova():
    u = utente_corrente()
    nome = _testo(request.form.get("nome"), 60)
    if not nome:
        flash("Dai un nome alla categoria.", "errore")
    elif Categoria.query.filter(Categoria.utente_id == u.id,
                                func.lower(Categoria.nome) == nome.lower()).first():
        flash("Esiste già una categoria con questo nome.", "errore")
    elif Categoria.query.filter_by(utente_id=u.id).count() >= MAX_CATEGORIE:
        flash("Hai raggiunto il numero massimo di categorie.", "errore")
    else:
        db.session.add(Categoria(utente_id=u.id, nome=nome,
                                 colore=_colore(request.form.get("colore"))))
        db.session.commit()
        flash("Categoria «%s» creata." % nome, "ok")
    return redirect(url_for("categorie"))


@app.route("/categorie/<int:categoria_id>/modifica", methods=["POST"])
@login_richiesto
def categoria_modifica(categoria_id):
    u = utente_corrente()
    c = _categoria_mia(categoria_id)
    nome = _testo(request.form.get("nome"), 60)
    if not nome:
        flash("Il nome non può essere vuoto.", "errore")
    elif Categoria.query.filter(Categoria.utente_id == u.id, Categoria.id != c.id,
                                func.lower(Categoria.nome) == nome.lower()).first():
        flash("Esiste già una categoria con questo nome.", "errore")
    else:
        c.nome = nome
        c.colore = _colore(request.form.get("colore"), c.colore)
        db.session.commit()
        flash("Categoria aggiornata.", "ok")
    return redirect(url_for("categorie"))


@app.route("/categorie/<int:categoria_id>/elimina", methods=["POST"])
@login_richiesto
def categoria_elimina(categoria_id):
    c = _categoria_mia(categoria_id)
    nome = c.nome
    db.session.delete(c)
    db.session.commit()
    flash("Categoria «%s» eliminata. I libri restano nella biblioteca." % nome, "ok")
    return redirect(url_for("categorie"))


# ----------------------------------------------------------------------------
# Statistiche
# ----------------------------------------------------------------------------
@app.route("/statistiche")
@login_richiesto
def statistiche():
    u = utente_corrente()
    libri = Libro.query.filter_by(utente_id=u.id).all()
    per_stato = {k: 0 for k, _ in STATI}
    per_formato = {k: 0 for k, _ in FORMATI}
    letti_per_anno = {}
    per_categoria = {}
    voti = []
    pagine_lette = 0
    for l in libri:
        per_stato[l.stato] = per_stato.get(l.stato, 0) + 1
        per_formato[l.formato] = per_formato.get(l.formato, 0) + 1
        if l.voto:
            voti.append(l.voto)
        if l.stato == "letto":
            riferimento = l.data_fine or l.data_inizio
            anno = riferimento.year if riferimento else 0
            letti_per_anno[anno] = letti_per_anno.get(anno, 0) + 1
            pagine_lette += l.pagine or 0
            for c in l.categorie:
                per_categoria[c.nome] = per_categoria.get(c.nome, 0) + 1
    return render_template(
        "statistiche.html",
        totale=len(libri),
        per_stato=[(k, e, per_stato.get(k, 0)) for k, e in STATI],
        per_formato=[(k, e, per_formato.get(k, 0)) for k, e in FORMATI],
        letti_per_anno=sorted(letti_per_anno.items(), key=lambda x: (x[0] == 0, -x[0])),
        per_categoria=sorted(per_categoria.items(), key=lambda x: (-x[1], x[0].lower())),
        media_voto=round(sum(voti) / len(voti), 2) if voti else None,
        distribuzione_voti=[(v, voti.count(v)) for v in range(5, 0, -1)],
        pagine_lette=pagine_lette,
        letti=per_stato.get("letto", 0),
    )


# ----------------------------------------------------------------------------
# Impostazioni, esportazione, importazione, eliminazione account
# ----------------------------------------------------------------------------
@app.route("/impostazioni")
@login_richiesto
def impostazioni():
    return render_template("impostazioni.html")


@app.route("/impostazioni/alexandria", methods=["POST"])
@login_richiesto
def impostazioni_alexandria():
    u = utente_corrente()
    u.alexandria_attivo = bool(ALEXANDRIA_SITE_URL) and request.form.get("attivo") == "1"
    db.session.commit()
    flash("Collegamento con Alexandria %s." % ("attivato" if u.alexandria_attivo else "disattivato"), "ok")
    return redirect(url_for("impostazioni"))


@app.route("/esporta.json")
@login_richiesto
def esporta():
    u = utente_corrente()
    categorie_u = Categoria.query.filter_by(utente_id=u.id).order_by(Categoria.nome).all()
    libri = Libro.query.filter_by(utente_id=u.id).order_by(Libro.id).all()
    dati = {
        "app": "mnemosine",
        "versione": 1,
        "esportato_il": adesso().isoformat() + "Z",
        "categorie": [{"nome": c.nome, "colore": c.colore} for c in categorie_u],
        "libri": [l.to_dict() for l in libri],
    }
    corpo = json.dumps(dati, ensure_ascii=False, indent=2)
    nome_file = "mnemosine-%s.json" % date.today().isoformat()
    return Response(corpo, mimetype="application/json",
                    headers={"Content-Disposition": 'attachment; filename="%s"' % nome_file})


@app.route("/importa", methods=["POST"])
@login_richiesto
def importa():
    u = utente_corrente()
    file = request.files.get("file")
    try:
        dati = json.loads(file.read().decode("utf-8")) if file else None
    except (ValueError, UnicodeDecodeError):
        dati = None
    if not isinstance(dati, dict) or dati.get("app") != "mnemosine" \
            or not isinstance(dati.get("libri"), list):
        flash("Il file non è un'esportazione di Mnemosine.", "errore")
        return redirect(url_for("impostazioni"))

    esistenti = {c.nome.lower() for c in Categoria.query.filter_by(utente_id=u.id).all()}
    for c in dati.get("categorie") or []:
        if not isinstance(c, dict):
            continue
        nome = _testo(c.get("nome"), 60)
        if nome and nome.lower() not in esistenti and len(esistenti) < MAX_CATEGORIE:
            db.session.add(Categoria(utente_id=u.id, nome=nome, colore=_colore(c.get("colore"))))
            esistenti.add(nome.lower())
    db.session.flush()

    gia = {((l.titolo or "").lower(), (l.autore or "").lower())
           for l in Libro.query.filter_by(utente_id=u.id).all()}
    aggiunti = saltati = 0
    for d in dati["libri"][:MAX_LIBRI_IMPORT]:
        if not isinstance(d, dict):
            saltati += 1
            continue
        libro = Libro(utente_id=u.id)
        with db.session.no_autoflush:
            errori = _applica_dati(libro, d)
        chiave = ((libro.titolo or "").lower(), (libro.autore or "").lower())
        if errori or chiave in gia:
            saltati += 1
            continue
        gia.add(chiave)
        nomi = d.get("categorie") if isinstance(d.get("categorie"), list) else []
        libro.categorie = _categorie_da(u, nomi=nomi)
        db.session.add(libro)
        aggiunti += 1
    db.session.commit()
    flash("Importazione completata: %d libri aggiunti, %d già presenti o non validi." % (aggiunti, saltati), "ok")
    return redirect(url_for("impostazioni"))


@app.route("/account/elimina", methods=["POST"])
@login_richiesto
def account_elimina():
    if request.form.get("conferma", "").strip().upper() != "ELIMINA":
        flash("Per eliminare l'account scrivi ELIMINA nel campo di conferma.", "errore")
        return redirect(url_for("impostazioni"))
    db.session.delete(utente_corrente())
    db.session.commit()
    session.clear()
    return redirect(url_for("home"))


# ----------------------------------------------------------------------------
# Ricerca libri (Google Books, con ripiego su Open Library)
# ----------------------------------------------------------------------------
GOOGLE_BOOKS_URL = "https://www.googleapis.com/books/v1/volumes"
OPEN_LIBRARY_URL = "https://openlibrary.org/search.json"
_CACHE_RICERCHE = {}
_CACHE_SECONDI = 600
_CACHE_MAX = 300


def _isbn_da_query(q):
    cifre = re.sub(r"[\s-]", "", q)
    if len(cifre) in (10, 13) and re.fullmatch(r"[0-9]{9}[0-9Xx]|[0-9]{13}", cifre):
        return cifre
    return None


def _cerca_google(q, isbn, n=8):
    params = {
        "q": ("isbn:" + isbn) if isbn else q,
        "maxResults": n,
        "printType": "books",
        "fields": "items(id,volumeInfo(title,subtitle,authors,industryIdentifiers,"
                  "imageLinks,pageCount,publishedDate))",
    }
    chiave = os.environ.get("GOOGLE_BOOKS_API_KEY")
    if chiave:
        params["key"] = chiave
    risposta = None
    for tentativo in range(2):
        risposta = requests.get(GOOGLE_BOOKS_URL, params=params, timeout=8)
        if risposta.status_code == 429 and tentativo == 0:
            time.sleep(1.2)
            continue
        break
    risposta.raise_for_status()
    risultati = []
    for item in risposta.json().get("items", []):
        v = item.get("volumeInfo", {})
        titolo = v.get("title") or ""
        if v.get("subtitle"):
            titolo += ": " + v["subtitle"]
        codici = {i.get("type"): i.get("identifier") for i in v.get("industryIdentifiers", [])}
        copertina = (v.get("imageLinks") or {}).get("thumbnail") or ""
        copertina = _url_immagine(copertina.replace("&edge=curl", ""))
        anno = _intero((v.get("publishedDate") or "")[:4], -3000, 2100)
        if titolo:
            risultati.append({
                "google_id": item.get("id"),
                "titolo": titolo,
                "autore": ", ".join(v.get("authors") or []),
                "isbn": codici.get("ISBN_13") or codici.get("ISBN_10") or "",
                "copertina_url": copertina,
                "pagine": v.get("pageCount") or None,
                "anno": anno,
            })
    return risultati


def _cerca_open_library(q, isbn, n=8):
    params = {
        "limit": n,
        "fields": "key,title,author_name,isbn,cover_i,number_of_pages_median,first_publish_year",
    }
    if isbn:
        params["isbn"] = isbn
    else:
        params["q"] = q
    risposta = requests.get(OPEN_LIBRARY_URL, params=params, timeout=8)
    risposta.raise_for_status()
    risultati = []
    for d in risposta.json().get("docs", []):
        if not d.get("title"):
            continue
        isbn13 = next((i for i in d.get("isbn", []) if len(i) == 13), "")
        copertina = ("https://covers.openlibrary.org/b/id/%s-M.jpg" % d["cover_i"]) \
            if d.get("cover_i") else ""
        risultati.append({
            "google_id": "",
            "titolo": d["title"],
            "autore": ", ".join(d.get("author_name") or []),
            "isbn": isbn13 or (d.get("isbn") or [""])[0],
            "copertina_url": copertina,
            "pagine": d.get("number_of_pages_median"),
            "anno": d.get("first_publish_year"),
        })
    return risultati


@app.route("/api/cerca-libri")
@login_richiesto
def api_cerca_libri():
    q = _testo(request.args.get("q"), 120)
    if len(q) < 2:
        return jsonify(risultati=[], fonte=None)
    isbn = _isbn_da_query(q)
    chiave_cache = (isbn or q.lower())
    adesso_t = time.time()
    in_cache = _CACHE_RICERCHE.get(chiave_cache)
    if in_cache and adesso_t - in_cache[0] < _CACHE_SECONDI:
        return jsonify(risultati=in_cache[1], fonte=in_cache[2])

    risultati, fonte = [], None
    try:
        risultati, fonte = _cerca_google(q, isbn), "google"
    except requests.RequestException:
        risultati = []
    if not risultati:
        try:
            risultati, fonte = _cerca_open_library(q, isbn), "openlibrary"
        except requests.RequestException:
            if fonte is None:
                return jsonify(errore="Ricerca momentaneamente non disponibile."), 502

    if len(_CACHE_RICERCHE) >= _CACHE_MAX:
        _CACHE_RICERCHE.clear()
    _CACHE_RICERCHE[chiave_cache] = (adesso_t, risultati, fonte)
    return jsonify(risultati=risultati, fonte=fonte)


# ----------------------------------------------------------------------------
# PWA, Play Store e pagine pubbliche
# ----------------------------------------------------------------------------
@app.route("/manifest.webmanifest")
def manifest():
    dati = {
        "id": "/",
        "name": "Mnemosine",
        "short_name": "Mnemosine",
        "description": "La tua biblioteca immateriale: libri letti, da leggere e desiderati.",
        "lang": "it",
        "start_url": "/",
        "scope": "/",
        "display": "standalone",
        "orientation": "portrait",
        "background_color": TEMA["sfondo"],
        "theme_color": TEMA["testata"],
        "categories": ["books", "education", "lifestyle"],
        "icons": [
            {"src": "/static/icons/icon-192.png", "sizes": "192x192",
             "type": "image/png", "purpose": "any"},
            {"src": "/static/icons/icon-512.png", "sizes": "512x512",
             "type": "image/png", "purpose": "any"},
            {"src": "/static/icons/maskable-512.png", "sizes": "512x512",
             "type": "image/png", "purpose": "maskable"},
        ],
        "shortcuts": [
            {"name": "Aggiungi un libro", "url": "/libro/nuovo",
             "icons": [{"src": "/static/icons/icon-192.png", "sizes": "192x192"}]},
            {"name": "Da leggere", "url": "/?stato=da_leggere",
             "icons": [{"src": "/static/icons/icon-192.png", "sizes": "192x192"}]},
        ],
    }
    return Response(json.dumps(dati, ensure_ascii=False),
                    mimetype="application/manifest+json")


@app.route("/sw.js")
def service_worker():
    risposta = send_from_directory(app.static_folder, "sw.js",
                                   mimetype="application/javascript")
    risposta.headers["Cache-Control"] = "no-cache"
    risposta.headers["Service-Worker-Allowed"] = "/"
    return risposta


@app.route("/.well-known/assetlinks.json")
def assetlinks():
    pacchetto = os.environ.get("ANDROID_PACKAGE_NAME", "").strip()
    impronte = [x.strip() for x in
                os.environ.get("ANDROID_SHA256_FINGERPRINTS", "").split(",") if x.strip()]
    dati = []
    if pacchetto and impronte:
        dati.append({
            "relation": ["delegate_permission/common.handle_all_urls"],
            "target": {"namespace": "android_app", "package_name": pacchetto,
                       "sha256_cert_fingerprints": impronte},
        })
    return jsonify(dati)


@app.route("/robots.txt")
def robots():
    return Response("User-agent: *\nAllow: /\nDisallow: /api/\n", mimetype="text/plain")


@app.route("/privacy")
def privacy():
    return render_template("privacy.html")


@app.route("/termini")
def termini():
    return render_template("termini.html")


@app.route("/salute")
def salute():
    return jsonify(stato="Mnemosine è desta")


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", "5000")),
            debug=os.environ.get("FLASK_DEBUG") == "1")

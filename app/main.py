"""MinouMignon : galerie de GIFs de chats, à noter.

Stockage : conteneur Blob (fichiers GIF) et Table Storage (fiches et notes).
Authentification Azure : identité managée (aucun secret dans le code).
"""
import logging
import os
import re
import uuid
from datetime import datetime, timezone

from azure.core.exceptions import ResourceNotFoundError
from azure.data.tables import TableServiceClient, UpdateMode
from azure.identity import DefaultAzureCredential
from azure.storage.blob import BlobServiceClient, ContentSettings
from flask import Flask, Response, abort, jsonify, request, send_from_directory
from werkzeug.middleware.proxy_fix import ProxyFix

logger = logging.getLogger(__name__)

# Application Insights : activé seulement si la chaîne de connexion existe
if os.getenv("APPLICATIONINSIGHTS_CONNECTION_STRING"):
    try:
        from azure.monitor.opentelemetry import configure_azure_monitor

        configure_azure_monitor()
    except Exception as error:  # le site doit démarrer même sans supervision
        logger.warning("Application Insights non activé : %s", error)

MAX_GIF_BYTES = 5 * 1024 * 1024
CATEGORIES = {"droles", "dodo", "mignons"}
ID_PATTERN = re.compile(r"^[0-9a-f]{32}$")
PARTITION = "gif"

app = Flask(__name__, static_folder="static")
app.wsgi_app = ProxyFix(app.wsgi_app, x_proto=1)
app.config["MAX_CONTENT_LENGTH"] = MAX_GIF_BYTES + 64 * 1024

_cache = {}


def _credential():
    if "credential" not in _cache:
        _cache["credential"] = DefaultAzureCredential()
    return _cache["credential"]


def blob_container():
    if "container" not in _cache:
        account = os.environ["STORAGE_ACCOUNT_NAME"]
        service = BlobServiceClient(
            f"https://{account}.blob.core.windows.net", credential=_credential()
        )
        name = os.environ.get("GIFS_CONTAINER_NAME", "gifs")
        _cache["container"] = service.get_container_client(name)
    return _cache["container"]


def table_client(name):
    if "tables" not in _cache:
        account = os.environ["STORAGE_ACCOUNT_NAME"]
        _cache["tables"] = TableServiceClient(
            endpoint=f"https://{account}.table.core.windows.net",
            credential=_credential(),
        )
    return _cache["tables"].get_table_client(name)


def to_public(entity):
    count = int(entity.get("rating_count", 0))
    total = int(entity.get("rating_sum", 0))
    return {
        "id": entity["RowKey"],
        "title": entity.get("title", ""),
        "category": entity.get("category", "mignons"),
        "created": entity.get("created", ""),
        "rating": round(total / count, 1) if count else 0,
        "votes": count,
        "url": f"/media/{entity['RowKey']}",
    }


@app.get("/")
def index():
    return send_from_directory(app.static_folder, "index.html")


@app.get("/health")
def health():
    return jsonify(status="ok")


@app.errorhandler(413)
def too_large(_error):
    return jsonify(error="Ce GIF dépasse la limite de 5 Mo."), 413


@app.get("/api/gifs")
def list_gifs():
    entities = table_client("gifs").query_entities(f"PartitionKey eq '{PARTITION}'")
    return jsonify([to_public(entity) for entity in entities])


@app.post("/api/gifs")
def upload_gif():
    title = request.form.get("title", "").strip()
    category = request.form.get("category", "mignons")
    file = request.files.get("gif")

    if not title or len(title) > 60:
        return jsonify(error="Le nom doit faire entre 1 et 60 caractères."), 400
    if category not in CATEGORIES:
        return jsonify(error="Catégorie inconnue."), 400
    if file is None or not file.filename.lower().endswith(".gif"):
        return jsonify(error="Choisis un fichier au format GIF."), 400

    data = file.read(MAX_GIF_BYTES + 1)
    if len(data) > MAX_GIF_BYTES:
        return jsonify(error="Ce GIF dépasse la limite de 5 Mo."), 400
    if not data.startswith((b"GIF87a", b"GIF89a")):
        return jsonify(error="Ce fichier n’est pas un vrai GIF."), 400

    gif_id = uuid.uuid4().hex
    blob_container().upload_blob(
        name=f"{gif_id}.gif",
        data=data,
        content_settings=ContentSettings(content_type="image/gif"),
    )
    entity = {
        "PartitionKey": PARTITION,
        "RowKey": gif_id,
        "title": title,
        "category": category,
        "created": datetime.now(timezone.utc).isoformat(),
        "rating_sum": 0,
        "rating_count": 0,
    }
    table_client("gifs").create_entity(entity)
    return jsonify(to_public(entity)), 201


@app.get("/media/<gif_id>")
def media(gif_id):
    if not ID_PATTERN.match(gif_id):
        abort(404)
    try:
        stream = blob_container().download_blob(f"{gif_id}.gif")
    except ResourceNotFoundError:
        abort(404)
    return Response(
        stream.chunks(),
        mimetype="image/gif",
        headers={"Cache-Control": "public, max-age=86400"},
    )


@app.post("/api/gifs/<gif_id>/rate")
def rate_gif(gif_id):
    if not ID_PATTERN.match(gif_id):
        abort(404)
    rating = (request.get_json(silent=True) or {}).get("rating")
    if not isinstance(rating, int) or isinstance(rating, bool) or not 1 <= rating <= 5:
        return jsonify(error="La note doit être comprise entre 1 et 5."), 400

    cookie_name = f"rated_{gif_id}"
    if request.cookies.get(cookie_name):
        return jsonify(error="Tu as déjà noté ce minou !"), 409

    gifs = table_client("gifs")
    try:
        entity = gifs.get_entity(PARTITION, gif_id)
    except ResourceNotFoundError:
        abort(404)

    entity["rating_sum"] = int(entity.get("rating_sum", 0)) + rating
    entity["rating_count"] = int(entity.get("rating_count", 0)) + 1
    gifs.update_entity(entity, mode=UpdateMode.MERGE)
    table_client("ratings").create_entity(
        {"PartitionKey": gif_id, "RowKey": uuid.uuid4().hex, "rating": rating}
    )

    response = jsonify(to_public(entity))
    response.set_cookie(
        cookie_name,
        str(rating),
        max_age=365 * 24 * 3600,
        httponly=True,
        samesite="Lax",
        secure=request.is_secure,
    )
    return response

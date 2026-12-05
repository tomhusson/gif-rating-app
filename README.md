# MinouMignon - application

Galerie de GIFs de chats : on ajoute un GIF (5 Mo max, .gif uniquement), on le note de 1 à 5, on filtre et on trie.

- Backend : Python 3.11, Flask, gunicorn
- Stockage : Azure Blob (fichiers) et Azure Table Storage (fiches, notes)
- Authentification Azure : identité managée (aucun secret dans le code)
- Infrastructure : dépôt `gif-rating-infra`

## Variables d'environnement

| Variable | Rôle |
|---|---|
| `STORAGE_ACCOUNT_NAME` | Compte de stockage des GIFs |
| `GIFS_CONTAINER_NAME` | Conteneur Blob (défaut : `gifs`) |
| `APPLICATIONINSIGHTS_CONNECTION_STRING` | Active Application Insights (facultatif) |

## Tests

    pip install -r requirements-dev.txt
    python -m pytest

Les tests n'ont pas besoin d'Azure : le stockage est simulé.

## Image Docker

    docker build -t gif-rating .

Le conteneur écoute sur le port 80. L'image est publiée dans Azure Container Registry.

## Routes

| Route | Rôle |
|---|---|
| `GET /` | Page du site |
| `GET /health` | Santé de l'application |
| `GET /api/gifs` | Liste des GIFs |
| `POST /api/gifs` | Ajout d'un GIF (formulaire : title, category, gif) |
| `GET /media/<id>` | Image d'un GIF |
| `POST /api/gifs/<id>/rate` | Note de 1 à 5 (un vote par GIF et par navigateur) |

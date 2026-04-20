"""
gdrive_helper.py — Google Drive helper with auto token refresh.
"""
import json
import os

from google.oauth2.credentials import Credentials
from google.auth.transport.requests import Request
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

TOKEN_PATH = '/root/.openclaw/workspace/google-token.json'

MIMETYPE_MAP = {
    '.jpg':  'image/jpeg',
    '.jpeg': 'image/jpeg',
    '.png':  'image/png',
    '.mp4':  'video/mp4',
    '.md':   'text/markdown',
    '.txt':  'text/plain',
}


def get_drive_service():
    with open(TOKEN_PATH) as f:
        token_data = json.load(f)

    creds = Credentials(
        token=token_data['token'],
        refresh_token=token_data['refresh_token'],
        token_uri=token_data['token_uri'],
        client_id=token_data['client_id'],
        client_secret=token_data['client_secret'],
        scopes=token_data['scopes'],
    )

    # Auto-refresh if expired
    if creds.expired and creds.refresh_token:
        creds.refresh(Request())
        token_data['token'] = creds.token
        with open(TOKEN_PATH, 'w') as f:
            json.dump(token_data, f, indent=2)

    return build('drive', 'v3', credentials=creds)


def find_folder(service, name, parent_id=None):
    """Return folder_id if folder exists, else None."""
    q = f"name='{name}' and mimeType='application/vnd.google-apps.folder' and trashed=false"
    if parent_id:
        q += f" and '{parent_id}' in parents"
    results = service.files().list(q=q, fields='files(id, name)').execute()
    files = results.get('files', [])
    return files[0]['id'] if files else None


def create_folder(service, name, parent_id):
    """Create a folder and return its id."""
    metadata = {
        'name': name,
        'mimeType': 'application/vnd.google-apps.folder',
        'parents': [parent_id],
    }
    folder = service.files().create(body=metadata, fields='id').execute()
    return folder['id']


def get_or_create_folder(service, name, parent_id):
    """Find or create folder, return folder_id."""
    fid = find_folder(service, name, parent_id)
    if fid:
        return fid
    return create_folder(service, name, parent_id)


def upload_file(service, local_path, filename, parent_id, mimetype=None):
    """Upload a local file to Drive, return file_id."""
    if mimetype is None:
        ext = os.path.splitext(filename)[1].lower()
        mimetype = MIMETYPE_MAP.get(ext, 'application/octet-stream')

    metadata = {'name': filename, 'parents': [parent_id]}
    media = MediaFileUpload(local_path, mimetype=mimetype, resumable=False)
    f = service.files().create(body=metadata, media_body=media, fields='id, name').execute()
    return f['id']

"""Google Drive access for an app-owned folder with the drive.file scope."""

from pathlib import Path
from tempfile import NamedTemporaryFile

from google.auth.exceptions import GoogleAuthError
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from googleapiclient.http import MediaFileUpload, MediaIoBaseDownload
from oauthlib.oauth2 import OAuth2Error


SCOPES = ["https://www.googleapis.com/auth/drive.file"]
FOLDER_MIME = "application/vnd.google-apps.folder"
VIDEO_FIELDS = "id,size,md5Checksum,mimeType,trashed"


class DriveError(RuntimeError):
    pass


def connect_drive(private_dir):
    client = private_dir / "google_client.json"
    token = private_dir / "google_token.json"
    credentials = None
    try:
        if token.is_file():
            credentials = Credentials.from_authorized_user_file(str(token), SCOPES)
        if credentials and credentials.expired and credentials.refresh_token:
            credentials.refresh(Request())
        if not credentials or not credentials.valid:
            if not client.is_file():
                raise DriveError("Add Desktop OAuth credentials at data/private/google_client.json first.")
            flow = InstalledAppFlow.from_client_secrets_file(str(client), SCOPES)
            credentials = flow.run_local_server(
                host="127.0.0.1", port=0, authorization_prompt_message=None,
                success_message="ReelMind is connected. You can close this tab.",
                timeout_seconds=180,
            )
    except (ValueError, AttributeError, OAuth2Error, GoogleAuthError) as exc:
        raise DriveError("Google sign-in failed. Check the OAuth setup or move the saved token aside to sign in again.") from exc

    temporary = NamedTemporaryFile(mode="w", encoding="utf-8", dir=private_dir, delete=False)
    try:
        with temporary:
            temporary.write(credentials.to_json())
        Path(temporary.name).replace(token)
    finally:
        Path(temporary.name).unlink(missing_ok=True)

    service = build("drive", "v3", credentials=credentials, cache_discovery=False)
    return DriveArchive(service.files())


class DriveArchive:
    def __init__(self, files):
        self.files = files

    def folder(self):
        response = self.files.list(
            q=f"trashed = false and mimeType = '{FOLDER_MIME}' "
              "and appProperties has { key='reelmind' and value='archive' }",
            fields="files(id),nextPageToken", spaces="drive", orderBy="createdTime", pageSize=100,
        ).execute(num_retries=2)
        if response.get("files"):
            return response["files"][0]["id"]
        return self.files.create(
            body={"name": "ReelMind Archive", "mimeType": FOLDER_MIME, "appProperties": {"reelmind": "archive"}},
            fields="id",
        ).execute()["id"]

    def reserve_id(self):
        return self.files.generateIds(count=1, space="drive").execute(num_retries=2)["ids"][0]

    def metadata(self, file_id):
        try:
            return self.files.get(fileId=file_id, fields=VIDEO_FIELDS).execute(num_retries=2)
        except HttpError as exc:
            if exc.resp.status == 404:
                return None
            raise

    def upload(self, file_id, shortcode, path):
        media = MediaFileUpload(str(path), mimetype="video/mp4", resumable=True, chunksize=4 * 1024 * 1024)
        try:
            request = self.files.create(
                body={
                    "id": file_id, "name": f"{shortcode}.mp4", "mimeType": "video/mp4",
                    "parents": [self.folder()], "appProperties": {"shortcode": shortcode},
                },
                media_body=media, fields=VIDEO_FIELDS,
            )
            response = None
            while response is None:
                _, response = request.next_chunk(num_retries=2)
            return response
        except HttpError as exc:
            if exc.resp.status == 409:
                existing = self.metadata(file_id)
                if existing is not None:
                    return existing
            raise
        finally:
            media.stream().close()

    def download(self, file_id, path):
        with path.open("wb") as target:
            downloader = MediaIoBaseDownload(target, self.files.get_media(fileId=file_id), chunksize=4 * 1024 * 1024)
            done = False
            while not done:
                _, done = downloader.next_chunk(num_retries=2)

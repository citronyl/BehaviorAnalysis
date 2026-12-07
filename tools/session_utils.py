import os
import io
import pandas as pd
import gspread
from googleapiclient.discovery import build
from googleapiclient.http import MediaIoBaseDownload

# might want to hide later, but not high priority right now
# can use colab secrets in the future
SHARED_DRIVE_ID = "shared_drive_id" 

def _find_folder_id(drive_service, folder_name, parent_id=None):
    """Finds a folder's ID by name inside a Shared Drive (or specific parent folder)."""
    safe_name = folder_name.replace("'", "\\'")
    query = (
        f"name = '{safe_name}' and "
        f"mimeType = 'application/vnd.google-apps.folder' and "
        f"trashed = false"
    )
    if parent_id:
        query += f" and '{parent_id}' in parents"

    results = drive_service.files().list(
        q=query,
        corpora='drive',
        driveId=SHARED_DRIVE_ID,
        includeItemsFromAllDrives=True,
        supportsAllDrives=True,
        fields="files(id, name)"
    ).execute()

    files = results.get('files', [])
    if not files:
        raise FileNotFoundError(f"Folder '{folder_name}' not found in Shared Drive.")
    return files[0]['id']

def _download_folder_recursive(drive_service, folder_id, local_dir):
    """Recursively downloads all standard files inside a folder to local disk."""
    os.makedirs(local_dir, exist_ok=True)
    page_token = None # or use SHARED_DRIVE_ID directly

    # this skips drive shortcuts but we don't have those in our drive yet so that's a later problem
    while True:
        results = drive_service.files().list(
            q=f"'{folder_id}' in parents and trashed = false",
            corpora='drive',
            driveId=SHARED_DRIVE_ID,
            includeItemsFromAllDrives=True,
            supportsAllDrives=True,
            pageSize=1000,
            fields="nextPageToken, files(id, name, mimeType)",
            pageToken=page_token
        ).execute()

        for item in results.get('files', []):
            item_path = os.path.join(local_dir, item['name'])
            mime_type = item['mimeType']

            if mime_type == 'application/vnd.google-apps.folder':
                _download_folder_recursive(drive_service, item['id'], item_path)
            elif mime_type.startswith('application/vnd.google-apps.'):
                print(f"Skipping native Workspace file: {item['name']}")
            elif os.path.exists(item_path):
                print(f"Already exists, skipping: {item_path}")
            else:
                print(f"Downloading: {item_path}")
                request = drive_service.files().get_media(
                    fileId=item['id'], supportsAllDrives=True
                )
                with io.FileIO(item_path, 'wb') as fh:
                    downloader = MediaIoBaseDownload(fh, request)
                    done = False
                    while not done:
                        _, done = downloader.next_chunk()

        page_token = results.get('nextPageToken')
        if not page_token:
            break


def download_labeled_folder(creds, folder_name, local_dest='/content/data'):
    """Finds a named folder in a Shared Drive and downloads its contents locally."""
    drive_service = build('drive', 'v3', credentials=creds)
    folder_id = _find_folder_id(drive_service, folder_name)
    target_dir = os.path.join(local_dest, folder_name)
    _download_folder_recursive(drive_service,  folder_id, target_dir)
    return target_dir


def load_shared_drive_sheet(creds, folder_name, sheet_name, worksheet_name=None):
    """Finds a Google Sheet inside a specific Shared Drive folder and returns a DataFrame."""
    drive_service = build('drive', 'v3', credentials=creds)
    folder_id = _find_folder_id(drive_service, folder_name)

    # Locate the exact Google Sheet inside that specific folder
    query = (
        f"name = '{sheet_name}' and "
        f"'{folder_id}' in parents and "
        f"mimeType = 'application/vnd.google-apps.spreadsheet' and "
        f"trashed = false"
    )
    results = drive_service.files().list(
        q=query,
        corpora='drive',
        driveId=SHARED_DRIVE_ID,
        includeItemsFromAllDrives=True,
        supportsAllDrives=True,
        fields="files(id, name)"
    ).execute()

    files = results.get('files', [])
    if not files:
        raise FileNotFoundError(f"Sheet '{sheet_name}' not found in folder '{folder_name}'.")

    # Open by file ID via gspread so it never collides with sheets of the same name elsewhere
    gc = gspread.authorize(creds)
    spreadsheet = gc.open_by_key(files[0]['id'])
    worksheet = spreadsheet.worksheet(worksheet_name) if worksheet_name else spreadsheet.sheet1

    return pd.DataFrame(worksheet.get_all_records())
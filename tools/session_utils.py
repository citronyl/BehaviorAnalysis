import os
import pandas as pd
import gspread
from tqdm.auto import tqdm
from googleapiclient.discovery import build
from concurrent.futures import ThreadPoolExecutor, as_completed
from google.auth.transport.requests import AuthorizedSession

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

def _collect_files_recursive(drive_service, folder_id, local_dir, file_list):
    """Recursively collects (file_id, local_path) tuples without downloading yet."""
    os.makedirs(local_dir, exist_ok=True)
    page_token = None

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
                _collect_files_recursive(drive_service, item['id'], item_path, file_list)
            elif mime_type.startswith('application/vnd.google-apps.'):
                continue
            elif not os.path.exists(item_path):
                file_list.append((item['id'], item_path))

        page_token = results.get('nextPageToken')
        if not page_token:
            break


def _download_single_file(session, file_id, item_path):
    """Downloads a single file using a thread-safe AuthorizedSession."""
    url = f"https://www.googleapis.com/drive/v3/files/{file_id}?alt=media&supportsAllDrives=True"
    resp = session.get(url)
    resp.raise_for_status()
    with open(item_path, 'wb') as f:
        f.write(resp.content)


def download_labeled_folder(creds, folder_name, local_dest='/content/data', max_workers=10):
    """Finds a named folder in a Shared Drive and downloads its contents in parallel."""
    drive_service = build('drive', 'v3', credentials=creds)
    folder_id = _find_folder_id(drive_service, folder_name)
    target_dir = os.path.join(local_dest, folder_name)

    files_to_download = []
    _collect_files_recursive(drive_service, folder_id, target_dir, files_to_download)
    print(f"Found {len(files_to_download)} new files to download...")

    if not files_to_download:
        return target_dir

    session = AuthorizedSession(creds)
    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        futures = [
            executor.submit(_download_single_file, session, fid, path)
            for fid, path in files_to_download
        ]
        for future in tqdm(as_completed(futures), total=len(futures), 
                           desc=f"Downloading {folder_name}", unit="file"):
            future.result()

    print(f"Finished downloading to {target_dir}")
    return target_dir


def load_shared_drive_sheet(creds, folder_name, sheet_name, worksheet_name=None):
    """Finds a Google Sheet inside a specific Shared Drive folder and returns a DataFrame."""
    drive_service = build('drive', 'v3', credentials=creds)
    folder_id = _find_folder_id(drive_service, folder_name)
    safe_name = sheet_name.replace("'", "\\'")
    # Locate the exact Google Sheet inside that specific folder
    query = (
        f"name = '{safe_name}' and "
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

    print(f"Sheet {sheet_name} successfully loaded.")
    return pd.DataFrame(worksheet.get_all_records())
"""Import licensed CFTC CSV/XLSX exports using the same validation/versioning path."""
from pathlib import Path
import hashlib
import zipfile
from io import BytesIO

import pandas as pd

from .connectors import CFTCConnector
from .service import collect

SUPPORTED_IMPORT_SUFFIXES = {'.csv', '.txt', '.xls', '.xlsx'}
MAX_IMPORT_BYTES = 100 * 1024 * 1024


def safe_archive_members(path):
    """Return safe supported members without extracting an archive."""
    path = Path(path)
    if path.stat().st_size > MAX_IMPORT_BYTES:
        raise ValueError('Import file exceeds configured size limit')
    with zipfile.ZipFile(path) as archive:
        for member in archive.infolist():
            if member.is_dir() or Path(member.filename).name != member.filename:
                raise ValueError('Unsafe ZIP member path')
            if member.file_size > MAX_IMPORT_BYTES:
                raise ValueError('ZIP member exceeds configured size limit')
            if Path(member.filename).suffix.lower() not in SUPPORTED_IMPORT_SUFFIXES:
                raise ValueError('ZIP contains unsupported file type')
        return [member.filename for member in archive.infolist() if not member.is_dir()]


def read_import_preview(path, *, rows=20):
    """Read a bounded preview; ZIPs are inspected and extracted to a temp dir."""
    path = Path(path)
    if path.stat().st_size > MAX_IMPORT_BYTES:
        raise ValueError('Import file exceeds configured size limit')
    suffix = path.suffix.lower()
    if suffix == '.zip':
        names = safe_archive_members(path)
        if not names:
            raise ValueError('ZIP contains no supported data files')
        with zipfile.ZipFile(path) as archive:
            payload = archive.read(names[0])
        suffix = Path(names[0]).suffix.lower()
        if suffix in {'.csv', '.txt'}:
            return pd.read_csv(BytesIO(payload), dtype=str, keep_default_na=False, nrows=rows)
        return pd.read_excel(BytesIO(payload), dtype=str, keep_default_na=False, nrows=rows,
                             engine='openpyxl' if suffix == '.xlsx' else 'xlrd')
    if suffix in {'.csv', '.txt'}:
        return pd.read_csv(path, dtype=str, keep_default_na=False, nrows=rows)
    if suffix in {'.xls', '.xlsx'}:
        return pd.read_excel(path, dtype=str, keep_default_na=False, nrows=rows,
                             engine='openpyxl' if suffix == '.xlsx' else 'xlrd')
    raise ValueError('Expected CSV, TXT, XLS, XLSX or ZIP')


class CFTCFileConnector(CFTCConnector):
    def __init__(self, path, dataset):
        super().__init__(dataset)
        self.path = Path(path)

    def input_metadata(self):
        with self.path.open('rb') as handle:
            checksum = hashlib.file_digest(handle, 'sha256').hexdigest()
        return {'transport': 'file', 'filename': self.path.name, 'sha256': checksum}

    def fetch_historical(self, *, since=None, limit=100):
        if limit <= 0:
            raise ValueError('limit must be positive')
        if self.path.suffix.lower() in ('.csv', '.txt'):
            frame = pd.read_csv(self.path, dtype=str, keep_default_na=False, nrows=limit)
        elif self.path.suffix.lower() in ('.xlsx', '.xls'):
            frame = pd.read_excel(self.path, dtype=str, keep_default_na=False,
                                  engine='openpyxl' if self.path.suffix.lower() == '.xlsx' else 'xlrd')
            frame = frame.head(limit)
        else:
            raise ValueError('Expected CFTC CSV, comma-delimited TXT, XLS or XLSX export')
        # Official export display headers map to Socrata API column identifiers.
        frame.columns = [str(column).strip().lower().replace('-', '_') for column in frame.columns]
        if frame.columns.duplicated().any():
            raise ValueError('Duplicate normalized columns')
        records = frame.to_dict(orient='records')
        if since:
            raise ValueError('File imports do not support date filtering; prepare the input explicitly')
        return records


def import_file(path, dataset, *, limit=100):
    # Source remains the official dataset, so identical API/file payloads deduplicate.
    # File origin is retained in the import job, not added to row checksums.
    return collect(dataset, limit=limit, connector=CFTCFileConnector(path, dataset))

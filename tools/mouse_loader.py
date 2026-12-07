import os
import re
import pandas as pd

_SESSION_RE = re.compile(
    r'^(?P<mouse>.+)_(?P<date>\d{6})_(?P<segment>\d+)_(?P<session>S\d+)_(?P<type>[A-Za-z]+)\.csv$'
)

def _chronological_key(fname):
    m = _SESSION_RE.match(fname)
    return (pd.to_datetime(m['date'], format='%m%d%y'), m['session'], int(m['segment']))

def _date_Range(start_date_str, end_date_str):
    """Convert MMDDYY to MMDDYY for pandas date_range"""
    start_date_formatted = pd.to_datetime(start_date_str, format='%m%d%y')
    end_date_formatted = pd.to_datetime(end_date_str, format='%m%d%y')

    date_range = pd.date_range(start=start_date_formatted, end=end_date_formatted, freq = 'D')
    return date_range.strftime('%m%d%y').tolist() 

def _process_trials(mouse_dir, files):
    frames = []
    for session in files:
        m = _SESSION_RE.match(session)
        session_trial = pd.read_csv(f'{mouse_dir}/{session}', sep = '\t')
        session_trial['Date'] = pd.to_datetime(m['date'], format='%m%d%y')
        frames.append(session_trial)
    trials = pd.concat(frames, ignore_index=True)
    return trials.sort_values('Date', kind='stable').reset_index(drop=True)

def _process_headers(mouse_dir, files):
    columns = {}
    for fname in files:
        m = _SESSION_RE.match(fname)
        key = (pd.to_datetime(m['date'], format='%m%d%y'), int(m['segment']), m['session'])
        df = pd.read_csv(f'{mouse_dir}/{fname}', sep='\t', names=['Value', 'Data'])

        # Each header block is written twice per file: keep one copy, but fail if the copies disagree
        conflicts = df.groupby('Value')['Data'].nunique()
        if (conflicts > 1).any():
            raise ValueError(
                f"Conflicting duplicate header values in {fname}: {conflicts[conflicts > 1].index.tolist()}"
            )
        columns[key] = df.drop_duplicates('Value').set_index('Value')['Data']
    return pd.concat(columns, axis=1, names=['Date', 'Segment', 'Session'])

def load_type(mouse_dir, startdate, enddate, type):
    """Load all data of a certain type for the specified mouse into a DataFrame"""
    valid_dates = set(_date_Range(startdate, enddate))
    session_files = []
    for filename in os.listdir(mouse_dir):
        m = _SESSION_RE.match(filename)
        if m and m['type'] == type and m['date'] in valid_dates:
            session_files.append(filename)
    if not session_files:
        raise FileNotFoundError(f"No '{type}' files in {mouse_dir} for {startdate}-{enddate}")
    session_files.sort(key=_chronological_key)
    match type:
        case "trials":
            return _process_trials(mouse_dir, session_files)
        case "header":
            return _process_headers(mouse_dir, session_files)
        case "stimuli":
            return _process_stimuli(mouse_dir, session_files)
        case _:
            raise ValueError(f"Unknown type: {type!r}, use trials, header, stimuli, or licks")
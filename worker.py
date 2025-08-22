import os, time, datetime, sys, logging
import pyodbc
import requests
from pathlib import Path
from dotenv import load_dotenv


BASE_DIR = Path(__file__).parent
load_dotenv(dotenv_path=BASE_DIR / '.env')

class UtcFormatter(logging.Formatter):
    converter = time.gmtime


class LocalTZFormatter(logging.Formatter):
    def formatTime(self, record, datefmt=None):
        dt = datetime.datetime.fromtimestamp(record.created).astimezone()
        if datefmt:
            return dt.strftime(datefmt)
        return dt.strftime('%Y-%m-%d %H:%M:%S%z')

def make_logger():
    log_dir = Path(os.getenv('LOG_DIR', BASE_DIR / 'logs'))
    log_dir.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger('holo-sync')
    logger.setLevel(logging.INFO)

    ch = logging.StreamHandler(sys.stdout)
    ch.setLevel(logging.INFO)

    fmt = LocalTZFormatter('%(asctime)s [%(levelname)s] %(message)s',
                           datefmt='%Y-%m-%d %H:%M:%S%z')
    ch.setFormatter(fmt)
    logger.addHandler(ch)
    return logger, log_dir, fmt



LOGGER, LOG_DIR, LOG_FMT = make_logger()
_current_log_date = None
_file_handler = None

def _roll_file_if_needed():
    global _current_log_date, _file_handler
    today = datetime.date.today().isoformat()
    if _current_log_date != today:
        if _file_handler:
            LOGGER.removeHandler(_file_handler)
            try: _file_handler.close()
            except: pass
        fp = LOG_DIR / f"{today}.log"
        fh = logging.FileHandler(fp, encoding='utf-8')
        fh.setLevel(logging.INFO)
        fh.setFormatter(LOG_FMT)
        LOGGER.addHandler(fh)
        _file_handler = fh
        _current_log_date = today

def log_info(msg):  _roll_file_if_needed();  LOGGER.info(msg)
def log_warn(msg):  _roll_file_if_needed();  LOGGER.warning(msg)

def pick_driver():
    want = os.getenv("MSSQL_DRIVER", "").strip()
    installed = [d.strip() for d in pyodbc.drivers()]
    if want:
        if want in installed: return want
        raise RuntimeError(f"MSSQL_DRIVER='{want}' not found. Installed: {installed}")
    for name in ["ODBC Driver 18 for SQL Server", "ODBC Driver 17 for SQL Server", "SQL Server"]:
        if name in installed: return name
    raise RuntimeError(f"No suitable SQL Server ODBC driver found. Installed: {installed}")

CFG = {
    "driver": pick_driver(),
    "server": os.getenv("MSSQL_SERVER", "."),
    "port": int(os.getenv("MSSQL_PORT", "1433")),
    "user": os.getenv("MSSQL_USER"),
    "password": os.getenv("MSSQL_PASS"),
    "database": os.getenv("MSSQL_DB", "Holoo1"),
    "schema": os.getenv("MSSQL_SCHEMA", "dbo"),
    "table": os.getenv("MSSQL_TABLE", "InventoryChangeQueue"),
    "encrypt": os.getenv("MSSQL_ENCRYPT", "false").lower() == "true",
    "trust_cert": os.getenv("MSSQL_TRUST_CERT", "true").lower() == "true",
    "batch": int(os.getenv("BATCH_SIZE", "50")),
    "sleep_ms": int(os.getenv("SLEEP_MS", "2000")),
    "claim_min": int(os.getenv("CLAIM_MIN", "5")),
    "api_url": os.getenv("API_URL"),
    "api_token": os.getenv("API_TOKEN"),
    "http_timeout": int(os.getenv("HTTP_TIMEOUT", "15")),
}

FULL = f"[{CFG['database']}].{CFG['schema']}.{CFG['table']}"

def conn_str():
    server_field = f"{CFG['server']},{CFG['port']}" if '\\' not in CFG['server'] else CFG['server']
    parts = [
        f"DRIVER={{{CFG['driver']}}}",
        f"SERVER={server_field}",
        f"DATABASE={CFG['database']}",
        f"UID={CFG['user']}" if CFG['user'] else "",
        f"PWD={CFG['password']}" if CFG['password'] else "",
        f"Encrypt={'Yes' if CFG['encrypt'] else 'No'}",
        f"TrustServerCertificate={'Yes' if CFG['trust_cert'] else 'No'}",
    ]
    return ";".join([p for p in parts if p])

cn = None

def ensure_conn():
    global cn
    try:
        if cn is None:
            cn = pyodbc.connect(conn_str(), autocommit=True)
            dbname = cn.cursor().execute("SELECT DB_NAME()").fetchval()
            log_info(f"Connected to SQL (Driver={CFG['driver']}, DB={dbname})")
        else:
            cn.cursor().execute("SELECT 1")
    except Exception as e:
        log_warn(f"SQL connection error: {e}. Reconnecting...")
        time.sleep(3)
        cn = pyodbc.connect(conn_str(), autocommit=True)
        log_info("Reconnected to SQL.")

def ensure_schema_once():
    cur = cn.cursor()
    exists = cur.execute("""
        SELECT 1
        FROM sys.tables t
        JOIN sys.schemas s ON s.schema_id=t.schema_id
        WHERE s.name=? AND t.name=? AND DB_NAME()=?""",
        (CFG["schema"], CFG["table"], CFG["database"])
    ).fetchone()
    if not exists:
        raise RuntimeError(f"Table {FULL} not found. Create it first.")

    altered = []
    def col_missing(name):
        return cur.execute(f"""
            SELECT 1
            FROM {CFG['database']}.sys.columns c
            WHERE c.object_id = OBJECT_ID('{CFG['database']}.{CFG['schema']}.{CFG['table']}')
              AND c.name = ?""", (name,)
        ).fetchone() is None

    if col_missing('AttemptCount'):
        cur.execute(f"ALTER TABLE {FULL} ADD AttemptCount INT NOT NULL CONSTRAINT DF_InvQ_AttemptCount DEFAULT(0) WITH VALUES;")
        altered.append('AttemptCount')
    if col_missing('NextTryAt'):
        cur.execute(f"ALTER TABLE {FULL} ADD NextTryAt DATETIME2(3) NOT NULL CONSTRAINT DF_InvQ_NextTryAt DEFAULT(SYSUTCDATETIME()) WITH VALUES;")
        altered.append('NextTryAt')
    if col_missing('SentAt'):
        cur.execute(f"ALTER TABLE {FULL} ADD SentAt DATETIME2(3) NULL;")
        altered.append('SentAt')

    def idx_missing(name):
        return cur.execute(f"""
            SELECT 1 FROM {CFG['database']}.sys.indexes
            WHERE name=? AND object_id=OBJECT_ID('{CFG['database']}.{CFG['schema']}.{CFG['table']}')""",
            (name,)
        ).fetchone() is None

    if idx_missing('IX_InvQ_Sent_QueueID'):
        cur.execute(f"CREATE INDEX IX_InvQ_Sent_QueueID ON {FULL} (Sent, QueueID);")
        altered.append('IX_InvQ_Sent_QueueID')
    if idx_missing('IX_InvQ_Pending'):
        cur.execute(f"CREATE INDEX IX_InvQ_Pending ON {FULL} (Sent, NextTryAt, QueueID);")
        altered.append('IX_InvQ_Pending')

    if altered:
        log_info("Auto-migrate applied: " + ", ".join(altered))

def sleep(ms): time.sleep(ms/1000.0)

def claim_rows():
    cur = cn.cursor()
    return cur.execute(f"""
;WITH cte AS (
  SELECT TOP (?) QueueID, A_Name, Exist_Old, Exist_New, Diff, ChangedAt, NextTryAt
  FROM {FULL} WITH (READPAST, ROWLOCK, UPDLOCK)
  WHERE Sent = 0 AND NextTryAt <= SYSUTCDATETIME()
  ORDER BY QueueID
)
UPDATE cte
SET NextTryAt = DATEADD(MINUTE, ?, SYSUTCDATETIME())
OUTPUT inserted.QueueID, inserted.A_Name, inserted.Exist_Old, inserted.Exist_New, inserted.Diff, inserted.ChangedAt;
""", (CFG["batch"], CFG["claim_min"])).fetchall()

def mark_ok(queue_id:int):
    cn.cursor().execute(f"""
UPDATE {FULL}
SET Sent = 1, SentAt = SYSUTCDATETIME(), LastError = NULL
WHERE QueueID = ?;""", (queue_id,))

def mark_fail(queue_id:int, err:str):
    cn.cursor().execute(f"""
UPDATE {FULL}
SET AttemptCount = AttemptCount + 1,
    NextTryAt = DATEADD(SECOND, POWER(2, IIF(AttemptCount < 7, AttemptCount, 7)), SYSUTCDATETIME()),
    LastError = ?
WHERE QueueID = ?;""", (err[:4000], queue_id))

def to_iso(dt): 
    try: return dt.isoformat()
    except: return str(dt)

def main_loop():
    headers = {
        "Authorization": f"Bearer {CFG['api_token']}",
        "X-Api-Token": CFG["api_token"],
        "Content-Type": "application/json",
        "User-Agent": "curl/8.7.1"
    }

    ensure_conn()
    ensure_schema_once()

    while True:
        try:

            ensure_conn()
            batch = claim_rows()
            if not batch:
                sleep(CFG["sleep_ms"]); continue

            for (QueueID, A_Name, Exist_Old, Exist_New, Diff, ChangedAt) in batch:
                payload = {
                    "queue_id": int(QueueID),
                    "a_name": A_Name,
                    "exist_old": int(Exist_Old),
                    "exist_new": int(Exist_New),
                    "diff": int(Diff),
                    "changed_at": to_iso(ChangedAt)
                }
                try:
                    r = requests.post(CFG["api_url"], json=payload, headers=headers, timeout=CFG["http_timeout"])
                    r.raise_for_status()
                    mark_ok(QueueID)
                    log_info(f"OK → QueueID={QueueID}, A_Name={A_Name}, New={Exist_New}")
                except Exception as e:
                    body = ""
                    if hasattr(e, "response") and getattr(e, "response") is not None:
                        try: body = e.response.text[:500]
                        except: body = ""
                        status = getattr(e.response, "status_code", "?")
                        reason = getattr(e.response, "reason", "")
                        err_text = f"HTTP {status} {reason}"
                        if body: err_text += f" | body: {body}"
                    else:
                        err_text = str(e)
                    mark_fail(QueueID, err_text)
                    log_warn(f"FAILED → QueueID={QueueID}: {err_text}")
        except Exception as loop_err:
            log_warn(f"Loop error: {loop_err}")
            sleep(5000)

if __name__ == "__main__":
    if not CFG["api_url"] or not CFG["api_token"]:
        log_warn("API_URL یا API_TOKEN تنظیم نشده. لطفاً در .env وارد کنید."); sys.exit(1)
    log_info(f"Target table: {FULL}")
    try:
        main_loop()
    finally:
        try:
            if cn: cn.close()
        except: pass

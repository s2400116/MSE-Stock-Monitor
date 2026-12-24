import datetime, os, sqlite3
import config

databasePath:str = config.databasePath
defaultLogRetentionDays:int = 90
requiredTableNames:set[str] = {'price_logs', 'daily_closes', 'sent_alerts', 'last_posted_state'}
priceLogsSchemaQuery:str = '''
CREATE TABLE IF NOT EXISTS price_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    logged_at TEXT NOT NULL,
    trading_date TEXT NOT NULL,
    symbol TEXT NOT NULL,
    last_price REAL NOT NULL,
    pct_change REAL NOT NULL,
    volume INTEGER NOT NULL
)
'''
dailyClosesSchemaQuery:str = '''
CREATE TABLE IF NOT EXISTS daily_closes (
    trading_date TEXT NOT NULL,
    symbol TEXT NOT NULL,
    close_price REAL NOT NULL,
    daily_pct_change REAL NOT NULL,
    PRIMARY KEY (trading_date, symbol)
)
'''
sentAlertsSchemaQuery:str = '''
CREATE TABLE IF NOT EXISTS sent_alerts (
    trading_date TEXT NOT NULL,
    symbol TEXT NOT NULL,
    alert_key TEXT NOT NULL,
    PRIMARY KEY (trading_date, symbol, alert_key)
)
'''
lastPostedStateSchemaQuery:str = '''
CREATE TABLE IF NOT EXISTS last_posted_state (
    symbol TEXT PRIMARY KEY,
    last_price REAL NOT NULL,
    volume INTEGER NOT NULL,
    trading_date TEXT NOT NULL
)
'''


def GetConnection(targetDatabasePath:str = databasePath) -> sqlite3.Connection:
    conn:sqlite3.Connection = sqlite3.connect(targetDatabasePath)
    conn.row_factory = sqlite3.Row
    return conn


def HasAllRequiredTables(conn:sqlite3.Connection) -> bool:
    tableQuery:str = '''SELECT name FROM sqlite_master WHERE type = 'table' '''
    cursor:sqlite3.Cursor = conn.execute(tableQuery)
    rows:list[sqlite3.Row] = cursor.fetchall()
    existingNames:set[str] = set()
    row:sqlite3.Row
    for row in rows:
        existingNames.add(str(row['name']))
    return requiredTableNames.issubset(existingNames)


def InitializeDatabase(targetDatabasePath:str = databasePath) -> None:
    fileAlreadyExists:bool = os.path.exists(targetDatabasePath)
    conn:sqlite3.Connection = GetConnection(targetDatabasePath)
    try:
        if fileAlreadyExists and HasAllRequiredTables(conn):
            return
        with conn:
            conn.execute(priceLogsSchemaQuery)
            conn.execute(dailyClosesSchemaQuery)
            conn.execute(sentAlertsSchemaQuery)
            conn.execute(lastPostedStateSchemaQuery)
    finally:
        conn.close()


def LogPrice(tradingDate:str, symbol:str, lastPrice:float, percentChange:float, volume:int, loggedAt:str | None = None, targetDatabasePath:str = databasePath) -> None:
    effectiveLoggedAt:str = loggedAt if loggedAt is not None else datetime.datetime.now(datetime.timezone.utc).isoformat()
    query:str = 'INSERT INTO price_logs (logged_at, trading_date, symbol, last_price, pct_change, volume) VALUES (?, ?, ?, ?, ?, ?)'
    conn:sqlite3.Connection = GetConnection(targetDatabasePath)
    try:
        with conn:
            conn.execute(query, (effectiveLoggedAt, tradingDate, symbol, lastPrice, percentChange, volume))
    finally:
        conn.close()


def LogPriceIfChanged(tradingDate:str, symbol:str, lastPrice:float, percentChange:float, volume:int, loggedAt:str | None = None, targetDatabasePath:str = databasePath) -> bool:
    selectQuery:str = 'SELECT trading_date, last_price, pct_change, volume FROM price_logs WHERE symbol = ? ORDER BY id DESC LIMIT 1'
    conn:sqlite3.Connection = GetConnection(targetDatabasePath)
    try:
        cursor:sqlite3.Cursor = conn.execute(selectQuery, (symbol,))
        latestRow:sqlite3.Row | None = cursor.fetchone()
        if latestRow is not None:
            sameDate:bool = str(latestRow['trading_date']) == tradingDate
            samePrice:bool = round(float(latestRow['last_price']), 4) == round(lastPrice, 4)
            sameVolume:bool = int(latestRow['volume']) == volume
            if sameDate and samePrice and sameVolume:
                return False
        effectiveLoggedAt:str = loggedAt if loggedAt is not None else datetime.datetime.now(datetime.timezone.utc).isoformat()
        insertQuery:str = 'INSERT INTO price_logs (logged_at, trading_date, symbol, last_price, pct_change, volume) VALUES (?, ?, ?, ?, ?, ?)'
        with conn:
            conn.execute(insertQuery, (effectiveLoggedAt, tradingDate, symbol, lastPrice, percentChange, volume))
        return True
    finally:
        conn.close()


def PruneOldPriceLogs(retentionDays:int = defaultLogRetentionDays, referenceTradingDate:str | None = None, targetDatabasePath:str = databasePath) -> int:
    anchorDate:datetime.date = datetime.date.fromisoformat(referenceTradingDate) if referenceTradingDate is not None else datetime.datetime.now(datetime.timezone.utc).date()
    cutoffDateText:str = (anchorDate - datetime.timedelta(days=retentionDays)).isoformat()
    countQuery:str = 'SELECT COUNT(*) AS expired_count FROM price_logs WHERE trading_date < ?'
    deleteQuery:str = 'DELETE FROM price_logs WHERE trading_date < ?'
    conn:sqlite3.Connection = GetConnection(targetDatabasePath)
    try:
        cursor:sqlite3.Cursor = conn.execute(countQuery, (cutoffDateText,))
        countRow:sqlite3.Row | None = cursor.fetchone()
        expiredCount:int = int(countRow['expired_count']) if countRow is not None else 0
        if expiredCount <= 0:
            return 0
        with conn:
            conn.execute(deleteQuery, (cutoffDateText,))
        return expiredCount
    finally:
        conn.close()


def SaveDailyClose(tradingDate:str, symbol:str, closePrice:float, dailyPercentChange:float, targetDatabasePath:str = databasePath) -> None:
    checkQuery:str = 'SELECT close_price, daily_pct_change FROM daily_closes WHERE trading_date = ? AND symbol = ?'
    upsertQuery:str = '''
    INSERT INTO daily_closes (trading_date, symbol, close_price, daily_pct_change)
    VALUES (?, ?, ?, ?)
    ON CONFLICT(trading_date, symbol) DO UPDATE SET
        close_price = excluded.close_price,
        daily_pct_change = excluded.daily_pct_change
    '''
    conn:sqlite3.Connection = GetConnection(targetDatabasePath)
    try:
        cursor:sqlite3.Cursor = conn.execute(checkQuery, (tradingDate, symbol))
        existingRow:sqlite3.Row | None = cursor.fetchone()
        if existingRow is not None:
            priceMatches:bool = round(float(existingRow['close_price']), 4) == round(closePrice, 4)
            changeMatches:bool = round(float(existingRow['daily_pct_change']), 4) == round(dailyPercentChange, 4)
            if priceMatches and changeMatches:
                return
        with conn:
            conn.execute(upsertQuery, (tradingDate, symbol, closePrice, dailyPercentChange))
    finally:
        conn.close()


def GetRecentDailyCloses(symbol:str, limitCount:int = 5, targetDatabasePath:str = databasePath) -> list[dict[str, str | float]]:
    query:str = 'SELECT trading_date, symbol, close_price, daily_pct_change FROM daily_closes WHERE symbol = ? ORDER BY trading_date DESC LIMIT ?'
    conn:sqlite3.Connection = GetConnection(targetDatabasePath)
    try:
        cursor:sqlite3.Cursor = conn.execute(query, (symbol, limitCount))
        rows:list[sqlite3.Row] = cursor.fetchall()
        results:list[dict[str, str | float]] = []
        row:sqlite3.Row
        for row in rows:
            record:dict[str, str | float] = {
                'tradingDate': str(row['trading_date']),
                'symbol': str(row['symbol']),
                'closePrice': float(row['close_price']),
                'dailyPercentChange': float(row['daily_pct_change']),
            }
            results.append(record)
        return results
    finally:
        conn.close()


def HasSentAlert(tradingDate:str, symbol:str, alertKey:str, targetDatabasePath:str = databasePath) -> bool:
    query:str = 'SELECT 1 FROM sent_alerts WHERE trading_date = ? AND symbol = ? AND alert_key = ?'
    conn:sqlite3.Connection = GetConnection(targetDatabasePath)
    try:
        cursor:sqlite3.Cursor = conn.execute(query, (tradingDate, symbol, alertKey))
        row:sqlite3.Row | None = cursor.fetchone()
        return row is not None
    finally:
        conn.close()


def RecordSentAlert(tradingDate:str, symbol:str, alertKey:str, targetDatabasePath:str = databasePath) -> None:
    query:str = 'INSERT OR IGNORE INTO sent_alerts (trading_date, symbol, alert_key) VALUES (?, ?, ?)'
    conn:sqlite3.Connection = GetConnection(targetDatabasePath)
    try:
        with conn:
            conn.execute(query, (tradingDate, symbol, alertKey))
    finally:
        conn.close()


def GetLastPostedState(symbol:str, targetDatabasePath:str = databasePath) -> dict[str, float | int | str] | None:
    query:str = 'SELECT symbol, last_price, volume, trading_date FROM last_posted_state WHERE symbol = ?'
    conn:sqlite3.Connection = GetConnection(targetDatabasePath)
    try:
        cursor:sqlite3.Cursor = conn.execute(query, (symbol,))
        row:sqlite3.Row | None = cursor.fetchone()
        if row is None:
            return None
        state:dict[str, float | int | str] = {
            'symbol': str(row['symbol']),
            'lastPrice': float(row['last_price']),
            'volume': int(row['volume']),
            'tradingDate': str(row['trading_date']),
        }
        return state
    finally:
        conn.close()


def SaveLastPostedState(symbol:str, lastPrice:float, volume:int, tradingDate:str, targetDatabasePath:str = databasePath) -> None:
    query:str = '''
    INSERT INTO last_posted_state (symbol, last_price, volume, trading_date)
    VALUES (?, ?, ?, ?)
    ON CONFLICT(symbol) DO UPDATE SET
        last_price = excluded.last_price,
        volume = excluded.volume,
        trading_date = excluded.trading_date
    '''
    conn:sqlite3.Connection = GetConnection(targetDatabasePath)
    try:
        with conn:
            conn.execute(query, (symbol, lastPrice, volume, tradingDate))
    finally:
        conn.close()


if __name__ == '__main__':
    InitializeDatabase()

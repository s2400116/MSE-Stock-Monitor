import hashlib, os, sqlite3, tempfile
import config, database, main, notifier, rules

sampleTradingDate:str = '2026-12-24'
nextTradingDate:str = '2026-12-27'


def BuildBaseSnapshots() -> list[dict[str, float | str]]:
    snapshots:list[dict[str, float | str]] = [
        {'symbol': 'STO', 'lastPrice': 2600.00, 'pctChange': 4.63, 'volume': 0.0, 'bestBid': 2486.51, 'bestAsk': 2750.00, 'bestBidQuantity': 1.0, 'bestAskQuantity': 1.0},
        {'symbol': 'BML', 'lastPrice': 68.00, 'pctChange': 0.0, 'volume': 2523.0, 'bestBid': 0.0, 'bestAsk': 68.00, 'bestBidQuantity': 0.0, 'bestAskQuantity': 49.0},
        {'symbol': 'MIB', 'lastPrice': 146.29, 'pctChange': 0.03, 'volume': 17.0, 'bestBid': 135.00, 'bestAsk': 146.24, 'bestBidQuantity': 30.0, 'bestAskQuantity': 48.0},
        {'symbol': 'MTCC', 'lastPrice': 70.00, 'pctChange': -2.78, 'volume': 38.0, 'bestBid': 0.0, 'bestAsk': 76.79, 'bestBidQuantity': 0.0, 'bestAskQuantity': 96.0},
        {'symbol': 'MTDC', 'lastPrice': 14.07, 'pctChange': 0.50, 'volume': 61.0, 'bestBid': 0.0, 'bestAsk': 13.95, 'bestBidQuantity': 0.0, 'bestAskQuantity': 195.0},
        {'symbol': 'ATM', 'lastPrice': 93.29, 'pctChange': 1.95, 'volume': 1.0, 'bestBid': 0.0, 'bestAsk': 93.24, 'bestBidQuantity': 0.0, 'bestAskQuantity': 35.0},
        {'symbol': 'DHR', 'lastPrice': 132.00, 'pctChange': 4.68, 'volume': 9.0, 'bestBid': 132.00, 'bestAsk': 138.69, 'bestBidQuantity': 2.0, 'bestAskQuantity': 203.0},
        {'symbol': 'OMPL', 'lastPrice': 83.99, 'pctChange': 4.99, 'volume': 49.0, 'bestBid': 0.0, 'bestAsk': 83.00, 'bestBidQuantity': 0.0, 'bestAskQuantity': 8.0},
        {'symbol': 'CPLC', 'lastPrice': 102.90, 'pctChange': 2.33, 'volume': 52.0, 'bestBid': 0.0, 'bestAsk': 101.74, 'bestBidQuantity': 0.0, 'bestAskQuantity': 174.0},
    ]
    return snapshots


def UpdateSnapshotRow(snapshots:list[dict[str, float | str]], targetSymbol:str, lastPrice:float, percentChange:float, volumeValue:float | None = None) -> list[dict[str, float | str]]:
    updatedList:list[dict[str, float | str]] = []
    rowItem:dict[str, float | str]
    for rowItem in snapshots:
        copiedRow:dict[str, float | str] = dict(rowItem)
        if str(copiedRow['symbol']) == targetSymbol:
            copiedRow['lastPrice'] = lastPrice
            copiedRow['pctChange'] = percentChange
            if volumeValue is not None:
                copiedRow['volume'] = volumeValue
        updatedList.append(copiedRow)
    return updatedList


def ComputeFileHash(filePath:str) -> str:
    fileBytes:bytes = b''
    with open(filePath, 'rb') as f:
        fileBytes = f.read()
    return hashlib.sha256(fileBytes).hexdigest()


def VerifyCompanyPostingQuietDbAndQuantities(testDatabasePath:str) -> None:
    capturedMessages:list[tuple[str, dict[str, object]]] = []

    def CaptureSend(channelId:str, embedPayload:dict[str, object]) -> None:
        capturedMessages.append((channelId, embedPayload))

    baseSnapshots:list[dict[str, float | str]] = BuildBaseSnapshots()
    firstCounts:dict[str, int] = main.ProcessMarketSnapshots(baseSnapshots, sampleTradingDate, False, CaptureSend, testDatabasePath)
    if firstCounts['companyPosts'] != 9 or firstCounts['actionAlerts'] != 0 or firstCounts['dailySummary'] != 0:
        raise AssertionError(f"Expected 9 initial company posts and 0 alerts, got: {firstCounts}")
    hashAfterFirstRun:str = ComputeFileHash(testDatabasePath)
    capturedMessages.clear()
    secondCounts:dict[str, int] = main.ProcessMarketSnapshots(baseSnapshots, sampleTradingDate, False, CaptureSend, testDatabasePath)
    hashAfterSecondRun:str = ComputeFileHash(testDatabasePath)
    if secondCounts['companyPosts'] != 0 or len(capturedMessages) != 0:
        raise AssertionError(f"Expected 0 duplicate company posts on unchanged prices, got: {secondCounts}")
    if hashAfterFirstRun != hashAfterSecondRun:
        raise AssertionError("Expected SQLite database binary hash to remain identical when no prices or volumes changed.")
    bmlChangedSnapshots:list[dict[str, float | str]] = UpdateSnapshotRow(baseSnapshots, 'BML', 69.50, 2.21)
    thirdCounts:dict[str, int] = main.ProcessMarketSnapshots(bmlChangedSnapshots, sampleTradingDate, False, CaptureSend, testDatabasePath)
    if thirdCounts['companyPosts'] != 1 or len(capturedMessages) != 1:
        raise AssertionError(f"Expected exactly 1 targeted company post for BML price change, got: {thirdCounts}")
    postedChannelId:str = capturedMessages[0][0]
    postedEmbed:dict[str, object] = capturedMessages[0][1]
    if postedChannelId != config.channelIds['BML']:
        raise AssertionError(f"Expected post routed to BML channel, got channel {postedChannelId}")
    embedTextDump:str = str(postedEmbed)
    if 'N/A / MVR 68.00 (49 shares)' not in embedTextDump or 'MVR 62.55 to MVR 76.45' not in embedTextDump:
        raise AssertionError(f"Missing expected N/A bid, share quantity, or ±10% band in BML embed: {embedTextDump}")


def VerifyStoTierOneUnlockAndAlertDeduplication(testDatabasePath:str) -> None:
    capturedMessages:list[tuple[str, dict[str, object]]] = []

    def CaptureSend(channelId:str, embedPayload:dict[str, object]) -> None:
        capturedMessages.append((channelId, embedPayload))

    baseSnapshots:list[dict[str, float | str]] = UpdateSnapshotRow(BuildBaseSnapshots(), 'BML', 69.50, 2.21)
    stoUnlockSnapshots:list[dict[str, float | str]] = UpdateSnapshotRow(baseSnapshots, 'STO', 3550.00, 6.50)
    unlockCounts:dict[str, int] = main.ProcessMarketSnapshots(stoUnlockSnapshots, sampleTradingDate, False, CaptureSend, testDatabasePath)
    if unlockCounts['companyPosts'] != 1 or unlockCounts['actionAlerts'] != 1:
        raise AssertionError(f"Expected 1 STO company post and 1 MAIN Tier 1 unlock alert, got: {unlockCounts}")
    companyChannelId:str = capturedMessages[0][0]
    mainChannelId:str = capturedMessages[1][0]
    mainAlertEmbed:dict[str, object] = capturedMessages[1][1]
    if companyChannelId != config.channelIds['STO']:
        raise AssertionError(f"Expected first post to STO channel, got {companyChannelId}")
    if mainChannelId != config.channelIds['MAIN']:
        raise AssertionError(f"Expected Tier 1 unlock alert in MAIN channel, got {mainChannelId}")
    alertTitle:str = str(mainAlertEmbed.get('title', ''))
    alertDescription:str = str(mainAlertEmbed.get('description', ''))
    if 'STO' not in alertTitle or 'Tier 1 (1.50x)' not in alertTitle or '3,900.00' not in alertDescription:
        raise AssertionError(f"Unexpected STO Tier 1 unlock alert payload: {mainAlertEmbed}")
    if not database.HasSentAlert(sampleTradingDate, 'STO', 'tier_1_unlock', testDatabasePath):
        raise AssertionError("Expected ('2026-12-24', 'STO', 'tier_1_unlock') recorded in sent_alerts.")
    capturedMessages.clear()
    repeatCounts:dict[str, int] = main.ProcessMarketSnapshots(stoUnlockSnapshots, sampleTradingDate, False, CaptureSend, testDatabasePath)
    if repeatCounts['companyPosts'] != 0 or repeatCounts['actionAlerts'] != 0 or len(capturedMessages) != 0:
        raise AssertionError(f"Expected 0 duplicate posts/alerts on repeat run at 3550.00, got: {repeatCounts}")
    nudgedStoSnapshots:list[dict[str, float | str]] = UpdateSnapshotRow(stoUnlockSnapshots, 'STO', 3560.00, 6.80)
    nudgedCounts:dict[str, int] = main.ProcessMarketSnapshots(nudgedStoSnapshots, sampleTradingDate, False, CaptureSend, testDatabasePath)
    if nudgedCounts['companyPosts'] != 1 or nudgedCounts['actionAlerts'] != 0:
        raise AssertionError(f"Expected STO company update without duplicate Tier 1 alert on same day, got: {nudgedCounts}")


def VerifyZeroVolumeGuardExhaustionGeminiAndPruning(testDatabasePath:str) -> None:
    if rules.CalculateBuyPower(5000.00, 2600.00, 0.02) != 1:
        raise AssertionError("Expected CalculateBuyPower(5000.00, 2600.00, 0.02) == 1.")
    if rules.CalculateBuyPower(5000.00, 68.00, 0.02) != 72:
        raise AssertionError("Expected CalculateBuyPower(5000.00, 68.00, 0.02) == 72.")
    database.InitializeDatabase(testDatabasePath)
    database.LogPrice('2026-08-01', 'STO', 2500.00, 0.0, 10, targetDatabasePath=testDatabasePath)
    database.SaveDailyClose('2026-12-22', 'STO', 5100.00, 10.0, testDatabasePath)
    database.SaveDailyClose('2026-12-23', 'STO', 5216.00, 10.0, testDatabasePath)
    capturedMessages:list[tuple[str, dict[str, object]]] = []

    def CaptureSend(channelId:str, embedPayload:dict[str, object]) -> None:
        capturedMessages.append((channelId, embedPayload))

    staleZeroVolumeSnapshots:list[dict[str, float | str]] = UpdateSnapshotRow(BuildBaseSnapshots(), 'STO', 5450.00, 4.50, 0.0)
    staleZeroVolumeSnapshots = UpdateSnapshotRow(staleZeroVolumeSnapshots, 'ATM', 93.29, 21.95, 0.0)
    zeroVolumeCounts:dict[str, int] = main.ProcessMarketSnapshots(staleZeroVolumeSnapshots, sampleTradingDate, False, CaptureSend, testDatabasePath, forceDailySummary=True)
    if database.HasSentAlert(sampleTradingDate, 'STO', 'partial_trim_alert', testDatabasePath) or database.HasSentAlert(sampleTradingDate, 'ATM', 'market_radar', testDatabasePath):
        raise AssertionError(f"Expected zero-volume guard to suppress stale exhaustion and radar alerts, got: {zeroVolumeCounts}")
    if zeroVolumeCounts['dailySummary'] != 1:
        raise AssertionError("Expected forceDailySummary (--summary-now) to send daily summary intraday.")
    conn:sqlite3.Connection = database.GetConnection(testDatabasePath)
    try:
        oldCountCursor:sqlite3.Cursor = conn.execute('''SELECT COUNT(*) AS remaining FROM price_logs WHERE trading_date = '2026-08-01' ''')
        oldRow:sqlite3.Row | None = oldCountCursor.fetchone()
        remainingOldLogs:int = int(oldRow['remaining']) if oldRow is not None else 0
        if remainingOldLogs != 0:
            raise AssertionError("Expected 90-day pruning to remove expired price_logs row from 2026-08-01.")
    finally:
        conn.close()

    def FakeNoKeyGenerator(promptText:str) -> tuple[str, str] | None:
        if '2026-12-22: MVR 5,100.00' not in promptText or '2026-12-23: MVR 5,216.00' not in promptText:
            raise AssertionError(f"Expected multi-day prior close history in Gemini prompt: {promptText}")
        return None

    def FakeGeminiGenerator(promptText:str) -> tuple[str, str] | None:
        if 'Market Pulse' not in promptText:
            raise AssertionError("Expected structured section instructions in Gemini prompt.")
        return ("**Market Pulse**\nATM led gains while BML led share volume.", 'gemini-3.5-flash-lite')

    def FailingGeminiGenerator(promptText:str) -> tuple[str, str] | None:
        if promptText == '':
            return None
        raise notifier.GeminiGenerationError("Simulated Gemini quota error.")

    activeExhaustionSnapshots:list[dict[str, float | str]] = UpdateSnapshotRow(staleZeroVolumeSnapshots, 'STO', 5450.00, 4.50, 12.0)
    activeExhaustionSnapshots = UpdateSnapshotRow(activeExhaustionSnapshots, 'ATM', 93.29, 21.95, 1.0)
    endOfDayCounts:dict[str, int] = main.ProcessMarketSnapshots(activeExhaustionSnapshots, sampleTradingDate, True, CaptureSend, testDatabasePath, FakeNoKeyGenerator)
    if endOfDayCounts['aiSummary'] != 0 or database.HasSentAlert(sampleTradingDate, 'ALL', 'ai_daily_summary', testDatabasePath):
        raise AssertionError("Expected AI summary to be skipped without marking sent when API key is missing.")
    if not database.HasSentAlert(sampleTradingDate, 'STO', 'partial_trim_alert', testDatabasePath):
        raise AssertionError("Expected partial_trim_alert for STO at +109% gain with volume > 0.")
    if not database.HasSentAlert(sampleTradingDate, 'ATM', 'market_radar', testDatabasePath):
        raise AssertionError("Expected market_radar alert for ATM with abs(pctChange) >= 8.0 and volume > 0.")
    capturedMessages.clear()
    failedGeminiCounts:dict[str, int] = main.ProcessMarketSnapshots(activeExhaustionSnapshots, sampleTradingDate, True, CaptureSend, testDatabasePath, FailingGeminiGenerator)
    if failedGeminiCounts['aiSummary'] != 0 or database.HasSentAlert(sampleTradingDate, 'ALL', 'ai_daily_summary', testDatabasePath):
        raise AssertionError("Expected failing Gemini request to degrade gracefully without marking ai_daily_summary sent.")
    repeatEndOfDayCounts:dict[str, int] = main.ProcessMarketSnapshots(activeExhaustionSnapshots, sampleTradingDate, True, CaptureSend, testDatabasePath, FakeGeminiGenerator)
    if repeatEndOfDayCounts['companyPosts'] != 0 or repeatEndOfDayCounts['actionAlerts'] != 0 or repeatEndOfDayCounts['dailySummary'] != 0 or repeatEndOfDayCounts['aiSummary'] != 1:
        raise AssertionError(f"Expected only AI summary on retry after key configured, got: {repeatEndOfDayCounts}")
    if len(capturedMessages) != 1 or capturedMessages[0][0] != config.channelIds['MAIN'] or 'gemini-3.5-flash-lite' not in str(capturedMessages[0][1]):
        raise AssertionError(f"Expected AI summary embed in MAIN with model footer, got: {capturedMessages}")
    dayTwoSnapshots:list[dict[str, float | str]] = UpdateSnapshotRow(activeExhaustionSnapshots, 'STO', 5400.00, -0.92, 5.0)
    main.ProcessMarketSnapshots(dayTwoSnapshots, nextTradingDate, True, CaptureSend, testDatabasePath, FakeGeminiGenerator)
    if not database.HasSentAlert(nextTradingDate, 'STO', 'ladder_exit_alert', testDatabasePath):
        raise AssertionError("Expected ladder_exit_alert for STO on 2 consecutive stalled/down closes with volume > 0.")
    capturedMessages.clear()
    sentFirstError:bool = main.HandleScraperFailure("Missing EquityTrading section", sampleTradingDate, True, CaptureSend, testDatabasePath)
    sentSecondError:bool = main.HandleScraperFailure("Missing EquityTrading section", sampleTradingDate, True, CaptureSend, testDatabasePath)
    if not sentFirstError or sentSecondError or len(capturedMessages) != 1:
        raise AssertionError("Expected scraper failure alert to send once per day to MAIN and deduplicate repeats.")


def VerifyCommitMessageFormatting(testDatabasePath:str) -> None:
    capturedMessages:list[tuple[str, dict[str, object]]] = []

    def CaptureSend(channelId:str, embedPayload:dict[str, object]) -> None:
        capturedMessages.append((channelId, embedPayload))

    sentMessagesLog:list[tuple[str, dict[str, object]]] = []
    baseSnapshots:list[dict[str, float | str]] = BuildBaseSnapshots()
    counts:dict[str, int] = main.ProcessMarketSnapshots(baseSnapshots, sampleTradingDate, False, CaptureSend, testDatabasePath, sentMessagesLog=sentMessagesLog)
    runMoment = main.datetime.datetime(2026, 12, 24, 9, 14, 0, tzinfo=main.maldivesTimezone)
    commitMessage:str = main.BuildCommitMessage(sampleTradingDate, runMoment, False, counts, sentMessagesLog, baseSnapshots)
    if '9 company' not in commitMessage or '[#bml] BML — Market Update' not in commitMessage or '=== Discord Messages Sent ===' not in commitMessage:
        raise AssertionError(f"Unexpected commit message formatting: {commitMessage}")


def Main() -> None:
    temporaryFolder:str
    with tempfile.TemporaryDirectory() as temporaryFolder:
        firstDatabasePath:str = os.path.join(temporaryFolder, 'test_mse_one.db')
        VerifyCompanyPostingQuietDbAndQuantities(firstDatabasePath)
        VerifyStoTierOneUnlockAndAlertDeduplication(firstDatabasePath)
        secondDatabasePath:str = os.path.join(temporaryFolder, 'test_mse_two.db')
        VerifyZeroVolumeGuardExhaustionGeminiAndPruning(secondDatabasePath)
        thirdDatabasePath:str = os.path.join(temporaryFolder, 'test_mse_three.db')
        VerifyCommitMessageFormatting(thirdDatabasePath)
    print("All rules, quiet DB, zero-volume guard, order book depth, Gemini history/model footer, and deduplication tests passed.")


if __name__ == '__main__':
    Main()

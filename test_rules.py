import os, tempfile
import config, database, main, notifier, rules

sampleTradingDate:str = '2026-12-24'
nextTradingDate:str = '2026-12-27'


def BuildBaseSnapshots() -> list[dict[str, float | str]]:
    snapshots:list[dict[str, float | str]] = [
        {'symbol': 'STO', 'lastPrice': 2600.00, 'pctChange': 4.63, 'volume': 0.0, 'bestBid': 2486.51, 'bestAsk': 2750.00},
        {'symbol': 'BML', 'lastPrice': 68.00, 'pctChange': 0.0, 'volume': 2523.0, 'bestBid': 0.0, 'bestAsk': 68.00},
        {'symbol': 'MIB', 'lastPrice': 146.29, 'pctChange': 0.03, 'volume': 17.0, 'bestBid': 135.00, 'bestAsk': 146.24},
        {'symbol': 'MTCC', 'lastPrice': 70.00, 'pctChange': -2.78, 'volume': 38.0, 'bestBid': 0.0, 'bestAsk': 76.79},
        {'symbol': 'MTDC', 'lastPrice': 14.07, 'pctChange': 0.50, 'volume': 61.0, 'bestBid': 0.0, 'bestAsk': 13.95},
        {'symbol': 'ATM', 'lastPrice': 93.29, 'pctChange': 1.95, 'volume': 1.0, 'bestBid': 0.0, 'bestAsk': 93.24},
        {'symbol': 'DHR', 'lastPrice': 132.00, 'pctChange': 4.68, 'volume': 9.0, 'bestBid': 132.00, 'bestAsk': 138.69},
        {'symbol': 'OMPL', 'lastPrice': 83.99, 'pctChange': 4.99, 'volume': 49.0, 'bestBid': 0.0, 'bestAsk': 83.00},
        {'symbol': 'CPLC', 'lastPrice': 102.90, 'pctChange': 2.33, 'volume': 52.0, 'bestBid': 0.0, 'bestAsk': 101.74},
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


def VerifyCompanyPostingAndDeduplication(testDatabasePath:str) -> None:
    capturedMessages:list[tuple[str, dict[str, object]]] = []

    def CaptureSend(channelId:str, embedPayload:dict[str, object]) -> None:
        capturedMessages.append((channelId, embedPayload))

    baseSnapshots:list[dict[str, float | str]] = BuildBaseSnapshots()
    firstCounts:dict[str, int] = main.ProcessMarketSnapshots(baseSnapshots, sampleTradingDate, False, CaptureSend, testDatabasePath)
    if firstCounts['companyPosts'] != 9 or firstCounts['actionAlerts'] != 0 or firstCounts['dailySummary'] != 0:
        raise AssertionError(f"Expected 9 initial company posts and 0 alerts, got: {firstCounts}")
    capturedMessages.clear()
    secondCounts:dict[str, int] = main.ProcessMarketSnapshots(baseSnapshots, sampleTradingDate, False, CaptureSend, testDatabasePath)
    if secondCounts['companyPosts'] != 0 or len(capturedMessages) != 0:
        raise AssertionError(f"Expected 0 duplicate company posts on unchanged prices, got: {secondCounts}")
    bmlChangedSnapshots:list[dict[str, float | str]] = UpdateSnapshotRow(baseSnapshots, 'BML', 69.50, 2.21)
    thirdCounts:dict[str, int] = main.ProcessMarketSnapshots(bmlChangedSnapshots, sampleTradingDate, False, CaptureSend, testDatabasePath)
    if thirdCounts['companyPosts'] != 1 or len(capturedMessages) != 1:
        raise AssertionError(f"Expected exactly 1 targeted company post for BML price change, got: {thirdCounts}")
    postedChannelId:str = capturedMessages[0][0]
    postedEmbed:dict[str, object] = capturedMessages[0][1]
    if postedChannelId != config.channelIds['BML']:
        raise AssertionError(f"Expected post routed to BML channel, got channel {postedChannelId}")
    embedTextDump:str = str(postedEmbed)
    if 'N/A / MVR 68.00' not in embedTextDump or 'MVR 62.55 to MVR 76.45' not in embedTextDump:
        raise AssertionError(f"Missing expected N/A bid or ±10% band in BML embed: {embedTextDump}")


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


def VerifyExhaustionRadarSummaryAndBuyPower(testDatabasePath:str) -> None:
    if rules.CalculateBuyPower(5000.00, 2600.00, 0.02) != 1:
        raise AssertionError("Expected CalculateBuyPower(5000.00, 2600.00, 0.02) == 1.")
    if rules.CalculateBuyPower(5000.00, 68.00, 0.02) != 72:
        raise AssertionError("Expected CalculateBuyPower(5000.00, 68.00, 0.02) == 72.")
    capturedMessages:list[tuple[str, dict[str, object]]] = []

    def CaptureSend(channelId:str, embedPayload:dict[str, object]) -> None:
        capturedMessages.append((channelId, embedPayload))

    def FakeNoKeyGenerator(promptText:str) -> str | None:
        if 'STO' not in promptText or 'MVR 5,000.00' not in promptText:
            raise AssertionError("Expected Gemini prompt to include STO and MVR 5,000.00 budget context.")
        return None

    def FakeGeminiGenerator(promptText:str) -> str | None:
        if 'Market Pulse' not in promptText:
            raise AssertionError("Expected structured section instructions in Gemini prompt.")
        return "**Market Pulse**\nATM led gains while BML led share volume.\n\n**Portfolio & Ladder Check**\nSTO sits in the exhaustion zone."

    def FailingGeminiGenerator(promptText:str) -> str | None:
        if promptText == '':
            return None
        raise notifier.GeminiGenerationError("Simulated Gemini quota error.")

    exhaustionSnapshots:list[dict[str, float | str]] = UpdateSnapshotRow(BuildBaseSnapshots(), 'STO', 5450.00, 4.50)
    exhaustionSnapshots = UpdateSnapshotRow(exhaustionSnapshots, 'ATM', 93.29, 21.95)
    endOfDayCounts:dict[str, int] = main.ProcessMarketSnapshots(exhaustionSnapshots, sampleTradingDate, True, CaptureSend, testDatabasePath, FakeNoKeyGenerator)
    if endOfDayCounts['aiSummary'] != 0 or database.HasSentAlert(sampleTradingDate, 'ALL', 'ai_daily_summary', testDatabasePath):
        raise AssertionError("Expected AI summary to be skipped without marking sent when API key is missing.")
    if not database.HasSentAlert(sampleTradingDate, 'STO', 'partial_trim_alert', testDatabasePath):
        raise AssertionError("Expected partial_trim_alert for STO at +109% gain on 1-day stall.")
    if not database.HasSentAlert(sampleTradingDate, 'ATM', 'market_radar', testDatabasePath):
        raise AssertionError("Expected market_radar alert for ATM with abs(pctChange) >= 8.0.")
    if endOfDayCounts['dailySummary'] != 1 or not database.HasSentAlert(sampleTradingDate, 'ALL', 'daily_summary', testDatabasePath):
        raise AssertionError("Expected daily_summary sent and deduplicated as ('ALL', 'daily_summary').")
    capturedMessages.clear()
    failedGeminiCounts:dict[str, int] = main.ProcessMarketSnapshots(exhaustionSnapshots, sampleTradingDate, True, CaptureSend, testDatabasePath, FailingGeminiGenerator)
    if failedGeminiCounts['aiSummary'] != 0 or database.HasSentAlert(sampleTradingDate, 'ALL', 'ai_daily_summary', testDatabasePath):
        raise AssertionError("Expected failing Gemini request to degrade gracefully without marking ai_daily_summary sent.")
    repeatEndOfDayCounts:dict[str, int] = main.ProcessMarketSnapshots(exhaustionSnapshots, sampleTradingDate, True, CaptureSend, testDatabasePath, FakeGeminiGenerator)
    if repeatEndOfDayCounts['companyPosts'] != 0 or repeatEndOfDayCounts['actionAlerts'] != 0 or repeatEndOfDayCounts['dailySummary'] != 0 or repeatEndOfDayCounts['aiSummary'] != 1:
        raise AssertionError(f"Expected only AI summary on retry after key configured, got: {repeatEndOfDayCounts}")
    if len(capturedMessages) != 1 or capturedMessages[0][0] != config.channelIds['MAIN']:
        raise AssertionError("Expected AI summary embed posted to MAIN channel.")
    secondRepeatCounts:dict[str, int] = main.ProcessMarketSnapshots(exhaustionSnapshots, sampleTradingDate, True, CaptureSend, testDatabasePath, FakeGeminiGenerator)
    if secondRepeatCounts['aiSummary'] != 0:
        raise AssertionError("Expected AI summary deduplicated on subsequent same-day run.")
    dayTwoSnapshots:list[dict[str, float | str]] = UpdateSnapshotRow(exhaustionSnapshots, 'STO', 5400.00, -0.92)
    main.ProcessMarketSnapshots(dayTwoSnapshots, nextTradingDate, True, CaptureSend, testDatabasePath, FakeGeminiGenerator)
    if not database.HasSentAlert(nextTradingDate, 'STO', 'ladder_exit_alert', testDatabasePath):
        raise AssertionError("Expected ladder_exit_alert for STO on 2 consecutive stalled/down closes.")


def Main() -> None:
    temporaryFolder:str
    with tempfile.TemporaryDirectory() as temporaryFolder:
        firstDatabasePath:str = os.path.join(temporaryFolder, 'test_mse_one.db')
        VerifyCompanyPostingAndDeduplication(firstDatabasePath)
        VerifyStoTierOneUnlockAndAlertDeduplication(firstDatabasePath)
        secondDatabasePath:str = os.path.join(temporaryFolder, 'test_mse_two.db')
        VerifyExhaustionRadarSummaryAndBuyPower(secondDatabasePath)
    print("All rules, routing, STO Tier 1 unlock, deduplication, exhaustion, and buy-power tests passed.")


if __name__ == '__main__':
    Main()

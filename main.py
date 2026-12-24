import collections.abc, datetime, sys
import config, database, notifier, rules, scraper

maldivesTimezone:datetime.timezone = datetime.timezone(datetime.timedelta(hours=5))
marketCloseHourMvt:int = 12
weekendWeekdays:set[int] = {4, 5}


def GetCurrentMaldivesTime() -> datetime.datetime:
    return datetime.datetime.now(maldivesTimezone)


def IsAfterTradingClose(currentMoment:datetime.datetime) -> bool:
    isTradingDay:bool = currentMoment.weekday() not in weekendWeekdays
    return isTradingDay and currentMoment.hour >= marketCloseHourMvt


def DryRunSendEmbed(channelId:str, embedPayload:dict[str, object]) -> None:
    titleText:str = str(embedPayload.get('title', ''))
    descriptionText:str = str(embedPayload.get('description', ''))
    print(f"Dry run send to channel {channelId}: {titleText}")
    if descriptionText != '':
        print(f"{descriptionText}")


def ProcessMarketSnapshots(marketSnapshots:list[dict[str, float | str]], tradingDate:str, isAfterClose:bool, sendEmbedCallback:collections.abc.Callable[[str, dict[str, object]], None] = notifier.SendChannelEmbed, targetDatabasePath:str = database.databasePath, generateSummaryCallback:collections.abc.Callable[[str], str | None] = notifier.GenerateGeminiSummary, forceGeminiSummary:bool = False, persistState:bool = True) -> dict[str, int]:
    database.InitializeDatabase(targetDatabasePath)
    snapshotRow:dict[str, float | str]
    if persistState:
        for snapshotRow in marketSnapshots:
            symbolText:str = str(snapshotRow['symbol'])
            lastPrice:float = float(snapshotRow['lastPrice'])
            percentChange:float = float(snapshotRow['pctChange'])
            volumeCount:int = int(round(float(snapshotRow['volume'])))
            database.LogPrice(tradingDate, symbolText, lastPrice, percentChange, volumeCount, targetDatabasePath=targetDatabasePath)
    immediateAlerts:list[dict[str, object]] = rules.EvaluateImmediateAlerts(marketSnapshots, tradingDate, targetDatabasePath)
    if isAfterClose and persistState:
        for snapshotRow in marketSnapshots:
            closeSymbol:str = str(snapshotRow['symbol'])
            closePrice:float = float(snapshotRow['lastPrice'])
            closePercentChange:float = float(snapshotRow['pctChange'])
            database.SaveDailyClose(tradingDate, closeSymbol, closePrice, closePercentChange, targetDatabasePath)
    companyUpdates:list[dict[str, object]] = rules.EvaluateCompanyUpdates(marketSnapshots, tradingDate, isAfterClose, targetDatabasePath)
    sentCompanyPosts:int = 0
    updateItem:dict[str, object]
    for updateItem in companyUpdates:
        updateSymbol:str = str(updateItem['symbol'])
        updateChannelKey:str = str(updateItem['channelKey'])
        updateChannelId:str = config.channelIds[updateChannelKey]
        updateEmbed:dict[str, object] = dict(updateItem['embed']) if isinstance(updateItem['embed'], dict) else {}
        sendEmbedCallback(updateChannelId, updateEmbed)
        if persistState:
            database.SaveLastPostedState(updateSymbol, float(str(updateItem['lastPrice'])), int(str(updateItem['volume'])), tradingDate, targetDatabasePath)
            if bool(updateItem['markEndOfDaySent']):
                database.RecordSentAlert(tradingDate, updateSymbol, rules.endOfDayCompanyAlertKey, targetDatabasePath)
        sentCompanyPosts = sentCompanyPosts + 1
    sentActionAlerts:int = 0
    mainChannelId:str = config.channelIds['MAIN']
    alertItem:dict[str, object]
    for alertItem in immediateAlerts:
        alertSymbol:str = str(alertItem['symbol'])
        alertKey:str = str(alertItem['alertKey'])
        alertEmbed:dict[str, object] = dict(alertItem['embed']) if isinstance(alertItem['embed'], dict) else {}
        sendEmbedCallback(mainChannelId, alertEmbed)
        if persistState:
            database.RecordSentAlert(tradingDate, alertSymbol, alertKey, targetDatabasePath)
        sentActionAlerts = sentActionAlerts + 1
    sentDailySummaries:int = 0
    dailySummaryAction:dict[str, object] | None = rules.EvaluateDailySummary(marketSnapshots, tradingDate, isAfterClose, targetDatabasePath)
    if dailySummaryAction is not None:
        summaryEmbed:dict[str, object] = dict(dailySummaryAction['embed']) if isinstance(dailySummaryAction['embed'], dict) else {}
        sendEmbedCallback(mainChannelId, summaryEmbed)
        if persistState:
            database.RecordSentAlert(tradingDate, rules.dailySummarySymbol, rules.dailySummaryAlertKey, targetDatabasePath)
        sentDailySummaries = 1
    sentGeminiSummaries:int = 0
    if rules.ShouldSendGeminiSummary(tradingDate, isAfterClose, forceGeminiSummary, targetDatabasePath):
        promptText:str = rules.BuildGeminiSummaryPrompt(marketSnapshots, tradingDate, targetDatabasePath)
        generatedSummary:str | None = None
        try:
            generatedSummary = generateSummaryCallback(promptText)
        except notifier.GeminiGenerationError as err:
            print(f"Warning: Gemini AI summary skipped due to error: {err}")
        if generatedSummary is not None and generatedSummary.strip() != '':
            geminiEmbed:dict[str, object] = rules.BuildGeminiSummaryEmbed(generatedSummary, tradingDate)
            sendEmbedCallback(mainChannelId, geminiEmbed)
            if persistState:
                database.RecordSentAlert(tradingDate, rules.dailySummarySymbol, rules.geminiSummaryAlertKey, targetDatabasePath)
            sentGeminiSummaries = 1
    cycleCounts:dict[str, int] = {
        'companyPosts': sentCompanyPosts,
        'actionAlerts': sentActionAlerts,
        'dailySummary': sentDailySummaries,
        'aiSummary': sentGeminiSummaries,
    }
    return cycleCounts


def Main() -> None:
    isDryRun:bool = '--dry-run' in sys.argv
    forceGeminiSummary:bool = '--ai-now' in sys.argv
    currentMoment:datetime.datetime = GetCurrentMaldivesTime()
    tradingDate:str = currentMoment.strftime('%Y-%m-%d')
    isAfterClose:bool = IsAfterTradingClose(currentMoment)
    marketSnapshots:list[dict[str, float | str]] = scraper.ScrapeMarketData()
    activeSender:collections.abc.Callable[[str, dict[str, object]], None] = DryRunSendEmbed if isDryRun else notifier.SendChannelEmbed
    cycleCounts:dict[str, int] = ProcessMarketSnapshots(marketSnapshots, tradingDate, isAfterClose, activeSender, config.databasePath, notifier.GenerateGeminiSummary, forceGeminiSummary, not isDryRun)
    print(f"Completed MSE monitor cycle for {tradingDate}: companyPosts={cycleCounts['companyPosts']}, actionAlerts={cycleCounts['actionAlerts']}, dailySummary={cycleCounts['dailySummary']}, aiSummary={cycleCounts['aiSummary']}")


if __name__ == '__main__':
    Main()

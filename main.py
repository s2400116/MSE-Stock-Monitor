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


def HandleScraperFailure(errorMessage:str, tradingDate:str, persistState:bool = True, sendEmbedCallback:collections.abc.Callable[[str, dict[str, object]], None] = notifier.SendChannelEmbed, targetDatabasePath:str = database.databasePath) -> bool:
    database.InitializeDatabase(targetDatabasePath)
    if database.HasSentAlert(tradingDate, rules.dailySummarySymbol, rules.scraperErrorAlertKey, targetDatabasePath):
        return False
    errorEmbed:dict[str, object] = rules.BuildScraperErrorEmbed(errorMessage, tradingDate)
    mainChannelId:str = config.channelIds['MAIN']
    try:
        sendEmbedCallback(mainChannelId, errorEmbed)
    except notifier.DiscordNotificationError as err:
        print(f"Warning: Failed to send scraper error alert to Discord: {err}")
        return False
    if persistState:
        database.RecordSentAlert(tradingDate, rules.dailySummarySymbol, rules.scraperErrorAlertKey, targetDatabasePath)
    return True


def FormatEmbedLines(channelLabel:str, embedPayload:dict[str, object]) -> list[str]:
    """Format a Discord embed payload into readable plain-text lines for commit messages."""
    lines:list[str] = []
    titleText:str = str(embedPayload.get('title', '')).strip()
    lines.append(f"[{channelLabel}] {titleText}" if titleText != '' else f"[{channelLabel}]")
    descriptionText:str = str(embedPayload.get('description', '')).strip()
    if descriptionText != '':
        lines.append(descriptionText)
    fieldsObj:object = embedPayload.get('fields')
    if isinstance(fieldsObj, list):
        fieldItem:object
        for fieldItem in fieldsObj:
            if isinstance(fieldItem, dict):
                fieldName:str = str(fieldItem.get('name', '')).strip()
                fieldValue:str = str(fieldItem.get('value', '')).strip()
                if fieldName != '' or fieldValue != '':
                    if '\n' in fieldValue:
                        lines.append(f"- {fieldName}:")
                        valueLine:str
                        for valueLine in fieldValue.splitlines():
                            lines.append(f"  {valueLine}")
                    else:
                        lines.append(f"- {fieldName}: {fieldValue}")
    footerObj:object = embedPayload.get('footer')
    if isinstance(footerObj, dict):
        footerText:str = str(footerObj.get('text', '')).strip()
        if footerText != '':
            lines.append(f"({footerText})")
    return lines


def BuildCommitMessage(tradingDate:str, currentMoment:datetime.datetime, isAfterClose:bool, cycleCounts:dict[str, int], sentMessages:list[tuple[str, dict[str, object]]], marketSnapshots:list[dict[str, float | str]]) -> str:
    """Build a descriptive git commit title and body summarizing the run and Discord posts."""
    summaryParts:list[str] = []
    if cycleCounts.get('companyPosts', 0) > 0:
        summaryParts.append(f"{cycleCounts['companyPosts']} company")
    if cycleCounts.get('actionAlerts', 0) > 0:
        summaryParts.append(f"{cycleCounts['actionAlerts']} alert")
    if cycleCounts.get('immediateSuggestion', 0) > 0:
        summaryParts.append(f"{cycleCounts['immediateSuggestion']} imm-ai")
    if cycleCounts.get('dailySummary', 0) > 0:
        summaryParts.append("summary")
    if cycleCounts.get('aiSummary', 0) > 0:
        summaryParts.append("ai")
    if cycleCounts.get('eodSuggestion', 0) > 0:
        summaryParts.append("eod-ai")
    if cycleCounts.get('monthlySuggestion', 0) > 0:
        summaryParts.append("monthly-ai")
    summaryDetail:str = ', '.join(summaryParts) if len(summaryParts) > 0 else 'quiet sync'
    commitTitle:str = f"chore(db): update mse_tracker.db — {tradingDate} ({summaryDetail}) [skip ci]"
    marketPhase:str = 'After Close' if isAfterClose else 'Intraday'
    bodyLines:list[str] = [
        f"Run Time: {currentMoment.strftime('%Y-%m-%d %H:%M:%S')} MVT ({marketPhase})",
        f"Counts: companyPosts={cycleCounts.get('companyPosts', 0)}, actionAlerts={cycleCounts.get('actionAlerts', 0)}, immediateSuggestion={cycleCounts.get('immediateSuggestion', 0)}, dailySummary={cycleCounts.get('dailySummary', 0)}, aiSummary={cycleCounts.get('aiSummary', 0)}, eodSuggestion={cycleCounts.get('eodSuggestion', 0)}, monthlySuggestion={cycleCounts.get('monthlySuggestion', 0)}",
    ]
    if len(sentMessages) > 0:
        bodyLines.append("")
        bodyLines.append("=== Discord Messages Sent ===")
        channelLabel:str
        embedPayload:dict[str, object]
        for channelLabel, embedPayload in sentMessages:
            bodyLines.append("")
            bodyLines.extend(FormatEmbedLines(channelLabel, embedPayload))
    else:
        bodyLines.append("")
        bodyLines.append("No Discord messages sent in this cycle.")
        if len(marketSnapshots) > 0:
            bodyLines.append("")
            bodyLines.append("=== Scraped Market Snapshot ===")
            snapshotRow:dict[str, float | str]
            for snapshotRow in marketSnapshots:
                symbolText:str = str(snapshotRow['symbol'])
                lastPrice:float = float(snapshotRow['lastPrice'])
                percentChange:float = float(snapshotRow['pctChange'])
                volumeCount:int = int(round(float(snapshotRow['volume'])))
                bodyLines.append(f"- {symbolText}: MVR {lastPrice:,.2f} ({percentChange:+.2f}%) | Vol {volumeCount:,}")
    return f"{commitTitle}\n\n" + '\n'.join(bodyLines) + '\n'


def InvokeGeminiCallback(promptText:str, generateSummaryCallback:collections.abc.Callable[[str], tuple[str, str] | str | None], contextLabel:str) -> tuple[str, str]:
    generationOutcome:tuple[str, str] | str | None = None
    try:
        generationOutcome = generateSummaryCallback(promptText)
    except notifier.GeminiGenerationError as err:
        print(f"Warning: {contextLabel} skipped due to error: {err}")
        return ('', config.geminiModelName)
    generatedText:str = ''
    usedModelName:str = config.geminiModelName
    if isinstance(generationOutcome, tuple):
        generatedText = generationOutcome[0]
        usedModelName = generationOutcome[1]
    elif isinstance(generationOutcome, str):
        generatedText = generationOutcome
    return (generatedText, usedModelName)


def ProcessMarketSnapshots(marketSnapshots:list[dict[str, float | str]], tradingDate:str, isAfterClose:bool, sendEmbedCallback:collections.abc.Callable[[str, dict[str, object]], None] = notifier.SendChannelEmbed, targetDatabasePath:str = database.databasePath, generateSummaryCallback:collections.abc.Callable[[str], tuple[str, str] | str | None] = notifier.GenerateGeminiSummaryWithModel, forceGeminiSummary:bool = False, persistState:bool = True, forceDailySummary:bool = False, sentMessagesLog:list[tuple[str, dict[str, object]]] | None = None, forceMonthlySuggestion:bool = False, forceEndOfDaySuggestion:bool = False, forceImmediateSuggestion:bool = False) -> dict[str, int]:
    database.InitializeDatabase(targetDatabasePath)
    snapshotRow:dict[str, float | str]
    if persistState:
        for snapshotRow in marketSnapshots:
            symbolText:str = str(snapshotRow['symbol'])
            lastPrice:float = float(snapshotRow['lastPrice'])
            percentChange:float = float(snapshotRow['pctChange'])
            volumeCount:int = int(round(float(snapshotRow['volume'])))
            database.LogPriceIfChanged(tradingDate, symbolText, lastPrice, percentChange, volumeCount, targetDatabasePath=targetDatabasePath)
        database.PruneOldPriceLogs(database.defaultLogRetentionDays, tradingDate, targetDatabasePath)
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
        if sentMessagesLog is not None:
            sentMessagesLog.append((f"#{updateChannelKey.lower()}", updateEmbed))
        if persistState:
            database.SaveLastPostedState(updateSymbol, float(str(updateItem['lastPrice'])), int(str(updateItem['volume'])), tradingDate, targetDatabasePath)
            if bool(updateItem['markEndOfDaySent']):
                database.RecordSentAlert(tradingDate, updateSymbol, rules.endOfDayCompanyAlertKey, targetDatabasePath)
        sentCompanyPosts = sentCompanyPosts + 1
    sentActionAlerts:int = 0
    mainChannelId:str = config.channelIds['MAIN']
    aiSuggestionsChannelId:str = config.channelIds['AI-SUGGESTIONS']
    alertItem:dict[str, object]
    for alertItem in immediateAlerts:
        alertSymbol:str = str(alertItem['symbol'])
        alertKey:str = str(alertItem['alertKey'])
        alertEmbed:dict[str, object] = dict(alertItem['embed']) if isinstance(alertItem['embed'], dict) else {}
        sendEmbedCallback(mainChannelId, alertEmbed)
        if sentMessagesLog is not None:
            sentMessagesLog.append(('#summary-and-actions', alertEmbed))
        if persistState:
            database.RecordSentAlert(tradingDate, alertSymbol, alertKey, targetDatabasePath)
        sentActionAlerts = sentActionAlerts + 1
    sentImmediateSuggestions:int = 0
    immediateCandidates:list[dict[str, object]] = rules.IdentifyImmediateActionCandidates(marketSnapshots, immediateAlerts, tradingDate, targetDatabasePath, forceImmediateSuggestion)
    candidateInfo:dict[str, object]
    for candidateInfo in immediateCandidates:
        candidateSymbol:str = str(candidateInfo['symbol'])
        candidateOwnedShares:float = float(str(candidateInfo.get('ownedShares', 0.0)))
        immediatePrompt:str = rules.BuildImmediateSuggestionPrompt(candidateInfo, tradingDate, targetDatabasePath)
        immediateText:str
        immediateModel:str
        immediateText, immediateModel = InvokeGeminiCallback(immediatePrompt, generateSummaryCallback, f"Immediate AI suggestion for {candidateSymbol}")
        parsedImmediate:dict[str, object] | None = rules.ParseAiSuggestionJson(immediateText)
        if parsedImmediate is not None:
            decidedAction:str = str(parsedImmediate.get('action', 'SKIP')).strip().upper()
            if decidedAction == 'SKIP':
                if persistState:
                    database.RecordSentAlert(tradingDate, candidateSymbol, rules.immediateSuggestionAlertKey, targetDatabasePath)
            elif decidedAction == 'BUY' or (decidedAction == 'SELL' and candidateOwnedShares > 0.0):
                immediateEmbed:dict[str, object] = rules.BuildImmediateSuggestionEmbed(parsedImmediate, candidateSymbol, tradingDate, immediateModel)
                sendEmbedCallback(aiSuggestionsChannelId, immediateEmbed)
                if sentMessagesLog is not None:
                    sentMessagesLog.append(('#ai-suggestions', immediateEmbed))
                if persistState:
                    database.RecordSentAlert(tradingDate, candidateSymbol, rules.immediateSuggestionAlertKey, targetDatabasePath)
                sentImmediateSuggestions = sentImmediateSuggestions + 1
            elif decidedAction == 'SELL' and candidateOwnedShares <= 0.0:
                print(f"Warning: Suppressed invalid SELL suggestion for unowned ticker {candidateSymbol}.")
                if persistState:
                    database.RecordSentAlert(tradingDate, candidateSymbol, rules.immediateSuggestionAlertKey, targetDatabasePath)
    sentDailySummaries:int = 0
    dailySummaryAction:dict[str, object] | None = rules.EvaluateDailySummary(marketSnapshots, tradingDate, isAfterClose, targetDatabasePath, forceDailySummary)
    if dailySummaryAction is not None:
        summaryEmbed:dict[str, object] = dict(dailySummaryAction['embed']) if isinstance(dailySummaryAction['embed'], dict) else {}
        sendEmbedCallback(mainChannelId, summaryEmbed)
        if sentMessagesLog is not None:
            sentMessagesLog.append(('#summary-and-actions', summaryEmbed))
        if persistState:
            database.RecordSentAlert(tradingDate, rules.dailySummarySymbol, rules.dailySummaryAlertKey, targetDatabasePath)
        sentDailySummaries = 1
    sentGeminiSummaries:int = 0
    if rules.ShouldSendGeminiSummary(tradingDate, isAfterClose, forceGeminiSummary, targetDatabasePath):
        promptText:str = rules.BuildGeminiSummaryPrompt(marketSnapshots, tradingDate, targetDatabasePath)
        generatedSummary:str
        usedModelName:str
        generatedSummary, usedModelName = InvokeGeminiCallback(promptText, generateSummaryCallback, "Gemini AI summary")
        if generatedSummary.strip() != '':
            geminiEmbed:dict[str, object] = rules.BuildGeminiSummaryEmbed(generatedSummary, tradingDate, usedModelName)
            sendEmbedCallback(mainChannelId, geminiEmbed)
            if sentMessagesLog is not None:
                sentMessagesLog.append(('#summary-and-actions', geminiEmbed))
            if persistState:
                database.RecordSentAlert(tradingDate, rules.dailySummarySymbol, rules.geminiSummaryAlertKey, targetDatabasePath)
            sentGeminiSummaries = 1
    sentEndOfDaySuggestions:int = 0
    if rules.ShouldSendEndOfDaySuggestion(tradingDate, isAfterClose, forceEndOfDaySuggestion, targetDatabasePath):
        eodPrompt:str = rules.BuildEndOfDaySuggestionPrompt(marketSnapshots, tradingDate, targetDatabasePath)
        eodText:str
        eodModel:str
        eodText, eodModel = InvokeGeminiCallback(eodPrompt, generateSummaryCallback, "Gemini End-of-Day suggestion")
        parsedEod:dict[str, object] | None = rules.ParseAiSuggestionJson(eodText)
        if parsedEod is not None:
            eodAction:str = str(parsedEod.get('action', 'SKIP')).strip().upper()
            if eodAction == 'SKIP':
                if persistState:
                    database.RecordSentAlert(tradingDate, rules.dailySummarySymbol, rules.endOfDaySuggestionAlertKey, targetDatabasePath)
            elif eodAction == 'SUGGEST':
                eodEmbed:dict[str, object] = rules.BuildEndOfDaySuggestionEmbed(parsedEod, tradingDate, eodModel)
                sendEmbedCallback(aiSuggestionsChannelId, eodEmbed)
                if sentMessagesLog is not None:
                    sentMessagesLog.append(('#ai-suggestions', eodEmbed))
                if persistState:
                    database.RecordSentAlert(tradingDate, rules.dailySummarySymbol, rules.endOfDaySuggestionAlertKey, targetDatabasePath)
                sentEndOfDaySuggestions = 1
    sentMonthlySuggestions:int = 0
    if rules.ShouldSendMonthlySuggestion(tradingDate, forceMonthlySuggestion, targetDatabasePath):
        monthlyPrompt:str = rules.BuildMonthlySuggestionPrompt(marketSnapshots, tradingDate, targetDatabasePath)
        monthlyText:str
        monthlyModel:str
        monthlyText, monthlyModel = InvokeGeminiCallback(monthlyPrompt, generateSummaryCallback, "Gemini Monthly suggestion")
        parsedMonthly:dict[str, object] | None = rules.ParseAiSuggestionJson(monthlyText)
        if parsedMonthly is not None and str(parsedMonthly.get('action', 'SUGGEST')).strip().upper() != 'SKIP':
            monthlyEmbed:dict[str, object] = rules.BuildMonthlySuggestionEmbed(parsedMonthly, tradingDate, monthlyModel)
            sendEmbedCallback(aiSuggestionsChannelId, monthlyEmbed)
            if sentMessagesLog is not None:
                sentMessagesLog.append(('#ai-suggestions', monthlyEmbed))
            if persistState:
                monthAnchorDate:str = rules.GetMonthAnchorDate(tradingDate)
                database.RecordSentAlert(monthAnchorDate, rules.dailySummarySymbol, rules.monthlySuggestionAlertKey, targetDatabasePath)
            sentMonthlySuggestions = 1
    cycleCounts:dict[str, int] = {
        'companyPosts': sentCompanyPosts,
        'actionAlerts': sentActionAlerts,
        'immediateSuggestion': sentImmediateSuggestions,
        'dailySummary': sentDailySummaries,
        'aiSummary': sentGeminiSummaries,
        'eodSuggestion': sentEndOfDaySuggestions,
        'monthlySuggestion': sentMonthlySuggestions,
    }
    return cycleCounts


def GetCommitMessageFileArg(argvList:list[str]) -> str | None:
    if '--commit-msg-file' in argvList:
        flagIndex:int = argvList.index('--commit-msg-file')
        if flagIndex + 1 < len(argvList):
            return argvList[flagIndex + 1]
    return None


def Main() -> None:
    isDryRun:bool = '--dry-run' in sys.argv
    forceGeminiSummary:bool = '--ai-now' in sys.argv
    forceDailySummary:bool = '--summary-now' in sys.argv
    forceMonthlySuggestion:bool = '--monthly-now' in sys.argv
    forceEndOfDaySuggestion:bool = '--eod-suggestion-now' in sys.argv
    forceImmediateSuggestion:bool = '--immediate-now' in sys.argv
    commitMessagePath:str | None = GetCommitMessageFileArg(sys.argv)
    currentMoment:datetime.datetime = GetCurrentMaldivesTime()
    tradingDate:str = currentMoment.strftime('%Y-%m-%d')
    isAfterClose:bool = IsAfterTradingClose(currentMoment)
    activeSender:collections.abc.Callable[[str, dict[str, object]], None] = DryRunSendEmbed if isDryRun else notifier.SendChannelEmbed
    marketSnapshots:list[dict[str, float | str]] = []
    try:
        marketSnapshots = scraper.ScrapeMarketData()
    except scraper.ScraperLayoutError as err:
        print(f"Error: MSE scraper failed: {err}")
        sentErrorAlert:bool = HandleScraperFailure(str(err), tradingDate, not isDryRun, activeSender, config.databasePath)
        if commitMessagePath is not None and not isDryRun:
            errorNote:str = "Scraper error alert sent to #summary-and-actions." if sentErrorAlert else "Scraper error (alert already sent today or failed)."
            with open(commitMessagePath, 'w', encoding='utf-8') as f:
                f.write(f"chore(db): update mse_tracker.db — {tradingDate} (scraper error) [skip ci]\n\nRun Time: {currentMoment.strftime('%Y-%m-%d %H:%M:%S')} MVT\n{errorNote}\nError: {err}\n")
        sys.exit(1)
    sentMessagesLog:list[tuple[str, dict[str, object]]] = []
    cycleCounts:dict[str, int] = ProcessMarketSnapshots(marketSnapshots, tradingDate, isAfterClose, activeSender, config.databasePath, notifier.GenerateGeminiSummaryWithModel, forceGeminiSummary, not isDryRun, forceDailySummary, sentMessagesLog, forceMonthlySuggestion, forceEndOfDaySuggestion, forceImmediateSuggestion)
    if commitMessagePath is not None and not isDryRun:
        commitMessageText:str = BuildCommitMessage(tradingDate, currentMoment, isAfterClose, cycleCounts, sentMessagesLog, marketSnapshots)
        with open(commitMessagePath, 'w', encoding='utf-8') as f:
            f.write(commitMessageText)
    print(f"Completed MSE monitor cycle for {tradingDate}: companyPosts={cycleCounts['companyPosts']}, actionAlerts={cycleCounts['actionAlerts']}, immediateSuggestion={cycleCounts['immediateSuggestion']}, dailySummary={cycleCounts['dailySummary']}, aiSummary={cycleCounts['aiSummary']}, eodSuggestion={cycleCounts['eodSuggestion']}, monthlySuggestion={cycleCounts['monthlySuggestion']}")


if __name__ == '__main__':
    Main()

import math
import config, database

exhaustionGainThreshold:float = 1.09
stallMaximumPercentChange:float = 9.5
marketRadarThreshold:float = 8.0
endOfDayCompanyAlertKey:str = 'eod_company_post'
dailySummarySymbol:str = 'ALL'
dailySummaryAlertKey:str = 'daily_summary'
geminiSummaryAlertKey:str = 'ai_daily_summary'
scraperErrorAlertKey:str = 'scraper_layout_error'
maximumEmbedDescriptionLength:int = 3900
defaultTrendHistoryDays:int = 5
embedColorPositive:int = 1483594
embedColorNegative:int = 14427686
embedColorNeutral:int = 2450411
embedColorAlert:int = 14251782
embedColorSummary:int = 5195493
embedColorGeminiSummary:int = 9662683


def CalculateBuyPower(cashMvr:float, sharePrice:float, feeRate:float = 0.02) -> int:
    if cashMvr <= 0.0 or sharePrice <= 0.0 or feeRate < 0.0:
        return 0
    unitCostWithFee:float = sharePrice * (1.0 + feeRate)
    affordableShares:int = int(math.floor((cashMvr + 1e-9) / unitCostWithFee))
    return affordableShares


def CalculateOrderBand(lastPrice:float) -> tuple[float, float]:
    lowerBand:float = round(lastPrice * 0.90, 2)
    upperBand:float = round(lastPrice * 1.10, 2)
    return (lowerBand, upperBand)


def FormatBidOrAsk(priceValue:float, quantityValue:float = 0.0) -> str:
    if priceValue <= 0.0:
        return "N/A"
    quantityCount:int = int(round(quantityValue))
    if quantityCount > 0:
        return f"MVR {priceValue:,.2f} ({quantityCount:,} shares)"
    return f"MVR {priceValue:,.2f}"


def FormatSignedPercent(percentValue:float) -> str:
    if percentValue == 0.0:
        return "0.00%"
    return f"{percentValue:+.2f}%"


def BuildLadderGapText(lastPrice:float, baselinePrice:float, ownedShares:float) -> str:
    if baselinePrice <= 0.0:
        return "Baseline price not configured."
    remainingLines:list[str] = []
    multiplier:float
    for multiplier in config.ladderMultipliers:
        targetPrice:float = round(baselinePrice * multiplier, 2)
        if targetPrice > lastPrice:
            perShareGap:float = round(targetPrice - lastPrice, 2)
            totalPositionGap:float = round(perShareGap * ownedShares, 2)
            remainingLines.append(f"{multiplier:.2f}x (MVR {targetPrice:,.2f}): +MVR {perShareGap:,.2f}/share (+MVR {totalPositionGap:,.2f} total)")
    if len(remainingLines) == 0:
        return "All ladder targets reached."
    return '\n'.join(remainingLines)


def BuildCompanyEmbed(snapshotRow:dict[str, float | str], tradingDate:str, isEndOfDay:bool = False) -> dict[str, object]:
    symbolText:str = str(snapshotRow['symbol'])
    lastPrice:float = float(snapshotRow['lastPrice'])
    percentChange:float = float(snapshotRow['pctChange'])
    volumeCount:int = int(round(float(snapshotRow['volume'])))
    bestBid:float = float(snapshotRow['bestBid'])
    bestAsk:float = float(snapshotRow['bestAsk'])
    bestBidQuantity:float = float(snapshotRow.get('bestBidQuantity', 0.0))
    bestAskQuantity:float = float(snapshotRow.get('bestAskQuantity', 0.0))
    orderBand:tuple[float, float] = CalculateOrderBand(lastPrice)
    lowerBand:float = orderBand[0]
    upperBand:float = orderBand[1]
    embedColor:int = embedColorNeutral
    if percentChange > 0.0:
        embedColor = embedColorPositive
    elif percentChange < 0.0:
        embedColor = embedColorNegative
    titleText:str = f"{symbolText} — End-of-Day Close" if isEndOfDay else f"{symbolText} — Market Update"
    bidDisplay:str = FormatBidOrAsk(bestBid, bestBidQuantity)
    askDisplay:str = FormatBidOrAsk(bestAsk, bestAskQuantity)
    embedFields:list[dict[str, object]] = [
        {'name': "Last Price", 'value': f"MVR {lastPrice:,.2f}", 'inline': True},
        {'name': "Daily % Change", 'value': FormatSignedPercent(percentChange), 'inline': True},
        {'name': "Volume", 'value': f"{volumeCount:,}", 'inline': True},
        {'name': "Best Bid / Ask", 'value': f"{bidDisplay} / {askDisplay}", 'inline': True},
        {'name': "Active MSE ±10% Order Band", 'value': f"MVR {lowerBand:,.2f} to MVR {upperBand:,.2f}", 'inline': True},
    ]
    stockSetting:dict[str, float] = config.stockConfigs.get(symbolText, {'baselinePrice': 0.0, 'ownedShares': 0.0})
    ownedShares:float = stockSetting['ownedShares']
    baselinePrice:float = stockSetting['baselinePrice']
    if ownedShares > 0.0:
        positionValue:float = round(ownedShares * lastPrice, 2)
        ladderGapSummary:str = BuildLadderGapText(lastPrice, baselinePrice, ownedShares)
        embedFields.append({'name': "Current Position Value", 'value': f"MVR {positionValue:,.2f} ({ownedShares:g} shares)", 'inline': False})
        embedFields.append({'name': "Remaining Ladder Targets (1.50x / 1.75x / 2.00x)", 'value': ladderGapSummary, 'inline': False})
    embedPayload:dict[str, object] = {
        'title': titleText,
        'color': embedColor,
        'fields': embedFields,
        'footer': {'text': f"Trading Date: {tradingDate} • Maldives Stock Exchange"},
    }
    return embedPayload


def EvaluateCompanyUpdates(marketSnapshots:list[dict[str, float | str]], tradingDate:str, isEndOfDay:bool = False, targetDatabasePath:str = database.databasePath) -> list[dict[str, object]]:
    pendingUpdates:list[dict[str, object]] = []
    snapshotRow:dict[str, float | str]
    for snapshotRow in marketSnapshots:
        symbolText:str = str(snapshotRow['symbol'])
        lastPrice:float = float(snapshotRow['lastPrice'])
        volumeCount:int = int(round(float(snapshotRow['volume'])))
        previousState:dict[str, float | int | str] | None = database.GetLastPostedState(symbolText, targetDatabasePath)
        hasPriceOrVolumeChange:bool = True
        if previousState is not None:
            previousPrice:float = float(previousState['lastPrice'])
            previousVolume:int = int(previousState['volume'])
            hasPriceOrVolumeChange = round(previousPrice, 4) != round(lastPrice, 4) or previousVolume != volumeCount
        needsEndOfDayPost:bool = isEndOfDay and not database.HasSentAlert(tradingDate, symbolText, endOfDayCompanyAlertKey, targetDatabasePath)
        if hasPriceOrVolumeChange or needsEndOfDayPost:
            embedPayload:dict[str, object] = BuildCompanyEmbed(snapshotRow, tradingDate, isEndOfDay)
            updateAction:dict[str, object] = {
                'symbol': symbolText,
                'channelKey': symbolText,
                'lastPrice': lastPrice,
                'volume': volumeCount,
                'tradingDate': tradingDate,
                'markEndOfDaySent': isEndOfDay,
                'embed': embedPayload,
            }
            pendingUpdates.append(updateAction)
    return pendingUpdates


def FindRecentPriorCloses(symbolText:str, tradingDate:str, maximumDays:int = defaultTrendHistoryDays, targetDatabasePath:str = database.databasePath) -> list[dict[str, str | float]]:
    fetchedCloses:list[dict[str, str | float]] = database.GetRecentDailyCloses(symbolText, maximumDays + 2, targetDatabasePath)
    priorCloses:list[dict[str, str | float]] = []
    closeRecord:dict[str, str | float]
    for closeRecord in fetchedCloses:
        if str(closeRecord['tradingDate']) < tradingDate:
            priorCloses.append(closeRecord)
            if len(priorCloses) >= maximumDays:
                break
    return priorCloses


def FindPreviousTradingClose(symbolText:str, tradingDate:str, targetDatabasePath:str = database.databasePath) -> dict[str, str | float] | None:
    priorCloses:list[dict[str, str | float]] = FindRecentPriorCloses(symbolText, tradingDate, 1, targetDatabasePath)
    if len(priorCloses) == 0:
        return None
    return priorCloses[0]


def BuildActionAlertEmbed(titleText:str, descriptionText:str, tradingDate:str, embedColor:int = embedColorAlert) -> dict[str, object]:
    embedPayload:dict[str, object] = {
        'title': titleText,
        'description': descriptionText,
        'color': embedColor,
        'footer': {'text': f"Trading Date: {tradingDate} • MSE Immediate Action Alert"},
    }
    return embedPayload


def BuildScraperErrorEmbed(errorMessage:str, tradingDate:str) -> dict[str, object]:
    cleanedMessage:str = errorMessage.strip()
    if len(cleanedMessage) > maximumEmbedDescriptionLength:
        cleanedMessage = f"{cleanedMessage[:maximumEmbedDescriptionLength - 3]}..."
    embedPayload:dict[str, object] = {
        'title': f"MSE Scraper Alert — {tradingDate}",
        'description': f"Failed to parse or reach stockexchange.mv/insights:\n{cleanedMessage}",
        'color': embedColorNegative,
        'footer': {'text': f"Trading Date: {tradingDate} • Deduplicated once per day"},
    }
    return embedPayload


def EvaluateImmediateAlerts(marketSnapshots:list[dict[str, float | str]], tradingDate:str, targetDatabasePath:str = database.databasePath) -> list[dict[str, object]]:
    pendingAlerts:list[dict[str, object]] = []
    snapshotRow:dict[str, float | str]
    for snapshotRow in marketSnapshots:
        symbolText:str = str(snapshotRow['symbol'])
        lastPrice:float = float(snapshotRow['lastPrice'])
        percentChange:float = float(snapshotRow['pctChange'])
        volumeCount:int = int(round(float(snapshotRow['volume'])))
        stockSetting:dict[str, float] = config.stockConfigs.get(symbolText, {'baselinePrice': 0.0, 'ownedShares': 0.0})
        baselinePrice:float = stockSetting['baselinePrice']
        ownedShares:float = stockSetting['ownedShares']
        orderBand:tuple[float, float] = CalculateOrderBand(lastPrice)
        lowerBand:float = orderBand[0]
        upperBand:float = orderBand[1]
        if ownedShares > 0.0 and baselinePrice > 0.0 and lastPrice > 0.0:
            tierIndex:int
            multiplier:float
            for tierIndex, multiplier in enumerate(config.ladderMultipliers):
                tierNumber:int = tierIndex + 1
                targetPrice:float = round(baselinePrice * multiplier, 2)
                tierAlertKey:str = f'tier_{tierNumber}_unlock'
                if lowerBand <= targetPrice <= upperBand and not database.HasSentAlert(tradingDate, symbolText, tierAlertKey, targetDatabasePath):
                    tierTitle:str = f"Action Alert: {symbolText} Tier {tierNumber} ({multiplier:.2f}x) Band Unlocked"
                    tierDescription:str = (
                        f"{symbolText} at MVR {lastPrice:,.2f} has an active +10% upper order band of MVR {upperBand:,.2f}, "
                        f"unlocking limit sell placement for Tier {tierNumber} ({multiplier:.2f}x) at MVR {targetPrice:,.2f} "
                        f"({ownedShares:g} owned shares)."
                    )
                    pendingAlerts.append({
                        'symbol': symbolText,
                        'channelKey': 'MAIN',
                        'alertKey': tierAlertKey,
                        'tradingDate': tradingDate,
                        'embed': BuildActionAlertEmbed(tierTitle, tierDescription, tradingDate),
                    })
            if volumeCount > 0:
                exhaustionTargetPrice:float = round(baselinePrice * (1.0 + exhaustionGainThreshold), 2)
                previousClose:dict[str, str | float] | None = FindPreviousTradingClose(symbolText, tradingDate, targetDatabasePath)
                previousReachedExhaustion:bool = previousClose is not None and float(previousClose['closePrice']) >= exhaustionTargetPrice
                if lastPrice >= exhaustionTargetPrice or previousReachedExhaustion:
                    gainRatio:float = (lastPrice - baselinePrice) / baselinePrice
                    gainPercentDisplay:float = gainRatio * 100.0
                    hasPreviousStallOrDown:bool = previousClose is not None and float(previousClose['dailyPercentChange']) <= stallMaximumPercentChange
                    if hasPreviousStallOrDown and percentChange <= stallMaximumPercentChange:
                        exitAlertKey:str = 'ladder_exit_alert'
                        if not database.HasSentAlert(tradingDate, symbolText, exitAlertKey, targetDatabasePath):
                            previousPercent:float = float(previousClose['dailyPercentChange']) if previousClose is not None else 0.0
                            exitTitle:str = f"Momentum Exhaustion: {symbolText} Ladder Exit Alert"
                            exitDescription:str = (
                                f"{symbolText} reached the +109% exhaustion zone (current MVR {lastPrice:,.2f}, +{gainPercentDisplay:.2f}% vs baseline MVR {baselinePrice:,.2f}) "
                                f"and logged 2 consecutive stalled/down closes ({FormatSignedPercent(previousPercent)}, {FormatSignedPercent(percentChange)})."
                            )
                            pendingAlerts.append({
                                'symbol': symbolText,
                                'channelKey': 'MAIN',
                                'alertKey': exitAlertKey,
                                'tradingDate': tradingDate,
                                'embed': BuildActionAlertEmbed(exitTitle, exitDescription, tradingDate, embedColorNegative),
                            })
                    elif lastPrice >= exhaustionTargetPrice and 0.0 < percentChange <= stallMaximumPercentChange:
                        trimAlertKey:str = 'partial_trim_alert'
                        if not database.HasSentAlert(tradingDate, symbolText, trimAlertKey, targetDatabasePath):
                            trimTitle:str = f"Momentum Exhaustion: {symbolText} Partial Trim Alert"
                            trimDescription:str = (
                                f"{symbolText} is up +{gainPercentDisplay:.2f}% over baseline (MVR {lastPrice:,.2f} vs MVR {baselinePrice:,.2f}) "
                                f"and stalled below the +10% band today ({FormatSignedPercent(percentChange)})."
                            )
                            pendingAlerts.append({
                                'symbol': symbolText,
                                'channelKey': 'MAIN',
                                'alertKey': trimAlertKey,
                                'tradingDate': tradingDate,
                                'embed': BuildActionAlertEmbed(trimTitle, trimDescription, tradingDate),
                            })
        if volumeCount > 0 and abs(percentChange) >= marketRadarThreshold:
            radarAlertKey:str = 'market_radar'
            if not database.HasSentAlert(tradingDate, symbolText, radarAlertKey, targetDatabasePath):
                radarColor:int = embedColorPositive if percentChange > 0.0 else embedColorNegative
                radarTitle:str = f"Market Radar: {symbolText} {FormatSignedPercent(percentChange)}"
                radarDescription:str = (
                    f"{symbolText} moved {FormatSignedPercent(percentChange)} to MVR {lastPrice:,.2f} "
                    f"on volume of {volumeCount:,} shares."
                )
                pendingAlerts.append({
                    'symbol': symbolText,
                    'channelKey': 'MAIN',
                    'alertKey': radarAlertKey,
                    'tradingDate': tradingDate,
                    'embed': BuildActionAlertEmbed(radarTitle, radarDescription, tradingDate, radarColor),
                })
    return pendingAlerts


def BuildDailySummaryEmbed(marketSnapshots:list[dict[str, float | str]], tradingDate:str) -> dict[str, object]:
    snapshotLines:list[str] = []
    holdingLines:list[str] = []
    buyPowerLines:list[str] = []
    totalPortfolioValue:float = 0.0
    snapshotRow:dict[str, float | str]
    for snapshotRow in marketSnapshots:
        symbolText:str = str(snapshotRow['symbol'])
        lastPrice:float = float(snapshotRow['lastPrice'])
        percentChange:float = float(snapshotRow['pctChange'])
        volumeCount:int = int(round(float(snapshotRow['volume'])))
        snapshotLines.append(f"{symbolText}: MVR {lastPrice:,.2f} ({FormatSignedPercent(percentChange)}) | Vol {volumeCount:,}")
        stockSetting:dict[str, float] = config.stockConfigs.get(symbolText, {'baselinePrice': 0.0, 'ownedShares': 0.0})
        ownedShares:float = stockSetting['ownedShares']
        if ownedShares > 0.0:
            holdingValue:float = round(ownedShares * lastPrice, 2)
            totalPortfolioValue = round(totalPortfolioValue + holdingValue, 2)
            holdingLines.append(f"{symbolText}: {ownedShares:g} shares = MVR {holdingValue:,.2f}")
        affordableShares:int = CalculateBuyPower(config.monthlyBudgetMvr, lastPrice, config.feeRate)
        estimatedSpend:float = round(affordableShares * lastPrice * (1.0 + config.feeRate), 2)
        buyPowerLines.append(f"{symbolText}: {affordableShares:,} shares (MVR {estimatedSpend:,.2f})")
    portfolioSummaryText:str = f"Total: MVR {totalPortfolioValue:,.2f}"
    if len(holdingLines) > 0:
        holdingsJoined:str = '\n'.join(holdingLines)
        portfolioSummaryText = f"Total: MVR {totalPortfolioValue:,.2f}\n{holdingsJoined}"
    embedFields:list[dict[str, object]] = [
        {'name': "Portfolio Value", 'value': portfolioSummaryText, 'inline': False},
        {'name': f"Monthly Budget Buy Power (MVR {config.monthlyBudgetMvr:,.2f}, {config.feeRate * 100.0:.0f}% fee)", 'value': '\n'.join(buyPowerLines), 'inline': False},
    ]
    embedPayload:dict[str, object] = {
        'title': f"MSE Daily Closing Summary — {tradingDate}",
        'description': '\n'.join(snapshotLines),
        'color': embedColorSummary,
        'fields': embedFields,
        'footer': {'text': f"Trading Date: {tradingDate} • Maldives Stock Exchange"},
    }
    return embedPayload


def EvaluateDailySummary(marketSnapshots:list[dict[str, float | str]], tradingDate:str, isAfterClose:bool, targetDatabasePath:str = database.databasePath, forceSummary:bool = False) -> dict[str, object] | None:
    if not isAfterClose and not forceSummary:
        return None
    if database.HasSentAlert(tradingDate, dailySummarySymbol, dailySummaryAlertKey, targetDatabasePath):
        return None
    summaryAction:dict[str, object] = {
        'symbol': dailySummarySymbol,
        'channelKey': 'MAIN',
        'alertKey': dailySummaryAlertKey,
        'tradingDate': tradingDate,
        'embed': BuildDailySummaryEmbed(marketSnapshots, tradingDate),
    }
    return summaryAction


def ShouldSendGeminiSummary(tradingDate:str, isAfterClose:bool, forceSummary:bool = False, targetDatabasePath:str = database.databasePath) -> bool:
    if not isAfterClose and not forceSummary:
        return False
    return not database.HasSentAlert(tradingDate, dailySummarySymbol, geminiSummaryAlertKey, targetDatabasePath)


def FormatRecentCloseHistory(priorCloses:list[dict[str, str | float]]) -> str:
    if len(priorCloses) == 0:
        return "no prior closes logged"
    chronologicalCloses:list[dict[str, str | float]] = list(reversed(priorCloses))
    formattedEntries:list[str] = []
    closeItem:dict[str, str | float]
    for closeItem in chronologicalCloses:
        closeDateText:str = str(closeItem['tradingDate'])
        closePriceValue:float = float(closeItem['closePrice'])
        closePercentValue:float = float(closeItem['dailyPercentChange'])
        formattedEntries.append(f"{closeDateText}: MVR {closePriceValue:,.2f} ({FormatSignedPercent(closePercentValue)})")
    joinedHistory:str = ', '.join(formattedEntries)
    return f"recent {len(formattedEntries)}d closes [{joinedHistory}]"


def BuildGeminiSummaryPrompt(marketSnapshots:list[dict[str, float | str]], tradingDate:str, targetDatabasePath:str = database.databasePath) -> str:
    marketLines:list[str] = []
    portfolioLines:list[str] = []
    watchlistLines:list[str] = []
    totalPortfolioValue:float = 0.0
    snapshotRow:dict[str, float | str]
    for snapshotRow in marketSnapshots:
        symbolText:str = str(snapshotRow['symbol'])
        lastPrice:float = float(snapshotRow['lastPrice'])
        percentChange:float = float(snapshotRow['pctChange'])
        volumeCount:int = int(round(float(snapshotRow['volume'])))
        bestBid:float = float(snapshotRow['bestBid'])
        bestAsk:float = float(snapshotRow['bestAsk'])
        bestBidQuantity:float = float(snapshotRow.get('bestBidQuantity', 0.0))
        bestAskQuantity:float = float(snapshotRow.get('bestAskQuantity', 0.0))
        orderBand:tuple[float, float] = CalculateOrderBand(lastPrice)
        affordableShares:int = CalculateBuyPower(config.monthlyBudgetMvr, lastPrice, config.feeRate)
        priorCloses:list[dict[str, str | float]] = FindRecentPriorCloses(symbolText, tradingDate, defaultTrendHistoryDays, targetDatabasePath)
        historyNote:str = FormatRecentCloseHistory(priorCloses)
        marketLines.append(
            f"- {symbolText}: Last MVR {lastPrice:,.2f} ({FormatSignedPercent(percentChange)}), Vol {volumeCount:,}, "
            f"Bid {FormatBidOrAsk(bestBid, bestBidQuantity)} / Ask {FormatBidOrAsk(bestAsk, bestAskQuantity)}, "
            f"±10% Band MVR {orderBand[0]:,.2f}–{orderBand[1]:,.2f}, "
            f"BuyPower(MVR {config.monthlyBudgetMvr:,.2f})={affordableShares} shares, {historyNote}"
        )
        stockSetting:dict[str, float] = config.stockConfigs.get(symbolText, {'baselinePrice': 0.0, 'ownedShares': 0.0})
        baselinePrice:float = stockSetting['baselinePrice']
        ownedShares:float = stockSetting['ownedShares']
        if ownedShares > 0.0:
            holdingValue:float = round(ownedShares * lastPrice, 2)
            totalPortfolioValue = round(totalPortfolioValue + holdingValue, 2)
            gainPercent:float = ((lastPrice - baselinePrice) / baselinePrice * 100.0) if baselinePrice > 0.0 else 0.0
            tierTargetsText:str = BuildLadderGapText(lastPrice, baselinePrice, ownedShares).replace('\n', '; ')
            portfolioLines.append(
                f"- {symbolText}: {ownedShares:g} shares, Baseline MVR {baselinePrice:,.2f}, "
                f"Current Value MVR {holdingValue:,.2f} ({gainPercent:+.2f}% vs baseline), Remaining Ladder: {tierTargetsText}"
            )
        else:
            baselineDiffText:str = "no baseline"
            if baselinePrice > 0.0:
                baselineDeltaPercent:float = (lastPrice - baselinePrice) / baselinePrice * 100.0
                baselineDiffText = f"Baseline MVR {baselinePrice:,.2f} ({baselineDeltaPercent:+.2f}% vs baseline)"
            watchlistLines.append(f"- {symbolText}: {baselineDiffText}, Affordable={affordableShares} shares")
    joinedMarket:str = '\n'.join(marketLines)
    joinedPortfolio:str = '\n'.join(portfolioLines) if len(portfolioLines) > 0 else "- None"
    joinedWatchlist:str = '\n'.join(watchlistLines) if len(watchlistLines) > 0 else "- None"
    promptText:str = (
        f"You are an equity analyst covering the Maldives Stock Exchange (MSE) for a personal investor on {tradingDate}.\n"
        f"Exchange constraints: ±10% daily order price band around last traded price, {config.feeRate * 100.0:.0f}% brokerage fee, "
        f"and MVR {config.monthlyBudgetMvr:,.2f} monthly buying budget. Note that Vol 0 means zero shares traded today (price/% change carried over).\n"
        f"Total current portfolio market value: MVR {totalPortfolioValue:,.2f}.\n\n"
        f"Market Snapshot & Recent Close History (all 9 MSE equities):\n{joinedMarket}\n\n"
        f"Owned Holdings & Sell Ladder (1.50x / 1.75x / 2.00x):\n{joinedPortfolio}\n\n"
        f"Unowned Watchlist:\n{joinedWatchlist}\n\n"
        f"Write a concise, high-signal Discord summary under 1,400 characters using plain Discord markdown with three short bold sections:\n"
        f"1) **Market Pulse** (true active movers with Vol > 0, order book bid/ask depth, and multi-day trend notes)\n"
        f"2) **Portfolio & Ladder Check** (status of owned positions, proximity to ±10% band unlocks or momentum stalls)\n"
        f"3) **Watchlist & MVR 5,000 Budget** (notable discounts vs baseline, ask liquidity, and fee-adjusted buying power)\n"
        f"Use only the numbers provided above and skip greetings or disclaimers."
    )
    return promptText


def BuildGeminiSummaryEmbed(summaryText:str, tradingDate:str, modelUsed:str = config.geminiModelName) -> dict[str, object]:
    cleanedSummary:str = summaryText.strip()
    if len(cleanedSummary) > maximumEmbedDescriptionLength:
        cleanedSummary = f"{cleanedSummary[:maximumEmbedDescriptionLength - 3]}..."
    embedPayload:dict[str, object] = {
        'title': f"MSE AI Market Summary — {tradingDate}",
        'description': cleanedSummary,
        'color': embedColorGeminiSummary,
        'footer': {'text': f"Trading Date: {tradingDate} • Powered by Google Gemini ({modelUsed})"},
    }
    return embedPayload

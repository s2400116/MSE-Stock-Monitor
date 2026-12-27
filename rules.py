import json, math, re
import config, database

exhaustionGainThreshold:float = 1.09
stallMaximumPercentChange:float = 9.5
marketRadarThreshold:float = 8.0
endOfDayCompanyAlertKey:str = 'eod_company_post'
dailySummarySymbol:str = 'ALL'
dailySummaryAlertKey:str = 'daily_summary'
geminiSummaryAlertKey:str = 'ai_daily_summary'
monthlySuggestionAlertKey:str = 'ai_monthly_suggestion'
endOfDaySuggestionAlertKey:str = 'ai_eod_suggestion'
immediateSuggestionAlertKey:str = 'ai_immediate_action'
scraperErrorAlertKey:str = 'scraper_layout_error'
maximumEmbedDescriptionLength:int = 3900
defaultTrendHistoryDays:int = 5
monthlyTrendHistoryDays:int = 30
monthlyTriggerMaxDay:int = 3
embedColorPositive:int = 1483594
embedColorNegative:int = 14427686
embedColorNeutral:int = 2450411
embedColorAlert:int = 14251782
embedColorSummary:int = 5195493
embedColorGeminiSummary:int = 9662683
embedColorMonthlySuggestion:int = 3447003
embedColorEndOfDaySuggestion:int = 15844367
embedColorImmediateBuy:int = 3066993
embedColorImmediateSell:int = 15158332

riskLevelDefinitions:dict[int, tuple[str, str]] = {
    1: (
        "Minimal Risk",
        "High liquidity (consistent daily volume), tight bid/ask spread, strong discount or clear locked-in profit, minimal downside; routine execution well within budget or already-unlocked ladder tier.",
    ),
    2: (
        "Very Low Risk",
        "Active recent volume and clear order-book depth, price well below baseline (for BUY) or safely above cost near a confirmed target (for SELL), low volatility over the past 5 days.",
    ),
    3: (
        "Low Risk",
        "Healthy trading activity with visible ask/bid quantities, modest favorable move vs baseline, limited fee drag impact, and stable recent closes without sharp reversals.",
    ),
    4: (
        "Low-Moderate Risk",
        "Decent fundamentals/trend from logged closes, but slightly thinner order-book depth, minor spread, or price sitting near baseline rather than at a deep discount.",
    ),
    5: (
        "Moderate Risk",
        "Balanced risk/reward: mixed recent closes, moderate spread or smaller bid/ask size, or entering after a modest run-up where the 2% fee requires a meaningful follow-through move.",
    ),
    6: (
        "Moderate-High Risk",
        "Elevated uncertainty: notable short-term volatility (multiple percent swings), thin liquidity where order may only partially fill, or acting close to the ±10% MSE band edge.",
    ),
    7: (
        "Elevated Risk",
        "Challenging setup: wide bid/ask spread, low share volume (under 20 shares), chasing upward momentum after a large daily move, or selling before a confirmed stall.",
    ),
    8: (
        "High Risk",
        "Very volatile or illiquid: sharp move (≥8% daily swing), very thin/one-sided order book (missing bid or ask), buying at a steep premium vs baseline, or holding/selling during momentum exhaustion.",
    ),
    9: (
        "Very High Risk",
        "Near-speculative: extreme volatility or consecutive stalled/down closes after a massive rally (+100%+), severe illiquidity, missing opposite-side order book quotes, or high slippage/reversal danger.",
    ),
    10: (
        "Extreme Risk",
        "Maximum risk: catching a falling knife or chasing a parabolic spike with near-zero liquidity, extreme gap vs baseline, stale/unconfirmed pricing, or high probability of immediate sharp loss or inability to exit.",
    ),
}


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


def ClampRiskLevel(rawRiskLevel:object) -> int:
    parsedValue:int = 5
    if isinstance(rawRiskLevel, bool):
        return parsedValue
    if isinstance(rawRiskLevel, (int, float)):
        parsedValue = int(round(float(rawRiskLevel)))
    elif isinstance(rawRiskLevel, str):
        digitMatch:re.Match[str] | None = re.search(r'\d+', rawRiskLevel)
        if digitMatch is not None:
            parsedValue = int(digitMatch.group(0))
    return max(1, min(10, parsedValue))


def FormatRiskBadge(rawRiskLevel:object) -> str:
    levelNumber:int = ClampRiskLevel(rawRiskLevel)
    levelLabel:str = riskLevelDefinitions[levelNumber][0]
    chiliMeter:str = '🌶️' * levelNumber
    return f"{chiliMeter} ({levelNumber}/10 — {levelLabel})"


def BuildRiskScaleInstructions() -> str:
    rubricLines:list[str] = [
        "RISK LEVEL RUBRIC (STRICTLY choose ONE integer from 1 to 10 measuring how risky it is to heed this suggestion):",
    ]
    levelNumber:int
    for levelNumber in range(1, 11):
        levelLabel:str
        levelDescription:str
        levelLabel, levelDescription = riskLevelDefinitions[levelNumber]
        chiliMeter:str = '🌶️' * levelNumber
        rubricLines.append(f"- {levelNumber} {chiliMeter} ({levelLabel}): {levelDescription}")
    rubricLines.append(
        "Calibration rules: Vol 0 (stale price) automatically adds +2 risk (never below 6 if suggesting a live trade). "
        "Missing Bid (for SELL) or missing Ask (for BUY) adds +2 risk. "
        "A daily move with |pctChange| >= 8% adds +1 risk. "
        "Always report riskLevel as an integer 1..10 matching the definitions above."
    )
    return '\n'.join(rubricLines)


def ParseAiSuggestionJson(rawResponseText:str) -> dict[str, object] | None:
    cleanedText:str = rawResponseText.strip()
    if cleanedText == '':
        return None
    fencedMatch:re.Match[str] | None = re.search(r'```(?:json)?\s*(\{.*?\})\s*```', cleanedText, flags=re.DOTALL | re.IGNORECASE)
    jsonCandidate:str = fencedMatch.group(1) if fencedMatch is not None else cleanedText
    if not jsonCandidate.startswith('{'):
        braceStart:int = jsonCandidate.find('{')
        braceEnd:int = jsonCandidate.rfind('}')
        if braceStart == -1 or braceEnd <= braceStart:
            return None
        jsonCandidate = jsonCandidate[braceStart:braceEnd + 1]
    try:
        parsedPayload:object = json.loads(jsonCandidate)
    except ValueError:
        return None
    if not isinstance(parsedPayload, dict):
        return None
    return parsedPayload


def GetMonthAnchorDate(tradingDate:str) -> str:
    return f"{tradingDate[:7]}-01"


def ShouldSendMonthlySuggestion(tradingDate:str, forceMonthly:bool = False, targetDatabasePath:str = database.databasePath) -> bool:
    if forceMonthly:
        return True
    dayOfMonth:int = int(tradingDate[8:10])
    if dayOfMonth > monthlyTriggerMaxDay:
        return False
    monthAnchorDate:str = GetMonthAnchorDate(tradingDate)
    return not database.HasSentAlert(monthAnchorDate, dailySummarySymbol, monthlySuggestionAlertKey, targetDatabasePath)


def ShouldSendEndOfDaySuggestion(tradingDate:str, isAfterClose:bool, forceEndOfDay:bool = False, targetDatabasePath:str = database.databasePath) -> bool:
    if not isAfterClose and not forceEndOfDay:
        return False
    return not database.HasSentAlert(tradingDate, dailySummarySymbol, endOfDaySuggestionAlertKey, targetDatabasePath)


def BuildMarketContextBlock(marketSnapshots:list[dict[str, float | str]], tradingDate:str, historyDays:int, targetDatabasePath:str = database.databasePath) -> tuple[str, str, str, float]:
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
        priorCloses:list[dict[str, str | float]] = FindRecentPriorCloses(symbolText, tradingDate, historyDays, targetDatabasePath)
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
                f"- {symbolText}: OWNED {ownedShares:g} shares, Baseline MVR {baselinePrice:,.2f}, "
                f"Current Value MVR {holdingValue:,.2f} ({gainPercent:+.2f}% vs baseline), Remaining Ladder: {tierTargetsText}"
            )
        else:
            baselineDiffText:str = "no baseline"
            if baselinePrice > 0.0:
                baselineDeltaPercent:float = (lastPrice - baselinePrice) / baselinePrice * 100.0
                baselineDiffText = f"Baseline MVR {baselinePrice:,.2f} ({baselineDeltaPercent:+.2f}% vs baseline)"
            watchlistLines.append(f"- {symbolText}: NOT OWNED (0 shares), {baselineDiffText}, Affordable={affordableShares} shares")
    joinedMarket:str = '\n'.join(marketLines)
    joinedPortfolio:str = '\n'.join(portfolioLines) if len(portfolioLines) > 0 else "- None"
    joinedWatchlist:str = '\n'.join(watchlistLines) if len(watchlistLines) > 0 else "- None"
    return (joinedMarket, joinedPortfolio, joinedWatchlist, totalPortfolioValue)


def BuildMonthlySuggestionPrompt(marketSnapshots:list[dict[str, float | str]], tradingDate:str, targetDatabasePath:str = database.databasePath) -> str:
    joinedMarket:str
    joinedPortfolio:str
    joinedWatchlist:str
    totalPortfolioValue:float
    joinedMarket, joinedPortfolio, joinedWatchlist, totalPortfolioValue = BuildMarketContextBlock(marketSnapshots, tradingDate, monthlyTrendHistoryDays, targetDatabasePath)
    riskRubricText:str = BuildRiskScaleInstructions()
    monthLabel:str = tradingDate[:7]
    promptText:str = (
        f"You are an equity analyst covering the Maldives Stock Exchange (MSE) producing the END-OF-MONTH / START-OF-MONTH "
        f"action plan for {monthLabel} (date: {tradingDate}).\n"
        f"Exchange constraints: ±10% daily price band, {config.feeRate * 100.0:.0f}% brokerage fee, "
        f"MVR {config.monthlyBudgetMvr:,.2f} monthly budget. Vol 0 means zero shares traded (stale price).\n"
        f"Total portfolio market value: MVR {totalPortfolioValue:,.2f}.\n\n"
        f"Market Snapshot & Up to 30-Day Close History:\n{joinedMarket}\n\n"
        f"Owned Holdings & Sell Ladder (1.50x / 1.75x / 2.00x):\n{joinedPortfolio}\n\n"
        f"Unowned Watchlist:\n{joinedWatchlist}\n\n"
        f"{riskRubricText}\n\n"
        f"Respond ONLY with valid JSON (no extra prose outside JSON):\n"
        f'{{\n'
        f'  "action": "SUGGEST",\n'
        f'  "headline": "Short monthly theme",\n'
        f'  "overallRiskLevel": 1,\n'
        f'  "overallRiskReason": "One short sentence justifying the overall risk level",\n'
        f'  "suggestions": [\n'
        f'    {{\n'
        f'      "action": "BUY | SELL | HOLD | WATCH",\n'
        f'      "symbol": "TICKER",\n'
        f'      "allocationOrShares": "e.g., 10 shares (~MVR 693.60 incl. 2% fee) or Hold 5 shares",\n'
        f'      "riskLevel": 1,\n'
        f'      "riskReason": "Short reason referencing liquidity/spread/trend",\n'
        f'      "rationale": "Concise 1-2 sentence reasoning using ONLY provided numbers"\n'
        f'    }}\n'
        f'  ]\n'
        f'}}\n'
        f"Rules: Provide 2 to 4 concrete monthly suggestions. Never recommend SELL for a NOT OWNED ticker (0 shares)."
    )
    return promptText


def BuildMonthlySuggestionEmbed(parsedPayload:dict[str, object], tradingDate:str, modelUsed:str = config.geminiModelName) -> dict[str, object]:
    monthLabel:str = tradingDate[:7]
    headlineText:str = str(parsedPayload.get('headline', f"Monthly Plan for {monthLabel}")).strip()
    overallRiskBadge:str = FormatRiskBadge(parsedPayload.get('overallRiskLevel', 5))
    overallRiskReason:str = str(parsedPayload.get('overallRiskReason', '')).strip()
    descriptionLines:list[str] = [
        f"**{headlineText}**",
        f"**Overall Risk:** {overallRiskBadge}",
    ]
    if overallRiskReason != '':
        descriptionLines.append(overallRiskReason)
    embedFields:list[dict[str, object]] = []
    suggestionsRaw:object = parsedPayload.get('suggestions')
    if isinstance(suggestionsRaw, list):
        suggestionItem:object
        for suggestionItem in suggestionsRaw[:6]:
            if isinstance(suggestionItem, dict):
                actionWord:str = str(suggestionItem.get('action', 'WATCH')).strip().upper()
                symbolText:str = str(suggestionItem.get('symbol', 'ALL')).strip().upper()
                allocationText:str = str(suggestionItem.get('allocationOrShares', '')).strip()
                itemRiskBadge:str = FormatRiskBadge(suggestionItem.get('riskLevel', 5))
                itemRiskReason:str = str(suggestionItem.get('riskReason', '')).strip()
                rationaleText:str = str(suggestionItem.get('rationale', '')).strip()
                fieldLines:list[str] = []
                if allocationText != '':
                    fieldLines.append(f"**Plan:** {allocationText}")
                fieldLines.append(f"**Risk:** {itemRiskBadge}")
                if itemRiskReason != '':
                    fieldLines.append(f"*Why this risk:* {itemRiskReason}")
                if rationaleText != '':
                    fieldLines.append(rationaleText)
                embedFields.append({
                    'name': f"{actionWord} — {symbolText}",
                    'value': '\n'.join(fieldLines)[:1024],
                    'inline': False,
                })
    descriptionText:str = '\n'.join(descriptionLines)
    if len(descriptionText) > maximumEmbedDescriptionLength:
        descriptionText = f"{descriptionText[:maximumEmbedDescriptionLength - 3]}..."
    embedPayload:dict[str, object] = {
        'title': f"MSE Monthly Suggestions — {monthLabel}",
        'description': descriptionText,
        'color': embedColorMonthlySuggestion,
        'fields': embedFields,
        'footer': {'text': f"Date: {tradingDate} • Powered by Google Gemini ({modelUsed}) • Not financial advice"},
    }
    return embedPayload


def BuildEndOfDaySuggestionPrompt(marketSnapshots:list[dict[str, float | str]], tradingDate:str, targetDatabasePath:str = database.databasePath) -> str:
    joinedMarket:str
    joinedPortfolio:str
    joinedWatchlist:str
    totalPortfolioValue:float
    joinedMarket, joinedPortfolio, joinedWatchlist, totalPortfolioValue = BuildMarketContextBlock(marketSnapshots, tradingDate, defaultTrendHistoryDays, targetDatabasePath)
    riskRubricText:str = BuildRiskScaleInstructions()
    promptText:str = (
        f"You are an equity analyst covering the Maldives Stock Exchange (MSE) deciding whether there is an actionable "
        f"END-OF-DAY suggestion after market close on {tradingDate}.\n"
        f"Exchange constraints: ±10% daily price band, {config.feeRate * 100.0:.0f}% brokerage fee, "
        f"MVR {config.monthlyBudgetMvr:,.2f} monthly budget. Vol 0 means zero shares traded today (stale price).\n"
        f"Total portfolio market value: MVR {totalPortfolioValue:,.2f}.\n\n"
        f"Market Snapshot & Recent 5-Day Close History:\n{joinedMarket}\n\n"
        f"Owned Holdings & Sell Ladder (1.50x / 1.75x / 2.00x):\n{joinedPortfolio}\n\n"
        f"Unowned Watchlist:\n{joinedWatchlist}\n\n"
        f"{riskRubricText}\n\n"
        f"IMPORTANT SKIP RULE:\n"
        f"If there is NO genuinely worthwhile, high-signal action today (for example: flat/quiet market, stale Vol 0 data, "
        f"no compelling edge after the 2% fee, or no clear buy/sell setup), you MUST return action \"SKIP\". "
        f"When you return SKIP, NO message will be sent to the user.\n\n"
        f"Respond ONLY with valid JSON (no extra prose outside JSON):\n"
        f"If skipping:\n"
        f'{{"action": "SKIP", "reason": "Brief reason why no suggestion is warranted today"}}\n\n'
        f"If suggesting an action:\n"
        f'{{\n'
        f'  "action": "SUGGEST",\n'
        f'  "headline": "Short headline",\n'
        f'  "overallRiskLevel": 1,\n'
        f'  "suggestions": [\n'
        f'    {{\n'
        f'      "action": "BUY | SELL | TRIM | WATCH",\n'
        f'      "symbol": "TICKER",\n'
        f'      "targetNote": "Price / quantity / order type note",\n'
        f'      "riskLevel": 1,\n'
        f'      "riskReason": "Short reason referencing liquidity/spread/trend",\n'
        f'      "rationale": "Concise 1-2 sentence reasoning using ONLY provided numbers"\n'
        f'    }}\n'
        f'  ]\n'
        f'}}\n'
        f"Never recommend SELL or TRIM for a NOT OWNED ticker (0 shares)."
    )
    return promptText


def BuildEndOfDaySuggestionEmbed(parsedPayload:dict[str, object], tradingDate:str, modelUsed:str = config.geminiModelName) -> dict[str, object]:
    headlineText:str = str(parsedPayload.get('headline', f"End-of-Day Suggestion ({tradingDate})")).strip()
    overallRiskBadge:str = FormatRiskBadge(parsedPayload.get('overallRiskLevel', 5))
    descriptionText:str = f"**{headlineText}**\n**Overall Risk:** {overallRiskBadge}"
    embedFields:list[dict[str, object]] = []
    suggestionsRaw:object = parsedPayload.get('suggestions')
    if isinstance(suggestionsRaw, list):
        suggestionItem:object
        for suggestionItem in suggestionsRaw[:5]:
            if isinstance(suggestionItem, dict):
                actionWord:str = str(suggestionItem.get('action', 'WATCH')).strip().upper()
                symbolText:str = str(suggestionItem.get('symbol', 'ALL')).strip().upper()
                targetNote:str = str(suggestionItem.get('targetNote', '')).strip()
                itemRiskBadge:str = FormatRiskBadge(suggestionItem.get('riskLevel', 5))
                itemRiskReason:str = str(suggestionItem.get('riskReason', '')).strip()
                rationaleText:str = str(suggestionItem.get('rationale', '')).strip()
                fieldLines:list[str] = []
                if targetNote != '':
                    fieldLines.append(f"**Order Note:** {targetNote}")
                fieldLines.append(f"**Risk:** {itemRiskBadge}")
                if itemRiskReason != '':
                    fieldLines.append(f"*Why this risk:* {itemRiskReason}")
                if rationaleText != '':
                    fieldLines.append(rationaleText)
                embedFields.append({
                    'name': f"{actionWord} — {symbolText}",
                    'value': '\n'.join(fieldLines)[:1024],
                    'inline': False,
                })
    embedPayload:dict[str, object] = {
        'title': f"MSE End-of-Day Suggestion — {tradingDate}",
        'description': descriptionText[:maximumEmbedDescriptionLength],
        'color': embedColorEndOfDaySuggestion,
        'fields': embedFields,
        'footer': {'text': f"Trading Date: {tradingDate} • Powered by Google Gemini ({modelUsed}) • Not financial advice"},
    }
    return embedPayload


def IdentifyImmediateActionCandidates(marketSnapshots:list[dict[str, float | str]], immediateAlerts:list[dict[str, object]], tradingDate:str, targetDatabasePath:str = database.databasePath, forceImmediate:bool = False) -> list[dict[str, object]]:
    alertedSymbols:dict[str, list[str]] = {}
    alertItem:dict[str, object]
    for alertItem in immediateAlerts:
        alertSymbol:str = str(alertItem.get('symbol', '')).strip().upper()
        alertKey:str = str(alertItem.get('alertKey', '')).strip()
        if alertSymbol != '' and alertSymbol != dailySummarySymbol:
            alertedSymbols.setdefault(alertSymbol, []).append(alertKey)
    candidates:list[dict[str, object]] = []
    snapshotRow:dict[str, float | str]
    for snapshotRow in marketSnapshots:
        symbolText:str = str(snapshotRow['symbol']).strip().upper()
        volumeCount:int = int(round(float(snapshotRow['volume'])))
        if not forceImmediate and volumeCount <= 0:
            continue
        percentChange:float = float(snapshotRow['pctChange'])
        stockSetting:dict[str, float] = config.stockConfigs.get(symbolText, {'baselinePrice': 0.0, 'ownedShares': 0.0})
        ownedShares:float = stockSetting['ownedShares']
        reasonsList:list[str] = list(alertedSymbols.get(symbolText, []))
        if len(reasonsList) == 0 and abs(percentChange) >= marketRadarThreshold and volumeCount > 0:
            reasonsList.append('large_intraday_move')
        if forceImmediate and len(reasonsList) == 0 and ownedShares > 0.0:
            reasonsList.append('manual_check')
        if len(reasonsList) == 0:
            continue
        if not forceImmediate and database.HasSentAlert(tradingDate, symbolText, immediateSuggestionAlertKey, targetDatabasePath):
            continue
        candidates.append({
            'symbol': symbolText,
            'snapshot': snapshotRow,
            'ownedShares': ownedShares,
            'baselinePrice': stockSetting['baselinePrice'],
            'triggers': reasonsList,
        })
    return candidates


def BuildImmediateSuggestionPrompt(candidateInfo:dict[str, object], tradingDate:str, targetDatabasePath:str = database.databasePath) -> str:
    symbolText:str = str(candidateInfo['symbol'])
    snapshotRaw:object = candidateInfo['snapshot']
    snapshotRow:dict[str, float | str] = dict(snapshotRaw) if isinstance(snapshotRaw, dict) else {}
    lastPrice:float = float(snapshotRow.get('lastPrice', 0.0))
    percentChange:float = float(snapshotRow.get('pctChange', 0.0))
    volumeCount:int = int(round(float(snapshotRow.get('volume', 0.0))))
    bestBid:float = float(snapshotRow.get('bestBid', 0.0))
    bestAsk:float = float(snapshotRow.get('bestAsk', 0.0))
    bestBidQuantity:float = float(snapshotRow.get('bestBidQuantity', 0.0))
    bestAskQuantity:float = float(snapshotRow.get('bestAskQuantity', 0.0))
    ownedShares:float = float(str(candidateInfo.get('ownedShares', 0.0)))
    baselinePrice:float = float(str(candidateInfo.get('baselinePrice', 0.0)))
    triggersRaw:object = candidateInfo.get('triggers', [])
    triggerText:str = ', '.join([str(item) for item in triggersRaw]) if isinstance(triggersRaw, list) else str(triggersRaw)
    orderBand:tuple[float, float] = CalculateOrderBand(lastPrice)
    affordableShares:int = CalculateBuyPower(config.monthlyBudgetMvr, lastPrice, config.feeRate)
    priorCloses:list[dict[str, str | float]] = FindRecentPriorCloses(symbolText, tradingDate, defaultTrendHistoryDays, targetDatabasePath)
    historyNote:str = FormatRecentCloseHistory(priorCloses)
    ownershipText:str = f"OWNED ({ownedShares:g} shares, Baseline MVR {baselinePrice:,.2f})" if ownedShares > 0.0 else f"NOT OWNED (0 shares, Baseline MVR {baselinePrice:,.2f})"
    ladderText:str = BuildLadderGapText(lastPrice, baselinePrice, ownedShares).replace('\n', '; ') if ownedShares > 0.0 else "N/A (not owned)"
    allowedActionsText:str = "BUY, SELL, or SKIP" if ownedShares > 0.0 else "BUY or SKIP (DO NOT output SELL because user owns 0 shares)"
    riskRubricText:str = BuildRiskScaleInstructions()
    promptText:str = (
        f"You are an urgent equity analyst covering the Maldives Stock Exchange (MSE) on {tradingDate}.\n"
        f"An immediate market trigger fired for {symbolText}: {triggerText}.\n\n"
        f"Ticker Snapshot:\n"
        f"- Symbol: {symbolText}\n"
        f"- Position: {ownershipText}\n"
        f"- Last Price: MVR {lastPrice:,.2f} ({FormatSignedPercent(percentChange)})\n"
        f"- Volume Today: {volumeCount:,} shares\n"
        f"- Best Bid / Ask: {FormatBidOrAsk(bestBid, bestBidQuantity)} / {FormatBidOrAsk(bestAsk, bestAskQuantity)}\n"
        f"- Active ±10% Order Band: MVR {orderBand[0]:,.2f} to MVR {orderBand[1]:,.2f}\n"
        f"- Fee-adjusted Buy Power (MVR {config.monthlyBudgetMvr:,.2f}, {config.feeRate * 100.0:.0f}% fee): {affordableShares} shares\n"
        f"- Remaining Sell Ladder: {ladderText}\n"
        f"- History: {historyNote}\n\n"
        f"{riskRubricText}\n\n"
        f"Allowed actions for {symbolText}: {allowedActionsText}.\n"
        f"If there is NO strong reason to BUY or SELL immediately right now, return SKIP (no message will be sent).\n\n"
        f"Respond ONLY with valid JSON:\n"
        f'{{\n'
        f'  "action": "BUY | SELL | SKIP",\n'
        f'  "symbol": "{symbolText}",\n'
        f'  "urgency": "IMMEDIATE",\n'
        f'  "orderSuggestion": "Exact suggested price/quantity/order type",\n'
        f'  "riskLevel": 1,\n'
        f'  "riskReason": "One crisp sentence explaining why this risk level applies",\n'
        f'  "rationale": "1-2 sentences citing ONLY the provided numbers"\n'
        f'}}'
    )
    return promptText


def BuildImmediateSuggestionEmbed(parsedPayload:dict[str, object], symbolText:str, tradingDate:str, modelUsed:str = config.geminiModelName) -> dict[str, object]:
    actionWord:str = str(parsedPayload.get('action', '')).strip().upper()
    orderSuggestion:str = str(parsedPayload.get('orderSuggestion', '')).strip()
    riskBadge:str = FormatRiskBadge(parsedPayload.get('riskLevel', 5))
    riskReason:str = str(parsedPayload.get('riskReason', '')).strip()
    rationaleText:str = str(parsedPayload.get('rationale', '')).strip()
    embedColor:int = embedColorImmediateBuy if actionWord == 'BUY' else embedColorImmediateSell
    titlePrefix:str = "BUY IMMEDIATELY" if actionWord == 'BUY' else "SELL IMMEDIATELY"
    embedFields:list[dict[str, object]] = [
        {'name': "Risk Level", 'value': f"{riskBadge}\n{riskReason}" if riskReason != '' else riskBadge, 'inline': False},
    ]
    if orderSuggestion != '':
        embedFields.insert(0, {'name': "Suggested Order", 'value': orderSuggestion[:1024], 'inline': False})
    embedPayload:dict[str, object] = {
        'title': f"Immediate Action: {titlePrefix} — {symbolText}",
        'description': rationaleText[:maximumEmbedDescriptionLength] if rationaleText != '' else f"Immediate {actionWord} signal for {symbolText}.",
        'color': embedColor,
        'fields': embedFields,
        'footer': {'text': f"Trading Date: {tradingDate} • Powered by Google Gemini ({modelUsed}) • Not financial advice"},
    }
    return embedPayload

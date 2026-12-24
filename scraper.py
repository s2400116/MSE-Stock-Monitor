import csv, io
import bs4
import requests
import config

insightsEndpoint:str = 'https://stockexchange.mv/insights'
tradesExportEndpoint:str = 'https://stockexchange.mv/insights/export'
requestTimeoutSeconds:int = 20
missingValueMarkers:set[str] = {'', '-', '--', '—', '–', 'N/A', 'NA', 'NONE'}
expectedTradingHeaders:list[str] = ['CODE', 'TYPE', 'PRICE (MVR)', 'MOVEMENT']
expectedOrderBookHeaders:list[str] = ['CODE', 'ORDER TYPE', 'QUANTITY', 'PRICE (MVR)']
expectedExportCsvHeaders:list[str] = ['DATE', 'STOCK', 'QUANTITY']
browserHeaders:dict[str, str] = {
    'User-Agent': 'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36',
    'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8',
    'Accept-Language': 'en-US,en;q=0.9',
    'Referer': 'https://stockexchange.mv/insights',
}


class ScraperLayoutError(RuntimeError):
    pass


def ParseFloatValue(rawText:str, fieldName:str) -> float:
    cleanedText:str = rawText.strip().replace(',', '').replace('%', '').strip()
    if cleanedText.upper() in missingValueMarkers:
        return 0.0
    try:
        parsedValue:float = float(cleanedText)
    except ValueError as err:
        raise ScraperLayoutError(f"Unable to parse numeric field {fieldName} from value: {rawText}") from err
    return parsedValue


def ExtractTableHeaders(tableTag:bs4.Tag, sectionName:str) -> list[str]:
    headerRow:bs4.Tag | None = tableTag.find('tr', class_='header')
    if headerRow is None:
        raise ScraperLayoutError(f"Missing header row in {sectionName} table.")
    headerCells:list[bs4.Tag] = headerRow.find_all(['td', 'th'])
    headers:list[str] = []
    cellTag:bs4.Tag
    for cellTag in headerCells:
        headers.append(cellTag.get_text(' ', strip=True).upper())
    return headers


def ParseEquityTradingTable(documentSoup:bs4.BeautifulSoup) -> dict[str, dict[str, float]]:
    sectionTag:bs4.Tag | None = documentSoup.find('div', id='EquityTrading')
    if sectionTag is None:
        raise ScraperLayoutError("Missing EquityTrading section on MSE Insights page.")
    tableTag:bs4.Tag | None = sectionTag.find('table', class_='trading-table')
    if tableTag is None:
        raise ScraperLayoutError("Missing trading table inside EquityTrading section.")
    actualHeaders:list[str] = ExtractTableHeaders(tableTag, 'EquityTrading')
    if actualHeaders[:4] != expectedTradingHeaders:
        raise ScraperLayoutError(f"Unexpected EquityTrading table headers: {actualHeaders}")
    hasVolumeColumn:bool = len(actualHeaders) >= 5 and 'VOLUME' in actualHeaders[4]
    tradingRecords:dict[str, dict[str, float]] = {}
    dataRows:list[bs4.Tag] = tableTag.find_all('tr', class_='record')
    rowTag:bs4.Tag
    for rowTag in dataRows:
        cellTags:list[bs4.Tag] = rowTag.find_all('td')
        if len(cellTags) < 4:
            raise ScraperLayoutError("Malformed row in EquityTrading table with fewer than 4 columns.")
        symbolText:str = cellTags[0].get_text(strip=True).upper()
        lastPrice:float = ParseFloatValue(cellTags[2].get_text(strip=True), 'lastPrice')
        percentChange:float = ParseFloatValue(cellTags[3].get_text(strip=True), 'pctChange')
        downIconTag:bs4.Tag | None = cellTags[3].find('i', class_='fa-arrow-down')
        if downIconTag is not None and percentChange > 0.0:
            percentChange = -percentChange
        inlineVolume:float = ParseFloatValue(cellTags[4].get_text(strip=True), 'volume') if hasVolumeColumn and len(cellTags) >= 5 else 0.0
        tradingRecords[symbolText] = {
            'lastPrice': lastPrice,
            'pctChange': percentChange,
            'volume': inlineVolume,
        }
    expectedSymbols:list[str] = list(config.stockConfigs.keys())
    expectedSymbol:str
    for expectedSymbol in expectedSymbols:
        if expectedSymbol not in tradingRecords:
            raise ScraperLayoutError(f"Expected ticker {expectedSymbol} missing from EquityTrading table.")
    return tradingRecords


def ParseEquityOrderBookTable(documentSoup:bs4.BeautifulSoup) -> dict[str, dict[str, float]]:
    sectionTag:bs4.Tag | None = documentSoup.find('div', id='EquityOrderBook')
    if sectionTag is None:
        raise ScraperLayoutError("Missing EquityOrderBook section on MSE Insights page.")
    tableTag:bs4.Tag | None = sectionTag.find('table', class_='trading-table')
    if tableTag is None:
        raise ScraperLayoutError("Missing trading table inside EquityOrderBook section.")
    actualHeaders:list[str] = ExtractTableHeaders(tableTag, 'EquityOrderBook')
    if actualHeaders[:4] != expectedOrderBookHeaders:
        raise ScraperLayoutError(f"Unexpected EquityOrderBook table headers: {actualHeaders}")
    bidsBySymbol:dict[str, list[tuple[float, float]]] = {}
    asksBySymbol:dict[str, list[tuple[float, float]]] = {}
    dataRows:list[bs4.Tag] = tableTag.find_all('tr', class_='record')
    rowTag:bs4.Tag
    for rowTag in dataRows:
        cellTags:list[bs4.Tag] = rowTag.find_all('td')
        if len(cellTags) < 4:
            raise ScraperLayoutError("Malformed row in EquityOrderBook table with fewer than 4 columns.")
        symbolText:str = cellTags[0].get_text(strip=True).upper()
        orderTypeText:str = cellTags[1].get_text(strip=True).upper()
        orderQuantity:float = ParseFloatValue(cellTags[2].get_text(strip=True), 'orderQuantity')
        orderPrice:float = ParseFloatValue(cellTags[3].get_text(strip=True), 'orderPrice')
        if orderTypeText == 'BUY':
            bidsBySymbol.setdefault(symbolText, []).append((orderPrice, orderQuantity))
        elif orderTypeText == 'SELL':
            asksBySymbol.setdefault(symbolText, []).append((orderPrice, orderQuantity))
        else:
            raise ScraperLayoutError(f"Unexpected order type {orderTypeText} in EquityOrderBook table.")
    orderBookSummary:dict[str, dict[str, float]] = {}
    expectedSymbols:list[str] = list(config.stockConfigs.keys())
    expectedSymbol:str
    for expectedSymbol in expectedSymbols:
        symbolBids:list[tuple[float, float]] = bidsBySymbol.get(expectedSymbol, [])
        symbolAsks:list[tuple[float, float]] = asksBySymbol.get(expectedSymbol, [])
        bestBid:float = 0.0
        bestBidQuantity:float = 0.0
        orderPair:tuple[float, float]
        for orderPair in symbolBids:
            if orderPair[0] > bestBid:
                bestBid = orderPair[0]
        if bestBid > 0.0:
            for orderPair in symbolBids:
                if round(orderPair[0], 4) == round(bestBid, 4):
                    bestBidQuantity = bestBidQuantity + orderPair[1]
        bestAsk:float = 0.0
        bestAskQuantity:float = 0.0
        for orderPair in symbolAsks:
            if bestAsk == 0.0 or (orderPair[0] > 0.0 and orderPair[0] < bestAsk):
                bestAsk = orderPair[0]
        if bestAsk > 0.0:
            for orderPair in symbolAsks:
                if round(orderPair[0], 4) == round(bestAsk, 4):
                    bestAskQuantity = bestAskQuantity + orderPair[1]
        orderBookSummary[expectedSymbol] = {
            'bestBid': bestBid,
            'bestAsk': bestAsk,
            'bestBidQuantity': bestBidQuantity,
            'bestAskQuantity': bestAskQuantity,
        }
    return orderBookSummary


def ParseDailyVolumesCsv(csvContent:str) -> dict[str, float]:
    csvBuffer:io.StringIO = io.StringIO(csvContent)
    csvRows:list[list[str]] = list(csv.reader(csvBuffer))
    if len(csvRows) == 0:
        raise ScraperLayoutError("Empty CSV response from MSE trades export endpoint.")
    normalizedHeaders:list[str] = []
    headerCell:str
    for headerCell in csvRows[0][:3]:
        normalizedHeaders.append(headerCell.strip().upper())
    if normalizedHeaders != expectedExportCsvHeaders:
        raise ScraperLayoutError(f"Unexpected MSE trades export CSV headers: {csvRows[0]}")
    volumesBySymbol:dict[str, float] = {}
    csvRow:list[str]
    for csvRow in csvRows[1:]:
        if len(csvRow) < 3:
            continue
        symbolText:str = csvRow[1].strip().upper()
        if symbolText == '':
            continue
        quantityValue:float = ParseFloatValue(csvRow[2], 'volume')
        volumesBySymbol[symbolText] = volumesBySymbol.get(symbolText, 0.0) + quantityValue
    return volumesBySymbol


def FetchDailyTradeVolumes(httpSession:requests.Session, documentSoup:bs4.BeautifulSoup) -> dict[str, float]:
    tokenInput:bs4.Tag | None = documentSoup.find('input', attrs={'name': '_token'})
    dateInput:bs4.Tag | None = documentSoup.find('input', attrs={'name': 'to'})
    if tokenInput is None or dateInput is None:
        raise ScraperLayoutError("Missing CSRF token or date input in MSE Insights export form.")
    csrfToken:str = str(tokenInput.get('value', '')).strip()
    tradingDate:str = str(dateInput.get('max') or dateInput.get('value') or '').strip()
    if csrfToken == '' or tradingDate == '':
        raise ScraperLayoutError("Empty CSRF token or trading date in MSE Insights export form.")
    formPayload:dict[str, str] = {
        '_token': csrfToken,
        'data': 'trades',
        'stock': '*',
        'from': tradingDate,
        'to': tradingDate,
    }
    exportResponse:requests.Response = httpSession.post(tradesExportEndpoint, data=formPayload, headers=browserHeaders, timeout=requestTimeoutSeconds)
    if exportResponse.status_code != 200:
        raise ScraperLayoutError(f"MSE trades export failed with HTTP status {exportResponse.status_code}.")
    return ParseDailyVolumesCsv(exportResponse.text)


def ScrapeMarketData() -> list[dict[str, float | str]]:
    httpSession:requests.Session = requests.Session()
    try:
        pageResponse:requests.Response = httpSession.get(insightsEndpoint, headers=browserHeaders, timeout=requestTimeoutSeconds)
        if pageResponse.status_code != 200:
            raise ScraperLayoutError(f"MSE Insights request failed with HTTP status {pageResponse.status_code}.")
        documentSoup:bs4.BeautifulSoup = bs4.BeautifulSoup(pageResponse.text, 'html.parser')
        tradingRecords:dict[str, dict[str, float]] = ParseEquityTradingTable(documentSoup)
        orderBookSummary:dict[str, dict[str, float]] = ParseEquityOrderBookTable(documentSoup)
        dailyVolumes:dict[str, float] = FetchDailyTradeVolumes(httpSession, documentSoup)
        marketSnapshots:list[dict[str, float | str]] = []
        expectedSymbols:list[str] = list(config.stockConfigs.keys())
        symbolText:str
        for symbolText in expectedSymbols:
            tradingEntry:dict[str, float] = tradingRecords[symbolText]
            orderBookEntry:dict[str, float] = orderBookSummary[symbolText]
            volumeValue:float = dailyVolumes.get(symbolText, tradingEntry['volume'])
            snapshotRow:dict[str, float | str] = {
                'symbol': symbolText,
                'lastPrice': tradingEntry['lastPrice'],
                'pctChange': tradingEntry['pctChange'],
                'volume': volumeValue,
                'bestBid': orderBookEntry['bestBid'],
                'bestAsk': orderBookEntry['bestAsk'],
                'bestBidQuantity': orderBookEntry['bestBidQuantity'],
                'bestAskQuantity': orderBookEntry['bestAskQuantity'],
            }
            marketSnapshots.append(snapshotRow)
        return marketSnapshots
    finally:
        httpSession.close()


def Main() -> None:
    marketSnapshots:list[dict[str, float | str]] = ScrapeMarketData()
    snapshotRow:dict[str, float | str]
    for snapshotRow in marketSnapshots:
        print(f"{snapshotRow}")


if __name__ == '__main__':
    Main()

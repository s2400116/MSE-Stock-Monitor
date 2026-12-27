databasePath:str = 'mse_tracker.db'
geminiModelName:str = 'gemini-flash-lite-latest'
geminiFallbackModels:list[str] = [
    'gemini-flash-lite-latest',
    'gemini-3.5-flash-lite',
    'gemini-3-flash-preview',
    'gemini-3.1-flash-lite',
    'gemini-3.5-flash',
    'gemini-flash-latest',
]
feeRate:float = 0.02
monthlyBudgetMvr:float = 5000.00
mseBandLimit:float = 0.10
ladderMultipliers:list[float] = [1.50, 1.75, 2.00]
stockConfigs:dict[str, dict[str, float]] = {
    'STO': {'baselinePrice': 2600.00, 'ownedShares': 5.0},
    'BML': {'baselinePrice': 66.60, 'ownedShares': 0.0},
    'MIB': {'baselinePrice': 146.29, 'ownedShares': 0.0},
    'MTCC': {'baselinePrice': 70.00, 'ownedShares': 11.0},
    'MTDC': {'baselinePrice': 14.00, 'ownedShares': 165.0},
    'ATM': {'baselinePrice': 93.29, 'ownedShares': 0.0},
    'DHR': {'baselinePrice': 126.10, 'ownedShares': 0.0},
    'OMPL': {'baselinePrice': 83.99, 'ownedShares': 0.0},
    'CPLC': {'baselinePrice': 75.00, 'ownedShares': 0.0},
}
channelIds:dict[str, str] = {
    'MAIN': '1585545142280913067',
    'AI-SUGGESTIONS': '1586679983261098005',
    'STO': '1585545299513053256',
    'BML': '1585545375635218473',
    'MIB': '1585545401291907132',
    'MTCC': '1585545423731302450',
    'MTDC': '1585545442496749568',
    'ATM': '1585545524290003035',
    'DHR': '1585545484687376464',
    'OMPL': '1585545630011367558',
    'CPLC': '1585545685367787620',
}

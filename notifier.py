import os, time
import dotenv
import requests
import config

environmentLoaded:bool = dotenv.load_dotenv()
discordApiBaseEndpoint:str = 'https://discord.com/api/v10'
geminiApiBaseEndpoint:str = 'https://generativelanguage.googleapis.com/v1beta/models'
placeholderChannelMarker:str = 'PASTE_CHANNEL_ID_HERE'
sendPauseSeconds:float = 0.35
transientRetryPauseSeconds:float = 1.0
requestTimeoutSeconds:int = 20
geminiTimeoutSeconds:int = 18
maximumRetryAttempts:int = 5
attemptsPerGeminiModel:int = 2
retryableGeminiStatuses:set[int] = {429, 500, 502, 503, 504}
fallbackGeminiStatuses:set[int] = {404, 429, 500, 502, 503, 504}


class DiscordNotificationError(RuntimeError):
    pass


class GeminiGenerationError(RuntimeError):
    pass


def GetBotToken() -> str:
    dotenv.load_dotenv()
    tokenValue:str = os.getenv('DISCORD_BOT_TOKEN', '').strip()
    if tokenValue == '':
        raise DiscordNotificationError("Missing DISCORD_BOT_TOKEN in environment or .env file.")
    return tokenValue


def GetGeminiApiKey() -> str:
    dotenv.load_dotenv()
    primaryKey:str = os.getenv('GEMINI_API_KEY', '').strip()
    if primaryKey != '':
        return primaryKey
    fallbackKey:str = os.getenv('GOOGLE_API_KEY', '').strip()
    return fallbackKey


def ExtractRetryAfterSeconds(errorResponse:requests.Response) -> float:
    try:
        responseBody:dict[str, object] = errorResponse.json()
        rawRetryValue:object = responseBody.get('retry_after', transientRetryPauseSeconds)
        if isinstance(rawRetryValue, (int, float)):
            return max(float(rawRetryValue), 0.1)
    except ValueError:
        pass
    headerRetryText:str = errorResponse.headers.get('Retry-After', '').strip()
    if headerRetryText != '':
        try:
            parsedHeaderWait:float = float(headerRetryText)
            return max(parsedHeaderWait, 0.1)
        except ValueError:
            pass
    return transientRetryPauseSeconds


def SendChannelEmbed(channelId:str, embedPayload:dict[str, object], contentText:str = '') -> None:
    cleanedChannelId:str = channelId.strip()
    if cleanedChannelId == '' or cleanedChannelId == placeholderChannelMarker:
        raise DiscordNotificationError(f"Discord channel ID is not configured: {channelId}")
    botToken:str = GetBotToken()
    endpointUrl:str = f'{discordApiBaseEndpoint}/channels/{cleanedChannelId}/messages'
    requestHeaders:dict[str, str] = {
        'Authorization': f'Bot {botToken}',
        'Content-Type': 'application/json',
        'User-Agent': 'DiscordBot (https://stockexchange.mv, 1.0)',
    }
    messagePayload:dict[str, object] = {'embeds': [embedPayload]}
    if contentText != '':
        messagePayload['content'] = contentText
    attemptNumber:int = 0
    while attemptNumber < maximumRetryAttempts:
        attemptNumber = attemptNumber + 1
        response:requests.Response = requests.post(endpointUrl, headers=requestHeaders, json=messagePayload, timeout=requestTimeoutSeconds)
        if 200 <= response.status_code < 300:
            time.sleep(sendPauseSeconds)
            return
        if response.status_code == 429:
            retryDelaySeconds:float = ExtractRetryAfterSeconds(response)
            time.sleep(retryDelaySeconds)
            continue
        raise DiscordNotificationError(f"Discord API error {response.status_code} for channel {cleanedChannelId}: {response.text}")
    raise DiscordNotificationError(f"Exceeded maximum Discord retry attempts ({maximumRetryAttempts}) due to HTTP 429 rate limiting.")


def ExtractGeminiText(responseBody:dict[str, object]) -> str:
    candidatesObject:object = responseBody.get('candidates')
    if not isinstance(candidatesObject, list) or len(candidatesObject) == 0:
        raise GeminiGenerationError("Gemini API returned no candidates in response.")
    firstCandidate:object = candidatesObject[0]
    if not isinstance(firstCandidate, dict):
        raise GeminiGenerationError("Malformed candidate structure in Gemini API response.")
    contentObject:object = firstCandidate.get('content')
    if not isinstance(contentObject, dict):
        raise GeminiGenerationError("Missing content object in Gemini API candidate.")
    partsObject:object = contentObject.get('parts')
    if not isinstance(partsObject, list) or len(partsObject) == 0:
        raise GeminiGenerationError("Missing text parts in Gemini API candidate.")
    collectedSegments:list[str] = []
    partItem:object
    for partItem in partsObject:
        if isinstance(partItem, dict) and not bool(partItem.get('thought', False)):
            partText:object = partItem.get('text')
            if isinstance(partText, str) and partText.strip() != '':
                collectedSegments.append(partText.strip())
    combinedText:str = '\n'.join(collectedSegments).strip()
    if combinedText == '':
        raise GeminiGenerationError("Gemini API response contained empty text output.")
    return combinedText


def BuildGeminiModelCandidates(preferredModel:str, configuredFallbacks:list[str]) -> list[str]:
    orderedModels:list[str] = []
    if preferredModel.strip() != '':
        orderedModels.append(preferredModel.strip())
    fallbackItem:str
    for fallbackItem in configuredFallbacks:
        cleanedModel:str = fallbackItem.strip()
        if cleanedModel != '' and cleanedModel not in orderedModels:
            orderedModels.append(cleanedModel)
    return orderedModels


def GenerateGeminiSummaryWithModel(promptText:str, modelName:str = config.geminiModelName) -> tuple[str, str] | None:
    apiKey:str = GetGeminiApiKey()
    if apiKey == '':
        return None
    requestHeaders:dict[str, str] = {
        'x-goog-api-key': apiKey,
        'Content-Type': 'application/json',
    }
    requestPayload:dict[str, object] = {
        'contents': [
            {
                'parts': [
                    {'text': promptText},
                ],
            },
        ],
        'generationConfig': {
            'temperature': 0.3,
            'maxOutputTokens': 2048,
        },
    }
    modelsToTry:list[str] = BuildGeminiModelCandidates(modelName, config.geminiFallbackModels)
    lastErrorSummary:str = "No Gemini models configured."
    candidateModel:str
    for candidateModel in modelsToTry:
        endpointUrl:str = f'{geminiApiBaseEndpoint}/{candidateModel}:generateContent'
        attemptNumber:int = 0
        while attemptNumber < attemptsPerGeminiModel:
            attemptNumber = attemptNumber + 1
            try:
                response:requests.Response = requests.post(endpointUrl, headers=requestHeaders, json=requestPayload, timeout=geminiTimeoutSeconds)
            except requests.RequestException as err:
                lastErrorSummary = f"Network error calling Gemini model {candidateModel}: {err}"
                if attemptNumber < attemptsPerGeminiModel:
                    time.sleep(transientRetryPauseSeconds)
                    continue
                break
            if 200 <= response.status_code < 300:
                try:
                    parsedBody:dict[str, object] = response.json()
                except ValueError as err:
                    raise GeminiGenerationError(f"Invalid JSON received from Gemini model {candidateModel}.") from err
                extractedText:str = ExtractGeminiText(parsedBody)
                return (extractedText, candidateModel)
            lastErrorSummary = f"Gemini API error {response.status_code} on {candidateModel}: {response.text}"
            if response.status_code in retryableGeminiStatuses and attemptNumber < attemptsPerGeminiModel:
                retryDelaySeconds:float = ExtractRetryAfterSeconds(response)
                time.sleep(retryDelaySeconds)
                continue
            if response.status_code in fallbackGeminiStatuses:
                break
            raise GeminiGenerationError(lastErrorSummary)
    raise GeminiGenerationError(lastErrorSummary)


def GenerateGeminiSummary(promptText:str, modelName:str = config.geminiModelName) -> str | None:
    generationResult:tuple[str, str] | None = GenerateGeminiSummaryWithModel(promptText, modelName)
    if generationResult is None:
        return None
    return generationResult[0]

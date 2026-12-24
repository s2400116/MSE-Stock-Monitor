import os, time
import dotenv
import requests

environmentLoaded:bool = dotenv.load_dotenv()
discordApiBaseEndpoint:str = 'https://discord.com/api/v10'
placeholderChannelMarker:str = 'PASTE_CHANNEL_ID_HERE'
sendPauseSeconds:float = 0.35
requestTimeoutSeconds:int = 20
maximumRetryAttempts:int = 5


class DiscordNotificationError(RuntimeError):
    pass


def GetBotToken() -> str:
    dotenv.load_dotenv()
    tokenValue:str = os.getenv('DISCORD_BOT_TOKEN', '').strip()
    if tokenValue == '':
        raise DiscordNotificationError("Missing DISCORD_BOT_TOKEN in environment or .env file.")
    return tokenValue


def ExtractRetryAfterSeconds(errorResponse:requests.Response) -> float:
    try:
        responseBody:dict[str, object] = errorResponse.json()
        rawRetryValue:object = responseBody.get('retry_after', 1.0)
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
    return 1.0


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

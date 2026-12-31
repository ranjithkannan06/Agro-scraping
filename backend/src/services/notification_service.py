"""Dispatch price updates via the provider that issued each device token."""
import asyncio
import json
import logging
import os
import urllib.request

from core.firebase import send_push_notification

logger = logging.getLogger(__name__)


def _expo_batch(tokens: list[str], title: str, body: str) -> int:
    messages = [
        {"to": token, "title": title, "body": body, "channelId": "default", "sound": "default"}
        for token in tokens
    ]
    headers = {"Content-Type": "application/json"}
    if access_token := os.getenv("EXPO_ACCESS_TOKEN"):
        headers["Authorization"] = f"Bearer {access_token}"
    request = urllib.request.Request(
        "https://exp.host/--/api/v2/push/send",
        data=json.dumps(messages).encode(),
        headers=headers,
    )
    with urllib.request.urlopen(request, timeout=8) as response:
        tickets = json.load(response).get("data", [])
    return sum(ticket.get("status") == "ok" for ticket in tickets)


async def notify_price_changes(db, new_items: list):
    if not new_items:
        return
    item = new_items[0]
    title = "HarvestHub market prices"
    name = item.get("commodity_name") or item.get("commodity") or "Commodity"
    body = f"{name} · ₹{item.get('price')}/{item.get('unit') or 'Kg'}"
    if market := (item.get("market_name") or item.get("district")):
        body += f" · {market}"
    if day := item.get("date_scraped"):
        body += f" · {day}"
    if len(new_items) > 1:
        body += f" (+{len(new_items) - 1} other updates)"

    async def send_expo(tokens):
        try:
            return await asyncio.to_thread(_expo_batch, tokens, title, body)
        except (OSError, ValueError, AttributeError, TypeError):
            logger.warning("Expo push request failed for %d devices", len(tokens))
            return 0

    expo = []
    seen = set()
    accepted = 0
    async for device in db["devices"].find({}, {"token": 1}):
        token = device.get("token")
        if not isinstance(token, str) or not token or token == "dummy-token-expo-go" or token in seen:
            continue
        seen.add(token)
        if token.startswith(("ExponentPushToken[", "ExpoPushToken[")):
            expo.append(token)
            if len(expo) == 100:
                accepted += await send_expo(expo)
                expo = []
        elif await asyncio.to_thread(send_push_notification, token, title, body):
            accepted += 1
    if expo:
        accepted += await send_expo(expo)
    logger.info("Push providers accepted %d of %d devices", accepted, len(seen))

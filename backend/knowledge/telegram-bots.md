# Telegram bots (python-telegram-bot / raw API)

## Bot API basics
Token from @BotFather (SECRET — never commit). api.telegram.org/bot<token>/METHOD.
getUpdates long-polling or webhooks. sendMessage {chat_id, text}; reply_markup for buttons.

## Handler structure
/start command handler; CallbackQueryHandler for inline buttons; ConversationHandler for flows.
Keep handlers thin: parse update -> call service module -> format reply (testable services).

## Safety
Validate chat_id and input; never execute user text; secrets via environment variables.
Rate limits: max ~30 messages/second per bot; back off on 429 responses.

## Testing without Telegram
Service layer functions take plain arguments and return plain strings — unit test those.
A fake Update object (dict-like) lets handler logic be tested offline.

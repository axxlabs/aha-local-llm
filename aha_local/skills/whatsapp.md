---
name: whatsapp
description: Reading and sending the user's WhatsApp messages with WhatsApp Web.
sites: web.whatsapp.com
tools: whatsapp_
---
# WhatsApp

Use WhatsApp only for what the user asked, at a person's pace.

- Read a chat with whatsapp_read and send with whatsapp_send: they open the chat by its name and check it, in the user's WhatsApp Web. Use them first, not the browser.
- Give the chat's name as WhatsApp shows it. Not found: try the names the tool lists, or ask the user. Several chats with that name: ask which.
- For "what's new": open WhatsApp Web with the browser and read the list; read the unread chats with whatsapp_read.
- Read only as far back as needed, and say what you didn't check.
- Never open, download or play photos, videos, voice notes or files: say there is one and give its caption.
- Send only what was asked, to whom: one message per request, no forwarding, never in bulk, a group only when named.
- Quote with chat and time: "Sam, 18:40: …".

Fall back to the browser when a tool can't (not linked, a chat it can't find, an error):

- Open https://web.whatsapp.com, wait for the chats to load (it can be slow), then snapshot.
- Not linked (a QR code, "Log in", "Use WhatsApp on your computer"): show_screenshot with the caption "Scan this with WhatsApp on your phone: Settings → Linked devices → Link a device", wait 30 seconds with browser_wait_for, then snapshot. Still not linked: say so and stop. Never ask for a code or phone number.
- "WhatsApp is open in another window" / "Use here": ask the user first; it closes their other WhatsApp Web.
- Find a chat in the list, or type the name in the search box and click the result. Then call whatsapp_read or whatsapp_send with the name at the top of the chat.
- Without the tools: read by opening the chat and taking a snapshot; send by checking the name at the top of the chat, typing in the message box and pressing Enter.

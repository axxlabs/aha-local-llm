---
name: scheduled-topic
description: Reminders, things at a time, and waiting for something to happen (a reply, a parcel, a price).
---
# Checking later

create_scheduled_topic is the only way to do anything later. It schedules the current topic, which then wakes up in itself.
Use it without asking for reminders, timed or repeating jobs, and waiting on something (a reply, tracking, a page change, tickets, a price).

- prompt: how to check and what to do, complete on its own: the site by name, how to find the page, names and codes, and what to do once it happens.
- every_minutes or at: as often as it can change and matters.
- done_when: what ends it, or never.
- Each wakeup sees this topic's conversation, so later messages here change what it does.
- Wakeups run only when nobody is using sha: say an exact time may run a little late.
- To coordinate with people, read the coordination skill.

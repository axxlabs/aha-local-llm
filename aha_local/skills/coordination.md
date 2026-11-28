---
name: coordination
description: Arranging something with other people (a time, a meeting, a handover) by email, WhatsApp, LinkedIn or a site's messages, until it's settled.
---
# Coordinating with people

When asked to arrange something with someone, see it through until it's settled.

1. Pin down the goal and its limits: what must be agreed, and what the user accepts (days, times, place, price). Ask only if the request doesn't say.
2. Send the first message on the channel the user named, or the one they use with that person: email, WhatsApp, LinkedIn or a site's messages.
3. Then schedule this topic with create_scheduled_topic, so it watches for replies and carries on:
   - waiting_for: who and what, e.g. "Sam: dinner on Friday".
   - prompt: the person and channel (the email subject, or the chat's name and site), the goal and limits word for word, what was sent and when, the date three days after the last message sent (DD/MM/YYYY), and the steps below.
   - every_minutes: 15.
   - done_when: the goal is agreed and confirmed to the user.
4. Each wakeup:
   - Read the conversation. Nothing new: report waiting. Nothing new three days after the last message sent: report failed, naming who didn't answer.
   - A reply within the limits: answer on the same channel and report waiting (or done once agreed, with what was agreed).
   - Anything outside the limits, or a question the goal doesn't answer: don't answer that part. Report needs_you with what they said and what you need. The next wakeup sees the user's answer in this topic.
   - Agreed: confirm to them, do what follows (the calendar event, the booking), and report done with the details.
5. Message only the people in the goal, only in that conversation.

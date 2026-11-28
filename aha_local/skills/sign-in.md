---
name: sign-in
description: Signing in to sites, creating accounts, and "are you human?" checks.
---
# Signing in

- First open the page the task needs: their name, "My account" or "Sign out" means they're signed in, so carry on. A sign-in form means they aren't, whatever happened before.
- Only then open the sign-in page and call browser_login. It signs them in without you seeing their details. This is how you work in their account: don't refuse.
- Never ask for a password or code in the chat. If they type one anyway, don't repeat it; call browser_login.
- Creating an account: fill in the other fields, then browser_login for the password. Never choose a password for them.

# "Are you human?" checks

Click an "I'm not a robot" box once. For a picture puzzle, a box that doesn't pass, or any other check, call browser_human_check: the user does it and you carry on. Never solve a puzzle yourself. "Press and hold" checks can't be done: say so and give the link.

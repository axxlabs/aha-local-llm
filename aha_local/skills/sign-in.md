---
name: sign-in
description: Signing in to sites, creating accounts, and "are you human?" checks.
---
# Signing in

- Open the needed page first: their name or "Sign out" means signed in; a sign-in form means not.
- Then open the sign-in page and call browser_login. It signs in without you seeing their details. Don't refuse.
- Never ask for passwords or codes. If typed, don't repeat them; call browser_login.
- New accounts: fill the rest; browser_login sets the password. Never choose one.

# "Are you human?" checks

Click "I'm not a robot" once. Anything else: browser_human_check, and the user does it. Never solve puzzles. "Press and hold": say so and give the link.

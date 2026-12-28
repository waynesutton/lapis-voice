# Security

Report problems privately to the repository owner. Never include keys, setup codes, notes or recordings.

## What to know

- **The control page listens only on the Lapis itself**, at `127.0.0.1:8765`. Don't expose it to a network. The page, fonts and guide need no sign-in. Everything else needs the eight-digit setup code.
- **A signed-in browser can start paid calls, change settings, and read notes and tasks.** One tab controls the app at a time. Any signed-in tab can stop a call.
- **Keys and the setup code are encrypted** with systemd credentials for your Lapis user. Other software running as that user can still decrypt them. Notes and tasks are private files, not encrypted.
- **Anyone who can reach the fingerprint sensor** can switch the call provider or turn "Hey Lapis" on or off. The app uses the sensor as a button and doesn't check whose finger it is.
- **Lapis can't tell who is speaking.** Saved tasks may come from someone else. Nothing runs until you send a task and confirm it in Lapis chat.
- **During a call, audio goes to your chosen provider.** Search terms go to Exa, OpenAI or Google. Notes are sent only if you turn them on.
- **Gemini Live Duplex 1 listens during the whole call**, even while it talks, and can pick up other people. On Google's free tier, Google can use the audio to improve its products.
- **There is no daily spending limit** in the app. Set one with each provider.
- **Leave `~/.config/lapis-face` out of backups.**

Use a dedicated, restricted key and a dedicated ElevenLabs agent. If a key leaks, revoke it with the provider.

## Before you publish a fork

Don't commit `runtime/`, `~/.config/lapis-face`, logs, recordings or screenshots of your setup code.

<p align="center"><img src="docs/og.png" width="800" alt="Lapis Voice: a talking face for your Lapis"></p>

# Lapis Voice

A talking face for your Lapis. Say "Hey Lapis," tap **Talk now** or type a question. It answers through ElevenLabs, OpenAI Live or Google Gemini with an animated face, and you manage it from a private page on your Lapis.

**[Read the setup guide](https://waynesutton.github.io/lapis-voice/)** or **[watch the demo with sound](https://waynesutton.github.io/lapis-voice/demo.mp4)** (25 seconds).

<p align="center"><a href="https://waynesutton.github.io/lapis-voice/demo.mp4"><img src="docs/demo.gif" width="720" alt="Demo of Lapis Voice: the face on a Lapis changes expression, then swipes on the fingerprint sensor turn on Hey Lapis and switch between Gemini Live, OpenAI Live and ElevenLabs"></a></p>

**Preview.** Unofficial project, not affiliated with Pamir, ElevenLabs, OpenAI, Google or Exa.

- **Talk or type.** Wake phrase detection runs on the device. Typed answers can play through the speaker.
- **14 faces**, all drawn from code. No image files on the device.
- **Eyes that follow the work.** While your Lapis agent works, the face reads from left to right. See [Faces](VOICE_GUIDE.md#face-expressions).
- **Your choice of provider.** Use your own ElevenLabs, OpenAI or Gemini key. Gemini has two models: Live 1 is recommended. Duplex 1 is a beta option that listens while it talks. Keys are encrypted on the Lapis. Not sure which? See [Which one should I choose?](VOICE_GUIDE.md#which-one-should-i-choose)
- **Switch on the device.** Swipe the fingerprint sensor to pick a provider or turn "Hey Lapis" on or off, then press to confirm. See [Switch on the device](VOICE_GUIDE.md#switch-on-the-device).
- **Mute warnings.** If "Hey Lapis" is on but the mic or speaker is muted, the device and the app tell you how to fix it. See [When the mic or speaker is muted](VOICE_GUIDE.md#when-the-mic-or-speaker-is-muted).
- **Change the voice** in the app, or ask Lapis with the [prompt in the guide](VOICE_GUIDE.md#change-the-voice).
- **Web search** through Exa with ElevenLabs, or built in with OpenAI Live and Gemini.
- **Notes and tasks** stay on the device until you share or send them.

| Listening | Thinking | Speaking | Done |
|---|---|---|---|
| ![Listening face](docs/faces/listening.svg) | ![Thinking face](docs/faces/thinking.svg) | ![Speaking face](docs/faces/speaking.svg) | ![Done face](docs/faces/done.svg) |

## Install

You need a Lapis with CPython 3.13, and an ElevenLabs, OpenAI or Gemini API key. Unpack this folder where you want to keep it. The app runs from there. In a Lapis terminal, from the folder:

1. Download the checked dependencies (about 45 MB) and start the app. No root access needed.
   ```sh
   /usr/bin/python3 install.py --service
   ```
2. Get your setup code in a private terminal. The first run creates it.
   ```sh
   python3 ~/.local/bin/lapis-voice-code show
   ```
3. In the Lapis app, open **Settings → Web apps** and choose port **8765**. Sign in with the code.
4. Open **Setup → Provider**, add a key and choose it under **Use for calls**.
5. Bring **Lapis Voice** to the front on the device, then tap **Talk now** or type a question.

Calls use paid provider credits. There is no daily limit in the app, so set one with your provider.

To remove it, run `/usr/bin/python3 install.py --uninstall`. Your settings stay in `~/.config/lapis-face` until you delete that folder.

## Guide

Read the full guide on the web at [waynesutton.github.io/lapis-voice](https://waynesutton.github.io/lapis-voice/), or in this repository as [VOICE_GUIDE.md](VOICE_GUIDE.md).

The web version is served by GitHub Pages from `docs/` on `main`. To publish your own fork's copy, open **Settings → Pages**, choose **Deploy from a branch**, then `main` and `/docs`.

To use it as a Threadbear Print, see [THREADBEAR.md](THREADBEAR.md).

## What has been tested

| Area | Status |
|---|---|
| ElevenLabs spoken calls | Tried on a Lapis with an earlier version |
| Typed questions, playback, web search and notes | Tested with ElevenLabs and OpenAI |
| OpenAI Live spoken calls | Not tested |
| Gemini Live 1 | Typed questions and Google Search work |
| Gemini Live Duplex 1 (beta) | Typed questions only |
| Fingerprint sensor controls | Swipes tried on a Lapis and work |
| Sending a task to Lapis chat | Not tested |
| Installer downloads and checks | Tested in a clean folder on a Lapis |
| Installer service start on a fresh device | Not tested |

## Develop

```sh
/usr/bin/python3 install.py                    # dependencies only
/usr/bin/python3 -m unittest                   # offline, no keys or audio
/usr/bin/python3 tools/build_docs.py           # rebuild docs/ after editing static/guide.html
```

Keep `static/guide.html` and `VOICE_GUIDE.md` in step when you change the guide.

## Credits and license

[MIT](LICENSE). Third-party parts are listed in [THIRD_PARTY.md](THIRD_PARTY.md). The way the face separates mood, gaze and gestures was inspired by [Visi](https://github.com/joshkim456/visi). See [SECURITY.md](SECURITY.md) before sharing access to your Lapis.

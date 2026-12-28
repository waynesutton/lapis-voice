"""Change a provider's voice from a Lapis terminal or chat. Applies to the next call.

  python3 voice_choice.py show
  python3 voice_choice.py gemini "Kore"           any Google voice name or ID
  python3 voice_choice.py openai cedar            a voice from the app's OpenAI list
  python3 voice_choice.py elevenlabs VOICE_ID     changes the saved ElevenLabs agent

Never prints keys or agent IDs.
"""
import re, sys
import openai_live, voice_code as store, voice_web as web


def eleven(voice):
    if not re.fullmatch('[a-zA-Z0-9]{10,40}', voice):
        raise web.Invalid('Use the ElevenLabs voice ID, not its name. In ElevenLabs, open the voice menu and choose Copy voice ID.')
    saved = store.load(store.ELEVEN)
    if not saved:
        raise web.Invalid('Save an ElevenLabs key in Lapis Voice first.')
    web.set_eleven_voice(saved['key'], saved['agent'], voice)
    return 'ElevenLabs voice changed for this agent, everywhere it is used.'


def main(args):
    if args == ['show']:
        gem, op = store.load(store.GEMINI, {}), store.load(store.OPENAI, {})
        return 'Gemini: {}\nOpenAI Live: {}\nElevenLabs: set in the ElevenLabs agent\nCalls use: {}'.format(
            gem.get('voice', 'not set up'), op.get('voice', 'not set up'), web.PROVIDERS[web.selected()])
    if len(args) != 2 or args[0] not in ('gemini', 'openai', 'elevenlabs'):
        sys.exit(__doc__)
    provider, voice = args[0], args[1].strip()
    if provider == 'gemini':
        return web.add_gemini_voice(voice)[1] + ' is now your Gemini voice.'
    if provider == 'elevenlabs':
        return eleven(voice)
    saved = store.load(store.OPENAI)
    if not saved:
        raise web.Invalid('Save an OpenAI key in Lapis Voice first.')
    if voice.lower() not in openai_live.VOICES:
        raise web.Invalid('OpenAI Live voices: ' + ', '.join(openai_live.VOICES))
    store.save(store.OPENAI, dict(saved, voice=voice.lower()))
    return voice.lower() + ' is now your OpenAI Live voice.'


if __name__ == '__main__':
    try:
        print(main(sys.argv[1:]))
    except (web.Invalid, store.VaultError) as error:
        sys.exit(str(error))

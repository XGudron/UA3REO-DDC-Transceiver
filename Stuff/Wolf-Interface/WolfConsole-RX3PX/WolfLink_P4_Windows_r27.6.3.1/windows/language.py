"""Russian source text and the shared English UI catalog."""
import json
import sys
from pathlib import Path

english = json.loads(Path(__file__).with_name('english.json').read_text(encoding='utf-8'))
current = 'ru'


def select(code):
    global current
    current = 'en' if code == 'en' else 'ru'


def tr(text):
    value=english.get(text,text) if current=='en' else text
    if sys.platform=='win32':value=value.replace('macOS','Windows').replace('Mac','PC' if current=='en' else 'ПК').replace('CoreAudio','WASAPI/PortAudio').replace('Audio MIDI Setup','Windows Sound').replace('Audio-MIDI','Звук Windows')
    return value


def relabel(text):
    # Only for cached application status messages, never radio or user data.
    if current == 'en':
        return english.get(text,text)
    return next((source for source,target in english.items() if target==text),text)

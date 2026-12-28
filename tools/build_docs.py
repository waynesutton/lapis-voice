"""Build docs/ from the in-app guide: one page with no scripts, plus a moving SVG of each face.

The same page works on GitHub Pages and as a Threadbear Print.
Run from the project folder: python3 tools/build_docs.py
"""
import base64, re, sys
from math import pi, sin, sqrt
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from expressions import POSES, doze, ease

INFO = {
    'neutral': 'Resting', 'warm': 'Greeting or thanks', 'curious': 'Asking you something', 'delighted': 'Good news',
    'unsure': 'Not certain', 'surprised': 'Did not expect that', 'calm': 'Winding down', 'listening': 'Hearing you',
    'thinking': 'Working on a reply', 'speaking': 'Mouth follows the voice', 'reading': 'Eyes scan a line (preview only)',
    'done': 'Nod and wink (preview only)', 'error': 'Something went wrong', 'sleep': 'Yawns, then dozes when idle'}
LOOP = {'thinking': 8.2, 'speaking': 3.7, 'reading': 6.6, 'done': 6.6, 'error': 6, 'sleep': 14.75}


def frame(name, t, loop):
    """Settled pose at t, as (x, y, roll, h, smile, dots, opening, slope, arch, asym, width)."""
    if name == 'sleep':
        return doze(t)
    turn = lambda speed: sin(2 * pi * max(1, round(speed * loop / 2 / pi)) * t / loop)  # Whole cycles, so it loops.
    h, slope, arch, smile, tilt, asym, lift = POSES[name]
    x, y, dots, mouth = 0, 2 * turn(1.7) - lift, (), 9 if name == 'surprised' else 0
    if name == 'listening' and t < .52:
        y += 9 * sin(pi * t / .52) ** 2
    if name == 'thinking':
        x, y = 13 * turn(2.3), y - 10
        cycles = round(7 * loop / 2 / pi)
        dots = tuple(3.5 + 1.6 * sin(2 * pi * cycles * t / loop - i * 1.4) for i in range(3))
    if name == 'speaking':
        mouth = 4 + 13 * turn(8) ** 2
        y -= mouth * .14
    if name == 'reading':
        line = t % 1.65
        x = 32 * (ease(line / 1.3) - ease((line - 1.3) / .35)) - 16
        y += 4 * sin(pi * (line - 1.3) / .35) ** 2 if line > 1.3 else 0
    if name == 'done' and t % 2.2 < .66:
        wink = sin(pi * (t % 2.2) / .66) ** 2
        y, asym = y + 12 * wink, asym - 5 * wink
    if name == 'error' and t % 2 < .85:
        beat = pi * (t % 2) / .85
        x += 10 * sin(4 * beat) * sin(beat)
    blink = min(1, abs(t - 2.5) * 9)
    return 200 + x, 104 + y, tilt, 1 + h * blink, smile, dots, mouth, slope, arch, asym * blink, 45


def shape(roll, h, smile, opening, slope, arch, asym, width):
    """The outline that lapis_face.draw() fills, around the face centre."""
    parts = []
    def outline(columns):
        top = [(x, y - r) for x, y, r in columns]
        parts.append('M' + 'L'.join(f'{x:.0f} {y:.1f}' for x, y in top + [(x, y + r) for x, y, r in reversed(columns)]) + 'Z')
    for side in (-1, 1):
        height = max(1, h + side * asym)
        edge = min(height, 3)
        outline([(side * 66 + i, -31 + (side * 66 + i) * roll - side * i * slope + arch * ((i / 29) ** 2 - .5),
                  height - edge + edge * sqrt(1 - (max(0, abs(i) - 26) / 3) ** 2)) for i in (-29, -28, -26, -14, 0, 14, 26, 28, 29)])
    span = [k / 8 * (width - 3) for k in range(-8, 9)]
    outline([(i - roll * 51, 51 + i * roll - smile * (i / (width - 3)) ** 2,
              sqrt(12.25 - max(0, abs(i) - width + 3) ** 2) + opening * sqrt(max(0, 1 - (i / width) ** 2)))
             for i in [-width, 1 - width, *span, width - 1, width]])
    return ''.join(parts).replace('.0', '').replace('-0 ', '0 ')


def animate(attribute, times, values, loop, tag='animate', extra=''):
    keep = [i for i in range(len(values)) if i in (0, len(values) - 1) or not values[i - 1] == values[i] == values[i + 1]]
    if len({values[i] for i in keep}) == 1:
        return ''
    keys = ';'.join(f'{times[i] / loop:.4g}' for i in keep)
    return f'<{tag} attributeName="{attribute}"{extra} dur="{loop}s" repeatCount="indefinite" keyTimes="{keys}" values="{";".join(values[i] for i in keep)}"/>'


def face(name, moving=True):
    loop = LOOP.get(name, 7.4)
    still = frame(name, 4.75 if name == 'sleep' else .33 if name == 'done' else 1, loop)
    def draw(state, tracks=('', '', ('', '', ''))):
        x, y, roll, h, smile, dots, opening, slope, arch, asym, width = state
        circles = ''.join(f'<circle cx="{182 + 18 * n}" cy="196" r="{r:.1f}">{tracks[2][n]}</circle>' for n, r in enumerate(dots))
        return f'<g transform="translate({x:.1f} {y:.1f})">{tracks[0]}<path d="{shape(roll, h, smile, opening, slope, arch, asym, width)}">{tracks[1]}</path></g>{circles}'
    if not moving:
        return draw(still)
    count = round(loop / (.05 if name == 'speaking' else .1))
    times = [loop * i / count for i in range(count + 1)]
    states = [frame(name, t, loop) for t in times]
    if name == 'sleep':  # Ease back awake, so the loop has no jump.
        for i, t in enumerate(times):
            u = ease((t - loop + .7) / .7)
            states[i] = tuple(a if n == 5 else a + (b - a) * u for n, (a, b) in enumerate(zip(states[i], states[0])))
    move = animate('transform', times, [f'{s[0]:.1f} {s[1]:.1f}' for s in states], loop, 'animateTransform', ' type="translate"')
    form = animate('d', times, [shape(s[2], s[3], s[4], *s[6:]) for s in states], loop)
    dots = [animate('r', times, [f'{s[5][n]:.1f}' for s in states], loop) for n in range(len(states[0][5]))]
    return draw(states[0], (move, form, dots))


def svg(inner, name):
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 400 240" role="img" aria-label="{name.title()} face">'
            f'<rect width="400" height="240" rx="28"/><g fill="#fff">{inner}</g></svg>')


def gallery():
    cards = ''.join(f'<figure>{svg(f"""<g class="still">{face(n, False)}</g><g class="move">{face(n)}</g>""", n)}'
                    f'<figcaption><strong>{n.title()}</strong>{text}</figcaption></figure>' for n, text in INFO.items())
    return f'<div class="faces"><input type="checkbox" id="motion" checked><label for="motion">Move the faces</label><div class="grid">{cards}</div></div>'


CSS = """
@font-face{font-family:VT323;src:url(data:font/woff2;base64,@vt323@)}
@font-face{font-family:"DM Sans";font-weight:400;src:url(data:font/woff2;base64,@dm-sans-regular@)}
@font-face{font-family:"DM Sans";font-weight:700;src:url(data:font/woff2;base64,@dm-sans-bold@)}
:root{--bg:#f4f3ee;--panel:#fffefa;--ink:#201f1c;--body:#353431;--muted:#65635e;--soft:#f3f2ee;--line:#d9d7cf;--brand:#cb5105;--accent:#a53d06;--accent-bg:#ffecdc}
@media (prefers-color-scheme: dark){:root{--bg:#151411;--panel:#21201d;--ink:#faf8f0;--body:#e1dfd7;--muted:#b9b6ac;--soft:#2b2a26;--line:#3b3933;--brand:#ff822f;--accent:#ffa265;--accent-bg:#402a1c}}
*{box-sizing:border-box}
html{background:var(--bg);scroll-padding-top:20px}
body{margin:0;color:var(--body);font:16px/1.6 "DM Sans",system-ui,sans-serif;overflow-wrap:anywhere}
main{max-width:1024px;margin:auto;padding:28px 20px 48px}
header{display:flex;align-items:center;gap:12px;padding-bottom:20px;border-bottom:1px solid var(--line);font:400 32px/1 VT323,monospace;color:var(--ink)}
header svg{width:56px;height:34px;border-radius:6px}header span{color:var(--brand)}
.repo{margin-inline-start:auto;font:700 15px/1.4 "DM Sans",system-ui,sans-serif}
h1,h2,h3{color:var(--ink);line-height:1.25;margin:0}h1{font-size:32px;letter-spacing:-.04em}h2{font-size:22px;letter-spacing:-.03em}h3{font-size:17px;margin:26px 0 4px}
p{margin:12px 0 0}a{color:var(--accent)}a:focus-visible,input:focus-visible,summary:focus-visible{outline:2px solid var(--accent);outline-offset:3px}
.lead{font-size:18px}.meta{color:var(--muted);font-size:14px}
.demo{display:block;width:100%;aspect-ratio:16/9;margin-top:20px;border-radius:12px;background:var(--soft)}
.layout{display:grid;grid-template-columns:220px minmax(0,1fr);gap:32px;margin-top:28px}
nav{position:sticky;top:20px;align-self:start}nav strong{display:block;font-size:14px;color:var(--muted);padding:0 12px 8px}
nav a{display:block;padding:9px 12px;border-radius:9px;color:var(--body);text-decoration:none;font-size:15px}nav a:hover{background:var(--accent-bg);color:var(--accent)}
article{background:var(--panel);border-radius:18px;padding:36px;min-width:0}
section{border-top:1px solid var(--line);margin-top:28px;padding-top:26px}
code{font:14px/1.5 ui-monospace,Menlo,Consolas,monospace;background:var(--soft);padding:2px 4px;border-radius:4px}
pre,.doc-note{background:var(--soft);border-radius:12px;padding:14px 16px;margin:16px 0 0}pre{white-space:pre-wrap}pre code{padding:0;background:none}
.doc-note{border-inline-start:3px solid var(--accent);font-size:15px}.guide{display:inline-block;margin-top:14px;font-size:14px}
.doc-list,ol,ul{margin:12px 0 0;padding-inline-start:24px}li{padding:4px 0}
table{width:100%;border-collapse:collapse;font-size:15px;margin-top:16px}th,td{text-align:start;vertical-align:top;padding:10px 12px 10px 0;border-bottom:1px solid var(--line)}th{color:var(--ink)}
.faces{margin-top:18px}.faces label{padding-inline-start:8px;font-weight:700;color:var(--ink)}.faces input{width:20px;height:20px;vertical-align:-4px;accent-color:var(--accent)}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(150px,1fr));gap:18px;margin-top:16px}figure{margin:0}figure svg{display:block;width:100%}
figcaption{font-size:14px;line-height:1.4;color:var(--muted);margin-top:8px}figcaption strong{display:block;color:var(--ink)}
.move{display:none}
@media (prefers-reduced-motion: no-preference){.move{display:inline}.still{display:none}#motion:not(:checked)~.grid .move{display:none}#motion:not(:checked)~.grid .still{display:inline}}
@media (prefers-reduced-motion: reduce){#motion,#motion+label{display:none}}
@media (max-width:820px){.layout{grid-template-columns:minmax(0,1fr);gap:16px}nav{position:static;display:grid;grid-template-columns:1fr 1fr;gap:4px}nav strong{grid-column:1/-1}article{padding:22px 18px}
thead{display:none}tr{display:block;padding:10px 0;border-bottom:1px solid var(--line)}td{display:block;padding:1px 0;border:0}td:first-child{font-weight:700;color:var(--ink)}}
@media print{nav,.demo,#motion,#motion+label,.move,.guide{display:none!important}.still{display:inline!important}.layout{display:block}article{padding:0}figure,pre,tr{break-inside:avoid}h2,h3{break-after:avoid}}
"""

INSTALL = """<section aria-labelledby="install"><h2 id="install">Install</h2>
<p>You need a Lapis with CPython 3.13, and an ElevenLabs, OpenAI or Gemini API key. Run these commands in a Lapis terminal, from the unpacked project folder. Get it from <a href="https://github.com/waynesutton/lapis-voice">the GitHub repository</a>. Keep the folder where it is afterwards, because the app runs from there.</p>
<ol><li>Download the checked dependencies and start the app. The download is about 45 MB. It needs no root access.
<pre><code>/usr/bin/python3 install.py --service</code></pre></li>
<li>Get your setup code in a private terminal. The first run creates it.
<pre><code>python3 ~/.local/bin/lapis-voice-code show</code></pre></li>
<li>In the Lapis app, open <strong>Settings → Web apps</strong> and choose port <strong>8765</strong>. Sign in with the code.</li>
<li>Open <strong>Setup → Provider</strong>, add an ElevenLabs, OpenAI or Gemini key and choose it under <strong>Use for calls</strong>.</li>
<li>Bring <strong>Lapis Voice</strong> to the front on the device, then tap <strong>Talk now</strong> or type a question.</li></ol>
<p>A new ElevenLabs agent can talk, but starts without web search or Lapis tools. To add search, see <a href="#tools">Web search and tools</a>.</p>
<h3>Remove it</h3>
<p>This stops the app and removes its service. Your keys, notes and tasks stay in <code>~/.config/lapis-face</code> until you delete that folder.</p>
<pre><code>/usr/bin/python3 install.py --uninstall</code></pre></section>
"""


def page():
    guide = (ROOT / 'static/guide.html').read_text()
    article = re.search(r'<article[^>]*>\s*<h1>.*?</h1>(.*)</article>', guide, re.S)[1]
    article, found = re.subn(r'<div id="guide-faces"[^>]*></div>', lambda _: gallery(), article)
    assert found == 1
    links = re.findall(r'<a href="(#[\w-]+)">([^<]+)</a>', re.search(r'<nav class="doc-index".*?</nav>', guide, re.S)[0])
    nav = ''.join(f'<a href="{h}">{t}</a>' for h, t in [('#install', 'Install'), *links])
    css = re.sub(r'@([\w-]+)@', lambda m: base64.b64encode((ROOT / f'static/fonts/{m[1]}.woff2').read_bytes()).decode(), CSS)
    body = f"""<main id="top"><header>{svg(face('warm', False), 'Lapis Voice')}<div>Lapis <span>Voice</span></div><a class="repo" href="https://github.com/waynesutton/lapis-voice">GitHub</a></header>
<div class="layout"><nav aria-label="Contents"><strong>Contents</strong>{nav}</nav>
<article><h1>Lapis Voice</h1>
<p class="lead">A talking face for your Lapis. Say “Hey Lapis,” tap Talk now or type a question. It answers through ElevenLabs, OpenAI Live or Google Gemini with an animated face, and you manage it from a private page on your Lapis.</p>
<p class="meta">Preview. Unofficial project, not affiliated with Pamir, ElevenLabs, OpenAI, Google or Exa.</p>
<video class="demo" controls playsinline preload="metadata" poster="og.png" src="demo.mp4" aria-label="Lapis Voice demo, 25 seconds with sound"><a href="demo.mp4">Watch the demo</a></video>
{INSTALL}{article}</article></div></main>"""
    # Threadbear adds a <base target="_blank">, so links within the page must name their own target.
    body = re.sub(r'<a ((?:class="\w+" )?)href="#', r'<a \1target="_self" href="#', body)
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Lapis Voice</title><meta name="description" content="A talking face for your Lapis. Install it, set it up and see its 14 faces.">
<meta property="og:title" content="Lapis Voice"><meta property="og:description" content="A talking face for your Lapis."><meta property="og:image" content="og.png">
<style>{css}</style></head><body>
{body}
</body></html>
"""


if __name__ == '__main__':
    out = ROOT / 'docs'
    (out / 'faces').mkdir(parents=True, exist_ok=True)
    for name in INFO:
        (out / 'faces' / f'{name}.svg').write_text(svg(face(name), name))
    html = page()
    assert not re.search(r'<script|\son\w+=|src="http', html, re.I) and len(html) < 700_000
    (out / 'index.html').write_text(html)
    print('docs/index.html', len(html), 'characters,', len(INFO), 'faces')

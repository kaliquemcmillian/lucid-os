import textwrap
W, H = 612, 792
L = 72
body = [
 ("p", "Hi, and welcome."),
 ("p", "This computer is yours now, and I'm here to keep it fast, clean and private, so you can focus on the work you love."),
 ("h", "A FEW THINGS TO KNOW"),
 ("b", "Nothing is hidden. Everything I do on my own is in Settings, and you can turn any of it off."),
 ("b", "Your work stays yours. Your files never leave this computer unless you send them."),
 ("b", "I clean up after myself. Every update tidies what I no longer need. Settings › Storage shows what I cleaned."),
 ("b", "I can talk. Pick a voice in Settings › Accessibility › Lucid's voice."),
 ("b", "Your apps are one tap away in Welcome › Your Apps, and Claude is built right in."),
 ("b", "Something not right? Lucid Doctor checks and fixes things, or press Report a Problem."),
 ("p", "Lucid was made for creative people who just get it: not the most of everything, just the right things, done well."),
 ("p", "Make something great."),
]
def esc(s): return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
out = []
y = 230
for kind, text in body:
    if kind == "h":
        y += 8
        out.append(f'<text x="{L}" y="{y}" font-family="Michroma" font-size="9.5" letter-spacing="3" fill="#8F7BFF">{esc(text)}</text>')
        y += 22
        continue
    width = 78 if kind == "p" else 72
    lines = textwrap.wrap(text, width)
    for i, ln in enumerate(lines):
        x = L if kind == "p" else L + 18
        if kind == "b" and i == 0:
            out.append(f'<circle cx="{L+5}" cy="{y-4}" r="3" fill="#8F7BFF"/>')
        out.append(f'<text x="{x}" y="{y}" font-family="Inter" font-size="12" fill="#E4E0F7">{esc(ln)}</text>')
        y += 18.5
    y += 10 if kind == "b" else 14
svg = f'''<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}">
<defs>
 <radialGradient id="glow" cx="0.85" cy="0.05" r="0.75"><stop offset="0" stop-color="#3B2F8F" stop-opacity="0.55"/><stop offset="1" stop-color="#0B0918" stop-opacity="0"/></radialGradient>
 <linearGradient id="line" x1="0" x2="1"><stop offset="0" stop-color="#8F7BFF"/><stop offset="1" stop-color="#8F7BFF" stop-opacity="0"/></linearGradient>
</defs>
<rect width="{W}" height="{H}" fill="#0B0918"/>
<rect width="{W}" height="{H}" fill="url(#glow)"/>
<g transform="translate({L},62) scale(0.16)"><path d="M0,0 h72 v196 a84,84 0 0 0 84,84 h104 v72 h-104 a156,156 0 0 1 -156,-156 z" fill="#8F7BFF"/><circle cx="192" cy="96" r="30" fill="#F1EEFF"/></g>
<text x="{L}" y="150" font-family="Michroma" font-size="25" letter-spacing="5" fill="#F1EEFF">WELCOME TO <tspan fill="#8F7BFF">LUCID</tspan></text>
<rect x="{L}" y="170" width="300" height="2" fill="url(#line)"/>
<text x="{L}" y="196" font-family="Inter" font-size="11" fill="#A39DC7">A letter for you, from your new computer</text>
{chr(10).join(out)}
<text x="{L}" y="{y+16}" font-family="Michroma" font-size="15" letter-spacing="4" fill="#F1EEFF">LUCID</text>
<rect x="{L}" y="{H-70}" width="{W-2*L}" height="1" fill="#2A2650"/>
<text x="{L}" y="{H-48}" font-family="Inter" font-size="9" fill="#7E78A8">Lucid OS by Kalique McMillian Productions</text>
<text x="{W-L}" y="{H-48}" text-anchor="end" font-family="Inter" font-size="9" fill="#7E78A8">support@kaliquemcmillianproductions.com</text>
</svg>'''
open(__import__("sys").argv[1], "w").write(svg)
print("end y", y)

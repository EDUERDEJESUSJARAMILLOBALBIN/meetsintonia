"""Puts the site together in `_site/`: the pages of this folder plus the fonts, logos and screenshots of the project.

The site keeps no copy of those files, so they cannot drift from the ones the panel and the README use.
Run it from anywhere: `python3 site/build.py`, then `python3 -m http.server -d _site 8800` to look at it.
"""
import shutil
from pathlib import Path

SITE = Path(__file__).resolve().parent
ROOT = SITE.parent
OUTPUT = ROOT / '_site'
PAGES = ('index.html', 'es/index.html', 'site.css')
ASSETS = {
    'fonts': (ROOT / 'meetintune/panel/fonts', ('RedHatDisplay.ttf', 'RedHatText.ttf', 'RedHatMono.ttf', 'OFL.txt')),
    'brand': (ROOT / 'meetintune/panel/brand', ('icon.svg', 'logo-on-dark.svg', 'favicon.ico', 'apple-touch-icon.png')),
    'screenshots': (ROOT / 'docs/screenshots', ('panel.png', 'answers.png', 'reply-language.png', 'social-card.png')),
}


def build(output=OUTPUT):
    if output.exists():
        shutil.rmtree(output)
    for page in PAGES:
        target = output / page
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(SITE / page, target)
    for folder, (source, names) in ASSETS.items():
        (output / 'assets' / folder).mkdir(parents=True)
        for name in names:
            shutil.copyfile(source / name, output / 'assets' / folder / name)
    # GitHub Pages would otherwise run the pages through Jekyll.
    (output / '.nojekyll').write_text('')
    return output


if __name__ == '__main__':
    print(build())

#!/usr/bin/env python3
"""Check the published multilingual homepage and structured identity after a build."""
from __future__ import annotations

import argparse
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import sys
import xml.etree.ElementTree as ET


class Page(HTMLParser):
    def __init__(self):
        super().__init__()
        self.lang = ''
        self.links = []
        self.language_links = []
        self.json_blocks = []
        self.in_json = False
        self.json_text = ''
        self.in_h1 = False
        self.h1 = ''

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == 'html':
            self.lang = attrs.get('lang', '')
        if tag == 'link':
            self.links.append(attrs)
        if tag == 'a' and 'lang-btn' in attrs.get('class', '').split():
            self.language_links.append(attrs)
        if tag == 'script' and attrs.get('type') == 'application/ld+json':
            self.in_json, self.json_text = True, ''
        if tag == 'h1':
            self.in_h1 = True

    def handle_data(self, data):
        if self.in_json:
            self.json_text += data
        if self.in_h1:
            self.h1 += data

    def handle_endtag(self, tag):
        if tag == 'script' and self.in_json:
            self.json_blocks.append(json.loads(self.json_text))
            self.in_json = False
        if tag == 'h1':
            self.in_h1 = False


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', nargs='?', default='dist')
    parser.add_argument('--domain', default='hbclass.com.br')
    args = parser.parse_args()
    folder = Path(args.directory)
    base = f'https://{args.domain}/'
    expected_languages = {'pt-BR': base, 'en': base + 'en.html', 'x-default': base}
    config = (folder / 'config.js').read_text(encoding='utf-8')

    def config_value(key):
        match = re.search(r'\b' + re.escape(key) + r"\s*:\s*'([^']+)'", config)
        if not match:
            raise ValueError(f'Configuração ausente: {key}')
        return match.group(1)

    identities = []
    for filename, lang, canonical, headline in [
        ('index.html', 'pt-BR', base, 'Transporte Executivo'),
        ('en.html', 'en', base + 'en.html', 'Executive Chauffeur Service'),
    ]:
        page = Page()
        page.feed((folder / filename).read_text(encoding='utf-8'))
        assert page.lang == lang, f'{filename}: idioma incorreto'
        assert headline in page.h1, f'{filename}: título principal não corresponde ao idioma'
        assert [x.get('href') for x in page.links if x.get('rel') == 'canonical'] == [canonical], f'{filename}: canonical incorreto'
        alternates = {x.get('hreflang'): x.get('href') for x in page.links if x.get('rel') == 'alternate'}
        assert alternates == expected_languages, f'{filename}: hreflang incorreto'
        assert {x.get('href') for x in page.language_links} == {'./', 'en.html'}, f'{filename}: links de idioma ausentes'
        organizations = [x for x in page.json_blocks if x.get('@type') == 'Organization']
        assert len(organizations) == 1, f'{filename}: identidade estruturada ausente ou duplicada'
        org = organizations[0]
        assert org.get('name') == 'High Business Class' and org.get('url') == base, f'{filename}: nome ou URL incorreto'
        assert re.sub(r'\D', '', org.get('telephone', '')) == config_value('whatsapp'), f'{filename}: telefone inconsistente'
        assert org.get('email') == config_value('email'), f'{filename}: e-mail inconsistente'
        assert config_value('instagramUrl') in org.get('sameAs', []), f'{filename}: Instagram inconsistente'
        identities.append(org)
    assert identities[0] == identities[1], 'Identidade estruturada difere entre os idiomas'
    sitemap = ET.parse(folder / 'sitemap.xml')
    urls = {e.text for e in sitemap.findall('.//{http://www.sitemaps.org/schemas/sitemap/0.9}loc')}
    assert urls == {base, base + 'en.html'}, 'Sitemap inconsistente com as páginas'
    print('SEO verificado: idiomas, canonical, hreflang, links, identidade e sitemap.')


if __name__ == '__main__':
    try:
        main()
    except (AssertionError, OSError, ValueError, ET.ParseError) as error:
        print(f'Verificação de SEO falhou: {error}', file=sys.stderr)
        sys.exit(1)

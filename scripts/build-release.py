#!/usr/bin/env python3
"""Prepare the public homepage with shared file and media checks; no deployment."""
from __future__ import annotations

import argparse
import hashlib
from html.parser import HTMLParser
from html import escape, unescape
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
from urllib.parse import unquote, urlsplit

from public_policy import is_public_path, media_signature_error, secret_kinds

ROOT = Path(__file__).resolve().parents[1]


def english_homepage(html: str) -> str:
    """Render the existing, reviewed English translations into the HTML response."""
    def translate_text(match):
        tag, attrs, original = match.groups()
        translated = re.search(r'\bdata-en="([^"]*)"', attrs)
        if not translated:
            raise RuntimeError(f"Tradução inglesa ausente em {tag}.")
        if not re.search(r'\bdata-pt=', attrs):
            attrs += f' data-pt="{escape(unescape(original), quote=True)}"'
        return f'<{tag}{attrs}>{escape(unescape(translated.group(1)))}</{tag}>'

    expected = len(re.findall(r'\bdata-i18n="[^"]*"', html))
    html, translated_count = re.subn(r'<([a-z][\w-]*)([^<>]*\bdata-i18n="[^"]*"[^<>]*)>([^<>]*)</\1>', translate_text, html, flags=re.I)
    if translated_count != expected:
        raise RuntimeError("Elementos traduzíveis devem conter apenas texto; revise o HTML antes de publicar.")

    def translate_privacy(match):
        tag, attrs = match.group(1), match.group(2)
        translated = re.search(r'\bdata-privacy-en="([^"]*)"', attrs)
        if not translated:
            raise RuntimeError(f"Tradução de privacidade ausente em {tag}.")
        return f'<{tag}{attrs}>{escape(unescape(translated.group(1)))}</{tag}>'

    expected = len(re.findall(r'\bdata-privacy-pt="[^"]*"', html))
    html, translated_count = re.subn(r'<([a-z][\w-]*)([^<>]*\bdata-privacy-pt="[^"]*"[^<>]*)>([^<>]*)</\1>', translate_privacy, html, flags=re.I)
    if translated_count != expected:
        raise RuntimeError("Elementos de privacidade traduzíveis devem conter apenas texto.")

    def translate_attributes(match):
        tag = match.group(0)
        for suffix, attribute in (("aria", "aria-label"), ("alt", "alt"), ("placeholder", "placeholder")):
            translated = re.search(r'\bdata-en-' + suffix + r'="([^"]*)"', tag)
            original = re.search(r'(?<![\w-])' + attribute + r'="([^"]*)"', tag)
            if translated and original:
                if not re.search(r'\bdata-pt-' + suffix + r'=', tag):
                    tag = tag[:-1] + f' data-pt-{suffix}="{original.group(1)}">'
                tag = re.sub(r'(?<![\w-])' + attribute + r'="[^"]*"', lambda _: attribute + '="' + translated.group(1) + '"', tag, count=1)
        privacy_aria = re.search(r'\bdata-privacy-aria-en="([^"]*)"', tag)
        if privacy_aria:
            tag = re.sub(r'(?<![\w-])aria-label="[^"]*"', lambda _: 'aria-label="' + privacy_aria.group(1) + '"', tag, count=1)
        return tag

    html = re.sub(r'<[a-z][^<>]*>', translate_attributes, html, flags=re.I)
    # Static defaults mirror the initial English values rendered by the controls.
    for pt, en in {
        'Medidas de referência, sem expansão: 68 × 45 × 28 cm.': 'Reference dimensions, without expansion: 68 × 45 × 28 cm.',
        '>Até 4</strong>': '>Up to 4</strong>',
        '>malas médias</span>': '>medium suitcases</span>',
        'aria-label="Aproximadamente ': 'aria-label="Approximately ',
        'Terceira fileira rebatida. Referência da versão de sete lugares.': 'Third row folded. Seven-seat version reference.',
        'Terceira fileira rebatida. Referência do modelo 2026 de sete lugares.': 'Third row folded. 2026 seven-seat model reference.',
        '>Selecione o veículo</option>': '>Select a vehicle</option>',
    }.items():
        html = html.replace(pt, en)
    html = html.replace('href="privacidade.html"', 'href="privacidade.html?lang=en"')
    return html.replace('<html lang="pt-BR"', '<html lang="en"', 1)


def organization_data(source: Path, domain: str) -> dict:
    config = (source / "config.js").read_text(encoding="utf-8")
    def value(key):
        match = re.search(r'^\s*' + re.escape(key) + r":\s*'([^']*)'", config, re.M)
        if not match:
            raise RuntimeError(f"Campo {key} ausente em config.js.")
        return match.group(1)
    phone = value("whatsapp")
    if not re.fullmatch(r'\d{10,15}', phone):
        raise RuntimeError("Número de contato inválido em config.js.")
    url = f"https://{domain}/"
    return {"@context": "https://schema.org", "@type": "Organization", "@id": url + "#organization",
            "name": "High Business Class", "url": url, "telephone": "+" + phone,
            "email": value("email"), "logo": url + "assets/logo-transparente.png", "sameAs": [value("instagramUrl")]}


def seo_homepage(html: str, domain: str, language: str, organization: dict) -> str:
    """Use absolute, reciprocal language URLs for the deployed domain."""
    english = language == "en"
    path = "en.html" if english else ""
    url = f"https://{domain}/{path}"
    title = "High Business Class | Executive Chauffeur Service of Distinction" if english else "High Business Class | Transporte Executivo de Alto Padrão"
    description = ("Executive transportation in São Paulo for airports, business, events and travel. Discover High Business Class and request a tailored quote." if english else "Transporte executivo em São Paulo para aeroportos, empresas, eventos e viagens. Conheça a High Business Class e solicite um orçamento personalizado.")
    html = re.sub(r'<title>.*?</title>', f'<title>{escape(title)}</title>', html, count=1)
    for selector in ('name="description"', 'property="og:description"'):
        html = re.sub(r'(<meta ' + selector + r' content=")[^"]*(">)', lambda m: m.group(1) + escape(description, quote=True) + m.group(2), html, count=1)
    html = re.sub(r'(<meta property="og:title" content=")[^"]*(">)', lambda m: m.group(1) + escape(title, quote=True) + m.group(2), html, count=1)
    html = html.replace('property="og:locale" content="pt_BR"', 'property="og:locale" content="en_US"' if english else 'property="og:locale" content="pt_BR"')
    links = (f'<link rel="canonical" href="{url}">'
             f'<link rel="alternate" hreflang="pt-BR" href="https://{domain}/">'
             f'<link rel="alternate" hreflang="en" href="https://{domain}/en.html">'
             f'<link rel="alternate" hreflang="x-default" href="https://{domain}/">'
             f'<meta property="og:url" content="{url}">'
             f'<meta property="og:image" content="https://{domain}/assets/hero-capa-horizontal.webp">'
             '<meta name="twitter:card" content="summary_large_image">'
             '<script type="application/ld+json">' + json.dumps(organization, ensure_ascii=False).replace('<', '\\u003c') + '</script>')
    html = html.replace('</head>', links + '</head>', 1)
    # Normal links make both languages discoverable and usable without JavaScript.
    html, language_links = re.subn(r'<button type="button" class="lang-btn(?: active)?" data-lang="(pt|en)" aria-pressed="(?:true|false)" lang="([^"]+)">(PT|EN)</button>',
                  lambda m: f'<a class="lang-btn{(" active" if m.group(1) == language else "")}" href="{("en.html" if m.group(1) == "en" else "./")}" lang="{m.group(2)}"' + (' aria-current="page"' if m.group(1) == language else '') + f'>{m.group(3)}</a>', html)
    if language_links != 2:
        raise RuntimeError("Não foi possível gerar os dois links de idioma no HTML publicado.")
    return html


def local_reference(value: str) -> bool:
    return bool(value and not value.startswith(("#", "//")) and not urlsplit(value).scheme)


class References(HTMLParser):
    def __init__(self):
        super().__init__()
        self.paths = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        for key in ("src", "href", "data-src", "poster"):
            value = attrs.get(key, "")
            if local_reference(value):
                self.paths.append(value)
        srcset = attrs.get("srcset", "")
        if srcset and not srcset.startswith("data:"):
            self.paths.extend(item.split()[0] for item in srcset.split(",") if item.split() and local_reference(item.split()[0]))


def manifest_sources(value):
    if isinstance(value, dict):
        for key, item in value.items():
            if key in {"src", "image", "poster"} and isinstance(item, str) and local_reference(item):
                yield item
            else:
                yield from manifest_sources(item)
    elif isinstance(value, list):
        for item in value:
            yield from manifest_sources(item)


def verify_references(folder: Path) -> int:
    """Verify HTML, CSS, gallery manifest and literal JS asset references."""
    references = []
    for path in folder.glob("*.html"):
        parser = References()
        parser.feed(path.read_text(encoding="utf-8"))
        references.extend((path, value) for value in parser.paths)
    for path in folder.glob("*.css"):
        css = path.read_text(encoding="utf-8")
        for match in re.finditer(r"url\(\s*(['\"]?)(.*?)\1\s*\)", css):
            if local_reference(match.group(2)):
                references.append((path, match.group(2)))
    manifest = folder / "media-config.js"
    if manifest.is_file():
        match = re.search(r"window\.HBC_MEDIA\s*=\s*(\{.*\})\s*;\s*$", manifest.read_text(encoding="utf-8"), re.S)
        if not match:
            raise RuntimeError("Manifesto de mídia inválido; esperado objeto JSON em window.HBC_MEDIA.")
        references.extend((manifest, value) for value in manifest_sources(json.loads(match.group(1))))
    for path in folder.glob("*.js"):
        for match in re.finditer(r"[\"']?(?:src|image|poster)[\"']?\s*:\s*[\"'](assets/[^\"']+)[\"']", path.read_text(encoding="utf-8")):
            references.append((path, match.group(1)))
    missing = []
    for owner, value in references:
        local = unquote(urlsplit(value).path)
        if not local:
            continue
        target = ((folder / local.lstrip("/")) if local.startswith("/") else (owner.parent / local)).resolve()
        valid = target.is_relative_to(folder) and (target.is_file() or (target / "index.html").is_file())
        if not valid:
            missing.append(f"{owner.relative_to(folder)}: {value}")
    if missing:
        raise RuntimeError("Recursos locais ausentes ou fora da publicação: " + "; ".join(sorted(set(missing))))
    return len(references)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", required=True, choices=("evolucao",))
    parser.add_argument("--output", default="dist")
    parser.add_argument("--domain", default="hbclass.com.br")
    args = parser.parse_args()
    if len(args.domain) > 253 or any(not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label) for label in args.domain.split(".")):
        parser.error("Use somente o hostname do domínio, sem protocolo ou caminho.")
    source = ROOT / "versoes" / args.version
    output = (ROOT / args.output).resolve()
    if not output.is_relative_to(ROOT) or output == ROOT or output.relative_to(ROOT).parts[0] not in {"dist", "release"}:
        parser.error("A saída deve ficar em dist/ ou release/, separada dos arquivos de origem.")
    marker = output / ".hbc-release.json"
    if output.exists() and not marker.is_file():
        parser.error("A pasta de saída já existe e não foi gerada por este script.")
    subprocess.run([sys.executable, str(ROOT / "scripts/update-galleries.py"), "--site", str(source)], check=True)
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = Path(tempfile.mkdtemp(prefix=".hbc-build-", dir=output.parent)).resolve()
    copied = 0
    excluded = 0
    try:
        for path in sorted(source.rglob("*")):
            if not path.is_file() and not path.is_symlink():
                continue
            relative = path.relative_to(ROOT)
            if not is_public_path(relative):
                excluded += 1
                continue
            if path.is_symlink() or any(parent.is_symlink() for parent in path.parents if parent != ROOT):
                raise RuntimeError(f"Arquivo público deve ser real, sem link simbólico: {relative}")
            error = media_signature_error(path)
            if error:
                raise RuntimeError(f"{relative}: {error}")
            categories = secret_kinds(path.read_bytes())
            if categories:
                raise RuntimeError(f"{relative}: possível credencial ({', '.join(categories)}); valores não exibidos.")
            target = temporary / path.relative_to(source)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, target)
            copied += 1
        index = temporary / "index.html"
        html = index.read_text(encoding="utf-8")
        # A changed gallery manifest must receive a new URL, so an older cached
        # manifest cannot be combined with the current HTML's first image.
        media_version = hashlib.sha256((temporary / "media-config.js").read_bytes()).hexdigest()[:16]
        html, replacements = re.subn(
            r'src="media-config\.js(?:\?[^"#]*)?"',
            f'src="media-config.js?v={media_version}"', html,
        )
        if replacements != 1:
            raise RuntimeError("Esperada uma referência ao manifesto de mídia na página inicial.")
        organization = organization_data(source, args.domain)
        (temporary / "en.html").write_text(seo_homepage(english_homepage(html), args.domain, "en", organization), encoding="utf-8")
        index.write_text(seo_homepage(html, args.domain, "pt", organization), encoding="utf-8")
        privacy = temporary / "privacidade.html"
        privacy.write_text(privacy.read_text(encoding="utf-8").replace('<html lang="pt-BR"', '<html data-home-en="en.html" lang="pt-BR"', 1), encoding="utf-8")
        (temporary / ".nojekyll").write_text("", encoding="utf-8")
        (temporary / "CNAME").write_text(args.domain + "\n", encoding="utf-8")
        (temporary / "robots.txt").write_text(f"User-agent: *\nAllow: /\nSitemap: https://{args.domain}/sitemap.xml\n", encoding="utf-8")
        (temporary / "sitemap.xml").write_text(
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
            f"<url><loc>https://{args.domain}/</loc></url>"
            f"<url><loc>https://{args.domain}/en.html</loc></url></urlset>\n", encoding="utf-8")
        references = verify_references(temporary)
        (temporary / ".hbc-release.json").write_text(json.dumps({"version": args.version, "domain": args.domain, "files": copied, "references": references}, indent=2) + "\n", encoding="utf-8")
        if output.exists():
            shutil.rmtree(output)
        temporary.replace(output)
    finally:
        if temporary.exists():
            shutil.rmtree(temporary)
    print(f"Versão {args.version} preparada em {output.relative_to(ROOT)}/: {copied} arquivos públicos, {excluded} excluídos e {references} referências verificadas. Nenhum deploy ou DNS alterado.")


if __name__ == "__main__":
    main()

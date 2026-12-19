"""Explicit candidate metadata shared by the three package builders."""
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import tomllib


def private_xcb(root):
    """Remove build paths from DWARF without modifying the shared library input."""
    source = root/'.build/private-lib/libxcb.so.1'
    tools = root/'.build/rustup/toolchains/1.95.0-aarch64-apple-darwin/lib/rustlib'
    objcopy = tools/'aarch64-apple-darwin/bin/rust-objcopy'
    with tempfile.TemporaryDirectory() as folder:
        output = Path(folder)/source.name
        subprocess.run([objcopy, '--strip-debug', source, output], check=True)
        data = output.read_bytes()
    if b'/Users/' in data or b'.debug_info\0' in data:
        raise RuntimeError('Build paths or debug info present in packaged libxcb')
    return data


def office_notices(root, app, doc, add, metadata):
    """Carry the pinned desktop UI, vendor and language notices into the package."""
    source = root/'upstream'/app
    lock = tomllib.loads((source/'Cargo.lock').read_text())
    fonts = next(p for p in lock['package'] if p['name'] == 'epaint_default_fonts')
    if not fonts['source'].startswith('git+https://github.com/storytold/egui.git?'):
        return  # Original previews used registry fonts.
    rev = fonts['source'].split('#')[-1]
    repo = next((root/'.build/cargo/git/checkouts').glob('egui-*/'+rev[:7]))
    if subprocess.check_output(['git', '-C', repo, 'rev-parse', 'HEAD'], text=True).strip() != rev:
        raise RuntimeError('Unexpected epaint font source')
    for path in (repo/'crates/epaint_default_fonts/fonts').glob('*.txt'):
        add(doc+'egui-font-notices/'+path.name, path.read_bytes())
    for path in (source/'licenses').rglob('*'):
        if path.is_file():
            add(doc+str(path.relative_to(source)), path.read_bytes())
    for path in (source/'vendor').rglob('LICENSE*'):
        if path.is_file():
            add(doc+str(path.relative_to(source)), path.read_bytes())
    language = root/'upstream/craft-i18n'
    if (source/'craft-i18n.rev').is_file():
        metadata['craft_i18n_revision'] = (source/'craft-i18n.rev').read_text().strip()
        for name in ('ATTRIBUTION.md', 'LICENSE-APACHE', 'LICENSE-MIT', 'language-data/README.md'):
            add(doc+'craft-i18n/'+name, (language/name).read_bytes())
        for path in (language/'language-data').rglob('*.txt'):
            if 'licence' in str(path.relative_to(language)).lower() or 'license' in path.name.lower():
                add(doc+'craft-i18n/'+str(path.relative_to(language)), path.read_bytes())


def candidate_spec(root, app, version, revision):
    filename = os.environ.get('VAIO_PACKAGE_SPEC')
    if not filename:
        return version, revision
    spec = json.loads(Path(filename).read_text())
    if spec['app'] != app:
        raise SystemExit('Candidate specification belongs to another app')
    version, revision = spec['version'], spec['revision']
    if not re.fullmatch(r'[0-9]+(?:\.[0-9]+){1,3}~vaio[1-9][0-9]*', version):
        raise SystemExit('Unsupported candidate Debian version')
    if not re.fullmatch(r'[0-9a-f]{40}', revision):
        raise SystemExit('Candidate must use a complete source commit')
    source = root/'upstream'/('craft-launcher' if app == 'launcher' else app)
    actual = subprocess.check_output(['git', '-C', str(source), 'rev-parse', 'HEAD'], text=True).strip()
    if actual != revision:
        raise SystemExit('Candidate source does not match package metadata')
    return version, revision

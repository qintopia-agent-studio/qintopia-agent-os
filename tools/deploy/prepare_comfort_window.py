"""Offline packaging from a successful release preview. No extraction or SSH."""
import hashlib
import io
import json
from pathlib import Path
import re
import subprocess
import sys
import tarfile
import zipfile

BUNDLE = 'qintopia-agent-os-deploy-bundle'
ENTRY = 'tools/deploy/comfort_window.py'
REPO = 'qintopia-agent-studio/qintopia-agent-os'


def check(value, message):
    if not value:
        raise ValueError(message)


def prepare(directory, sha, run, output):
    check(re.fullmatch('[0-9a-f]{40}', sha) and re.fullmatch('[1-9][0-9]*', run),
          'invalid approved identity')
    manifest = json.loads((directory / 'artifact-manifest.json').read_bytes())
    check(manifest['schema_version'] == 1 and manifest['artifact_name'] == BUNDLE
          and manifest['repository'] == REPO and manifest['commit_sha'] == sha
          and manifest['run_id'] == run, 'unexpected build identity')

    def verify(name, data):
        records = [row for row in manifest['files'] if row['path'] == name]
        digest = hashlib.sha256(data).hexdigest()
        check(len(records) == 1 and records[0]['sha256'] == digest
              and records[0]['size_bytes'] == len(data), 'invalid manifest entry')
        return digest

    name = BUNDLE + '.tar.gz'
    archive = (directory / name).read_bytes()
    digest = verify(name, archive)
    check((directory / 'SHA256SUMS').read_text() == f'{digest}  {name}\n', 'bad checksum')
    approved = subprocess.check_output(['git', '--no-replace-objects', 'cat-file', 'blob',
                                        sha + ':' + ENTRY])
    member = 'payload/' + ENTRY
    with tarfile.open(fileobj=io.BytesIO(archive), mode='r:gz') as tar:
        matches = [item for item in tar if item.name == member]
        check(len(matches) == 1 and matches[0].isfile() and matches[0].size == len(approved),
              'invalid tool member')
        source = tar.extractfile(matches[0]).read()
    verify(member, source)
    check(source == approved, 'tool differs from approved commit')
    package = io.BytesIO()
    with zipfile.ZipFile(package, 'w') as app:
        app.writestr(zipfile.ZipInfo('__main__.py'), source)
    with output.open('xb') as stream:
        stream.write(package.getvalue())
    output.chmod(0o400)
    return hashlib.sha256(package.getvalue()).hexdigest()


if __name__ == '__main__':
    directory, sha, run, output = sys.argv[1:]
    print(prepare(Path(directory), sha, run, Path(output)), output)

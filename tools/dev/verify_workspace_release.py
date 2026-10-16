"""Throw-away VM release cycle. Never changes an existing deployment; never prints settings or source rows."""
from __future__ import annotations

import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import tarfile
import tempfile
import urllib.request

from odiapi.config import RepositorySettings
from odiapi.catalog import load_saved_catalog
from odiapi.feedback import bundle, measure, system
from odiapi.feedback.probes import REGISTRY
from odiapi.feedback.vocabulary import Vocabularies

ROOT = Path(__file__).resolve().parents[2]
VERSION = os.environ.get("ODIAPI_CANDIDATE", "0.7.0")   # the archive under test
PREFIX = 'odiapi-070-cycle-'


def remove_base(base: Path) -> None:
    """Delete a throw-away base of this helper; it holds .env copies and app databases. Refuses anything else."""
    base = base.resolve()
    if base.parent != Path('/tmp') or not base.name.startswith(PREFIX) or len(base.name) <= len(PREFIX):
        raise ValueError('not a throw-away base of this helper')
    shutil.rmtree(base)


def main():
    base = Path(tempfile.mkdtemp(prefix=PREFIX, dir='/tmp')).resolve()
    assert base.parent == Path('/tmp') and base.name.startswith(PREFIX)
    passed = False
    trace = base/'private-validation.log'
    checks = []

    def run(name, *args, expected=0, env=None):
        with trace.open('ab') as output:
            result = subprocess.run(args, cwd=base, env=env, stdout=output, stderr=output, timeout=300)
        assert result.returncode == expected, f'{name} failed; details remain in private validation log'
        checks.append(name)

    def put_release(version):
        shutil.copy2(ROOT/'dist'/f'odiapi-{version}.tar.gz', base/'incoming')

    (base/'incoming').mkdir()
    shutil.copy2(ROOT/'tools/release/ops/deploy.sh', base/'deploy.sh')
    put_release('0.6.1')
    run('first-run bootstrap', 'bash', './deploy.sh', expected=2)
    # A temporary test configuration: no settings enter stdout, the repository checkout, or the return file.
    settings = RepositorySettings.load()
    values = {'MYSQL_HOST': settings.host, 'MYSQL_PORT': settings.port, 'MYSQL_DATABASE': settings.database,
              'ODI_RO_USER': settings.user, 'ODI_RO_PASSWORD': settings.password,
              'ODIAPI_PYTHON': '/usr/bin/python3.11', 'ODIAPI_BIND': '127.0.0.1',
              'ODIAPI_STAGE_PORT': 18871, 'ODIAPI_PROD_PORT': 18872}
    (base/'shared/.env').write_text(''.join(f'{k}={v}\n' for k,v in values.items()))
    (base/'shared/.env').chmod(0o600)
    try:
        run('baseline stage', 'bash', './deploy.sh')
        run('baseline promote', 'bash', './promote.sh')
        previous = (base/'prod').resolve().name
        # Own app database only. Existing installation and repository users are never touched.
        setup = ('from odiapi.auth import AuthStore; s=AuthStore("var/app.db"); '
                 's.create_user("cycle_user_canary","cycle-password-canary"); s.close()')
        run('old-schema account', str(base/'stage/.venv/bin/python'), '-c',
            f'import os; os.chdir({str(base/"shared/stage")!r}); '+setup)
        put_release(VERSION)
        run('new stage', 'bash', './deploy.sh')
        stage = (base/'stage').resolve()
        assert stage.name.startswith(f'odiapi-{VERSION}-')
        run('account migration preserves user and progress', str(stage/'.venv/bin/python'), '-c',
            'from odiapi.auth import AuthStore; '
            f's=AuthStore({str(base/"shared/stage/var/app.db")!r}); '
            'assert "cycle_user_canary" in s.list_users(); '
            's.save_tour_progress("cycle_user_canary","product-tour:v1",7,"en",False); '
            'assert s.tour_progress("cycle_user_canary")["index"]==7; s.close()')
        for path in ('workspace/', 'workspace/tour/', 'vendor/product-tour.js', 'vendor/workspace.js'):
            with urllib.request.urlopen('http://127.0.0.1:18871/'+path, timeout=10) as response:
                assert response.status == 200
        checks.append('packaged UI and tour assets')
        with urllib.request.urlopen('http://127.0.0.1:18871/api/preferences/tour') as response:
            raise AssertionError('source preferences must require authentication')
    except urllib.error.HTTPError as error:
        assert error.code == 401
        checks.append('packaged account route requires auth')
        # Deliberately invalid but correctly checksummed release: it must fail before activation.
        broken = base/'incoming/odiapi-0.7.1.tar.gz'
        files = {}
        with tarfile.open(ROOT/f'dist/odiapi-{VERSION}.tar.gz') as archive:
            for item in archive.getmembers():
                if item.isfile():
                    files['/'.join(item.name.split('/')[1:])] = archive.extractfile(item).read()
        files['install.sh'] = b'#!/bin/sh\nexit 77\n'
        files['MANIFEST.sha256'] = ''.join(f'{hashlib.sha256(data).hexdigest()}  ./{name}\n'
            for name,data in sorted(files.items()) if name != 'MANIFEST.sha256').encode()
        with tarfile.open(broken, 'w:gz') as archive:
            for name,data in files.items():
                item=tarfile.TarInfo('odiapi-0.7.1/'+name);item.size=len(data)
                item.mode=0o755 if name.endswith('.sh') else 0o644
                archive.addfile(item,io.BytesIO(data))
        run('broken release rejected', 'bash', './deploy.sh', expected=1)
        assert (base/'stage').resolve() == stage
        checks.append('stage preserved after failed install')
        # Install reports success but supplies no executable: exercise restoration after stage activation too.
        files['install.sh'] = b'#!/bin/sh\nexit 0\n'
        files['MANIFEST.sha256'] = ''.join(f'{hashlib.sha256(data).hexdigest()}  ./{name}\n'
            for name,data in sorted(files.items()) if name != 'MANIFEST.sha256').encode()
        with tarfile.open(base/'incoming/odiapi-0.7.2.tar.gz', 'w:gz') as archive:
            for name,data in files.items():
                item=tarfile.TarInfo('odiapi-0.7.2/'+name);item.size=len(data)
                item.mode=0o755 if name.endswith('.sh') else 0o644
                archive.addfile(item,io.BytesIO(data))
        run('bad activated release rejected', 'bash', './deploy.sh', expected=1)
        assert (base/'stage').resolve() == stage
        with urllib.request.urlopen('http://127.0.0.1:18871/health',timeout=10) as response:
            assert response.status == 200
        checks.append('previous stage restored and healthy after failed activation')
        run('promote new UI', 'bash', './promote.sh')
        assert (base/'prod').resolve() == stage
        run('rollback to prior release', 'bash', './promote.sh', '--rollback')
        assert (base/'prod').resolve().name == previous
        assert (base/'stage/validation-answers.template.txt').is_file() and (base/'stage/VALIDATION-CHECKLIST.md').is_file()
        checks.append('release ships the validation checklist and the answers template')
        (base/'validation-answers.txt').write_text('p01_flagged = 3\nb_binding_pass = cycle_name_canary\n'
                                                   'free text cycle_name_canary\np02_sorter = matched\nb_binding_fail_reason = order_differs\n'
                                                   'p02_set_reason = cycle_name_canary\n')
        # Browser-side feedback: the signed-in stage instance accepts numbers and fixed words and refuses free text.
        import http.cookiejar
        jar = http.cookiejar.CookieJar()
        opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
        def post(path, body):
            request = urllib.request.Request('http://127.0.0.1:18871'+path, json.dumps(body).encode(),
                                             {'Content-Type': 'application/json'}, method='POST')
            return opener.open(request, timeout=10)
        post('/api/login', {'username': 'cycle_user_canary', 'password': 'cycle-password-canary'})
        assert post('/api/ui-feedback', {'kind': 'problem', 'page': 'Atlas', 'category': 'too_slow'}).status == 202
        assert post('/api/ui-feedback', {'kind': 'selfcheck', 'browser': 'chrome', 'completed': True, 'total_ms': 900,
                                         'js_errors': 0, 'failed_4xx': 0, 'failed_5xx': 0, 'failed_network': 0,
                                         'steps': [{'id': 'api_overview', 'state': 'ok', 'ms': 12, 'count': 0}]}).status == 202
        try:
            post('/api/ui-feedback', {'kind': 'problem', 'page': 'Atlas', 'category': 'cycle_name_canary'})
            raise AssertionError('free text must be refused')
        except urllib.error.HTTPError as refused:
            assert refused.code == 422
        checks.append('signed-in browser reports are accepted as numbers and fixed words; free text is refused')
        run('collect return', 'bash', './collect.sh')
        with tarfile.open(base/'outgoing/odiapi-return.tar.gz') as archive:
            member = next(m for m in archive.getmembers() if m.name.endswith('/odiapi-ui-feedback-stage.json'))
            exported = json.loads(archive.extractfile(member).read())
        from odiapi.feedback import uifeedback
        assert uifeedback.audit(exported) == [], 'UI feedback export left the closed vocabulary'
        assert exported['problems']['counts'] == {'Atlas': {'too_slow': 1}} and len(exported['selfchecks']) == 1
        assert any(r['route'] == '/api/ui-feedback' for r in exported['requests']), 'request statistics missing'
        checks.append('return file carries the audited UI feedback export with request statistics')
        with tarfile.open(base/'outgoing/odiapi-return.tar.gz') as archive:
            member = next(m for m in archive.getmembers() if m.name.endswith('/validation-answers.json'))
            answers = json.loads(archive.extractfile(member).read())
        assert answers['answers'] == {'p01_flagged': 3, 'p02_sorter': 'matched', 'b_binding_fail_reason': 'order_differs'} \
            and answers['rejected_lines'] == [2, 3, 6]
        checks.append('validation answers return as counts and fixed words; free text is refused by line number')
        with tarfile.open(base/'outgoing/odiapi-return.tar.gz') as archive:
            for item in archive.getmembers():
                if not item.isfile():
                    continue
                data = archive.extractfile(item).read()
                assert item.name.endswith(('.json','.log','.txt','.sha256')), 'unexpected return-file member'
                for secret in (b'cycle_user_canary', b'cycle-password-canary', b'cycle_name_canary', str(settings.password).encode()):
                    if secret:
                        assert secret not in data, 'private canary leaked'
                if item.name.endswith('/feedback.json'):
                    body=json.loads(data)
                    tokens=set(); found_report=False
                    for report in (base/'shared/feedback/local-do-not-transfer').glob('odiapi-local-report-*.json'):
                        local=json.loads(report.read_text())
                        candidate=base/'shared/feedback'/local['bundle_file']
                        if candidate.is_file() and candidate.read_bytes()==data:
                            found_report=True
                            assert not local['audit']['violations']
                            tokens.update(local['tokens'])
                    assert found_report, 'audited local report not found'
                    def strings(node):
                        if isinstance(node,str):return {node}
                        if isinstance(node,dict):return set().union(*(strings(v) for v in node.values())) if node else set()
                        if isinstance(node,list):return set().union(*(strings(v) for v in node)) if node else set()
                        return set()
                    declared_system=strings(body['system'])|{body['generated_at'],body['odiapi_version'],
                        body['structure']['expected_fingerprint'],body['structure']['live_fingerprint']}
                    declared_system.update(v for v in strings(body['measurements'].get('repository_version',{}))
                                           if measure._VERSION.match(v))
                    fields=bundle.STATIC_FIELDS|system.FIELDS|measure.FIELDS|{c for p in REGISTRY.values() for c in p.columns}
                    audit=bundle.audit_text(data.decode(),Vocabularies(load_saved_catalog(),REGISTRY).all_words(),
                                            fields,tokens,declared_system)
                    assert audit.passed, 'feedback closed-world audit failed: '+repr(audit.violations)
        checks.append('whole archive excludes account secrets; feedback passes existing closed-world audit')
        isolated = base/'offline-install'; isolated.mkdir()
        for name in ('install.sh','requirements.lock','wheelhouse'):
            source=ROOT/f'dist/odiapi-{VERSION}'/name
            if source.is_dir():shutil.copytree(source,isolated/name)
            else:shutil.copy2(source,isolated/name)
        run('offline install in network namespace', 'unshare','-n','env','PYTHON=/usr/bin/python3.11',
            'bash',str(isolated/'install.sh'))
        passed = True
        print(json.dumps({'base':str(base),'passed':len(checks),'checks':checks,
                          'base_removed':not os.environ.get('ODIAPI_KEEP_BASE')}))
    finally:
        if (base/'ctl.sh').exists():
            for instance in ('stage','prod'):
                with trace.open('ab') as output:
                    subprocess.run(['bash','./ctl.sh',instance,'stop'],cwd=base,stdout=output,stderr=output,timeout=30)
        # A failed run keeps its base for the private validation log; a passed run leaves nothing behind.
        if passed and not os.environ.get('ODIAPI_KEEP_BASE'):
            remove_base(base)


if __name__ == '__main__':
    main()

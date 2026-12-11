"""#478: with BOT_RUNTIME set, the keeper is the only process besides bin/bot that talks to the
container runtime. It pulls each harness image (a harness update is a new :latest), runs the
login checks inside the image, and reports the digest each image has. Run with
python -m unittest discover -s tests."""
import os
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_keeper_creds import fake, load_keeper      # noqa: E402
from fastapi.testclient import TestClient      # noqa: E402
from app import db, main      # noqa: E402
import machinespage      # noqa: E402

IMAGE = "ghcr.io/jalemieux/bot_board-harness-"      # the public default (#1126)


class KeeperImages(unittest.TestCase):
    def test_the_keeper_and_the_launcher_build_the_same_default_name(self):      # #1126
        src = (Path(__file__).resolve().parent.parent / 'bin' / 'bot').read_text()
        self.assertIn('image="' + IMAGE + '$harness:latest"', src)
        self.assertEqual(load_keeper(self.home).PUBLIC_HARNESS_IMAGE, IMAGE)
        self.assertEqual(load_keeper(self.home).harness_image('codex'), IMAGE + 'codex:latest')

    def setUp(self):
        env = patch.dict(os.environ); env.start(); self.addCleanup(env.stop)
        for k in ('GH_TOKEN', 'CLAUDE_CODE_OAUTH_TOKEN', 'BOT_RUNTIME', 'BOT_HARNESS_REGISTRY'):
            os.environ.pop(k, None)
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.home = self.tmp.name
        self.bin = os.path.join(self.home, 'bin'); os.makedirs(self.bin)
        os.makedirs(os.path.join(self.home, '.config', 'bot_board'))
        self.log = os.path.join(self.home, 'docker-calls')
        # a docker CLI: pull makes the image exist; run executes what follows the image, as the image would
        fake(self.bin, 'docker', f'echo "$*" >> {self.log}\n'
             f'case "$1 $2" in\n'
             f' "pull -q") [ -e {self.home}/registry-down ] && {{ echo "connection refused" >&2; exit 1; }}\n'
             f'   touch "{self.home}/have-$(basename "$3")" "{self.home}/pulled-$(basename "$3")"; exit 0 ;;\n'
             f' "version --format") [ -e "{self.home}/daemon-down" ] && {{ echo "failed to connect to the docker API at unix:///Users/jac/.colima/default/docker.sock; check if the path is correct and if the daemon is running" >&2; exit 1; }}\n'
             f'   echo 24.0; exit 0 ;;\n'
             f' "image inspect") [ -e "{self.home}/daemon-down" ] && exit 1\n'
             f'   img=$(eval echo "\\${{$#}}"); [ -e "{self.home}/have-$(basename "$img")" ] || exit 1\n'
             f'   case "$4" in *RepoDigests*) [ -e "{self.home}/pulled-$(basename "$img")" ] || exit 1; echo "$img@sha256:0123456789abcdef0123"; exit 0 ;; esac\n'
             f'   [ "$3" = --format ] && echo "sha256:id-$(basename "$img")"; exit 0 ;;\n'
             f'esac\n'
             f'[ "$1" = run ] || exit 2\n'
             f'while [ $# -gt 0 ]; do case "$1" in *bot_board-harness-*) shift; break ;; esac; shift; done\n'
             f'exec "$@"')
        # claude inside the image: logged in when the fleet's token reached it
        fake(self.bin, 'claude', 'if [ "$1" = auth ]; then [ -n "$CLAUDE_CODE_OAUTH_TOKEN" ] && '
                                 'echo \'{"loggedIn": true}\' || echo \'{"loggedIn": false}\'; exit 0; fi\n'
                                 'echo \'{"is_error": false, "result": "OK."}\'')
        os.environ['PATH'] = self.bin + os.pathsep + os.environ['PATH']
        self.k = load_keeper(self.home)
        # the keeper runs bin/bot for its checks (#490): that reads the same scratch home
        os.environ['HOME'] = self.home

    def fleet_env(self, text):
        with open(self.k.FLEET_ENV, 'w') as fh:
            fh.write(text)

    def runtime(self, value):
        with open(os.path.join(self.home, '.config', 'bot_board', 'config'), 'w') as fh:     # the keeper's CFG
            fh.write(f'BOT_RUNTIME={value}\n')

    def calls(self):
        try:
            with open(self.log) as fh:
                return fh.read().splitlines()
        except FileNotFoundError:
            return []

    def pulled(self, images, harnesses=('claude',)):
        images.tick(set(harnesses), force=True)
        for _ in range(100):
            if all(r['state'] != 'pulling' for r in images.report()):
                return images.report()
            time.sleep(0.05)
        self.fail('the pull did not finish')

    def test_an_image_built_on_this_box_is_checked_not_pulled(self):
        self.runtime('docker')
        with open(os.path.join(self.home, '.config', 'bot_board', 'config'), 'a') as fh:
            fh.write('BOT_HARNESS_REGISTRY=localhost\n')
        os.environ.pop('BOT_HARNESS_REGISTRY', None)
        images = self.k.Images()
        report = self.pulled(images)
        self.assertEqual(report[0]['state'], 'missing', 'no local image: said so, with the build command')
        self.assertIn('docker build', report[0]['detail'])
        open(os.path.join(self.home, 'have-bot_board-harness-claude:latest'), 'w').close()      # the build made it
        report = self.pulled(images)
        self.assertEqual((report[0]['state'], report[0]['image']), ('ok', 'localhost/jac/bot_board-harness-claude:latest'))
        self.assertFalse([c for c in self.calls() if c.startswith('pull')], 'nothing was pulled from a registry that is not there')

    def test_a_loopback_registry_that_is_not_there_still_shows_an_image_built_here(self):      # #1126
        self.runtime('docker')
        with open(os.path.join(self.home, '.config', 'bot_board', 'config'), 'a') as fh:
            fh.write('BOT_HARNESS_REGISTRY=127.0.0.1:3000\n')
        open(os.path.join(self.home, 'registry-down'), 'w').close()
        images = self.k.Images()
        report = self.pulled(images)
        self.assertEqual(report[0]['state'], 'missing')
        self.assertIn('connection refused', report[0]['detail'])
        self.assertIn('docker build --build-arg HARNESS=claude', report[0]['detail'], 'says which command builds it')
        self.assertIn('-t 127.0.0.1:3000/jac/bot_board-harness-claude:latest', report[0]['detail'])
        open(os.path.join(self.home, 'have-bot_board-harness-claude:latest'), 'w').close()      # the build made it
        report = self.pulled(images)
        self.assertEqual((report[0]['state'], report[0]['image']), ('ok', '127.0.0.1:3000/jac/bot_board-harness-claude:latest'))
        self.assertIn('built on this box', report[0]['detail'])
        self.assertTrue(report[0]['digest'], 'its id stands for the digest, so a rebuild still counts as new')
        os.remove(os.path.join(self.home, 'registry-down'))
        self.assertEqual(self.pulled(images)[0]['detail'], '', 'a registry that answers is pulled from as before')

    def test_the_host_path_does_not_touch_the_runtime(self):
        images = self.k.Images()
        images.tick({'claude'}, force=True)
        self.assertEqual(images.report(), [])
        c = self.k.Credentials('box'); c.refresh({'claude'}, force=True)
        self.assertEqual(c.state['claude'][0], 'missing')      # host claude, no token: as before
        self.assertEqual(self.calls(), [])

    def test_the_image_is_pulled_and_the_login_checked_inside_it(self):
        self.runtime('docker')
        self.fleet_env('CLAUDE_CODE_OAUTH_TOKEN=sekrit-value\n')
        c = self.k.Credentials('box')
        self.assertEqual(c.check(self.k.CREDENTIALS[1], c.env())[0], 'missing', 'no image yet holds claude bots')
        rows = self.pulled(self.k.Images())
        self.assertEqual(rows, [{'harness': 'claude', 'image': IMAGE + 'claude:latest', 'state': 'ok',
                                 'digest': 'sha256:0123456789abcdef0123', 'detail': '', 'at': rows[0]['at']}])
        self.assertEqual(c.check(self.k.CREDENTIALS[1], c.env()), ('ok', ''))
        run = [line for line in self.calls() if line.startswith('run ')]
        user = f'{os.getuid()}:{os.getgid()}'
        self.assertEqual(len(run), 1, run)
        self.assertIn(f'--user {user} -e HOME=/home/bot', run[0])
        self.assertIn(f'-e CLAUDE_CODE_OAUTH_TOKEN', run[0])
        self.assertTrue(run[0].endswith(f'{IMAGE}claude:latest claude auth status'), run[0])
        self.assertNotIn('sekrit-value', '\n'.join(self.calls()), 'secrets go in by name, never as a value')

    def test_a_down_runtime_is_not_a_missing_image(self):      # #968
        self.runtime('docker')
        self.fleet_env('CLAUDE_CODE_OAUTH_TOKEN=sekrit-value\n')
        c = self.k.Credentials('box')
        open(os.path.join(self.home, 'daemon-down'), 'w').close()
        state, detail = c.check(self.k.CREDENTIALS[1], c.env())
        self.assertEqual(state, 'unknown', 'it holds nothing: the image is not what is wrong')
        self.assertIn('runtime is down', detail)
        self.assertIn('claude image cannot be checked', detail)
        self.assertIn('colima/default/docker.sock', detail, 'the runtime row says why, and so does the image')
        self.assertNotIn('no claude image here yet', detail)
        os.remove(os.path.join(self.home, 'daemon-down'))
        self.assertEqual(c.check(self.k.CREDENTIALS[1], c.env())[0], 'missing', 'the daemon is back and the image is not: that is missing')

    def test_the_keepers_own_environment_stays_out(self):
        # what the keeper's service has in its environment (its own token, say) is not a bot's secret
        self.runtime('docker')
        self.pulled(self.k.Images())
        os.environ.update(BOARD_TOKEN='keeper-own', FORGEJO_TOKEN='forge-own')
        self.fleet_env('CLAUDE_CODE_OAUTH_TOKEN=fleet\nGH_TOKEN=gh\n')
        c = self.k.Credentials('box')
        c.check(self.k.CREDENTIALS[1], c.env())
        run = [line.split() for line in self.calls() if line.startswith('run ')][0]
        self.assertEqual([run[i + 1] for i, a in enumerate(run) if a == '-e'],
                         ['HOME=/home/bot', 'CLAUDE_CODE_OAUTH_TOKEN', 'GH_TOKEN'])

    def test_the_token_is_tried_in_the_image(self):
        self.runtime('docker')
        self.fleet_env('CLAUDE_CODE_OAUTH_TOKEN=good\n')
        self.pulled(self.k.Images())
        c = self.k.Credentials('box'); c.refresh({'claude'}, force=True)
        self.assertEqual(c.state['claude'], ('ok', ''))
        self.assertTrue(any('-e CLAUDE_CODE_OAUTH_TOKEN' in line and ' claude -p ' in line
                            for line in self.calls()), self.calls())

    def test_a_failed_pull_keeps_the_image_here(self):
        self.runtime('docker')
        images = self.k.Images()
        self.pulled(images)
        open(os.path.join(self.home, 'registry-down'), 'w').close()
        row = self.pulled(images)[0]
        self.assertEqual((row['state'], row['digest']), ('stale', 'sha256:0123456789abcdef0123'))
        self.assertIn('connection refused', row['detail'])
        # a box that never had the image says so
        first = self.pulled(self.k.Images(), ('codex',))[0]
        self.assertEqual((first['harness'], first['state'], first['digest']), ('codex', 'missing', ''))

    def test_codex_reads_its_login_read_only(self):
        self.runtime('docker')
        os.makedirs(os.path.join(self.home, '.codex'))
        open(os.path.join(self.home, '.codex', 'auth.json'), 'w').close()
        self.fleet_env('GH_TOKEN=x\n')
        argv = self.k.in_image(['codex', 'login', 'status'])
        self.assertEqual(argv[1:], ['run-in-container', '--box', 'codex', '--', 'login', 'status'])
        self.assertEqual(os.path.basename(argv[0]), 'bot')
        self.pulled(self.k.Images(), ('codex',))
        fake(self.bin, 'codex', 'echo "Logged in using ChatGPT"')
        c = self.k.Credentials('box')
        c.check(next(x for x in self.k.CREDENTIALS if x[0] == 'codex'), c.env())
        run = [line for line in self.calls() if line.startswith('run ')][0]
        self.assertIn(f'-v {self.home}/.codex/auth.json:/home/bot/.codex/auth.json:ro', run)
        self.assertTrue(run.endswith(IMAGE + 'codex:latest codex login status'), run)

    def test_the_registry_is_a_box_setting(self):
        os.environ['BOT_HARNESS_REGISTRY'] = 'reg.example:5000'
        self.assertEqual(self.k.harness_image('opencode'), 'reg.example:5000/jac/bot_board-harness-opencode:latest')



class ImagesOnFleet(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        for name, value in (('DB_PATH', os.path.join(tmp.name, 'board.db')), ('_local', threading.local())):
            p = patch.object(db, name, value); p.start(); self.addCleanup(p.stop)
        self.client = TestClient(main.app); self.client.__enter__()
        self.addCleanup(lambda: hasattr(db._local, 'conn') and db._local.conn.close())
        self.addCleanup(self.client.__exit__, None, None, None)

    def test_the_report_carries_the_images_and_fleet_shows_them(self):
        tok = self.client.post('/api/agents', json={'handle': 'keeper-box', 'kind': 'keeper'}).json()['token']
        r = self.client.put('/api/fleet/hosts/box', headers={'Authorization': 'Bearer ' + tok}, json={
            'bots': [], 'harness_images': [
                {'harness': 'claude', 'image': IMAGE + 'claude:latest', 'state': 'ok',
                 'digest': 'sha256:0123456789abcdef0123', 'detail': '', 'at': '2026-11-04T20:00:00+00:00'},
                {'harness': 'codex', 'image': IMAGE + 'codex:latest', 'state': 'missing', 'digest': '',
                 'detail': 'pull failed: connection refused', 'at': '2026-11-04T20:00:00+00:00'}]})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(self.client.get('/api/fleet').json()['hosts'][0]['harness_images'][0]['digest'],
                         'sha256:0123456789abcdef0123')
        page = machinespage.drawn(self.client)
        self.assertIn('<div class="by prob">images ', page)
        self.assertIn('claude 0123456789ab</span>', page)
        self.assertIn('pull failed: connection refused">codex missing</span>', page)

if __name__ == '__main__':
    unittest.main()

"""#1126 unit 1: the GitHub workflow that publishes the harness images keeps the conditions the design
(docs/harness-images.md) and the security review set, and the image's build context holds three files.
The text is read, not run: the workflow itself runs on GitHub. Run with python -m unittest discover -s tests."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WF = (ROOT / '.github/workflows/harness-images.yml').read_text()


class HarnessWorkflow(unittest.TestCase):
    def test_triggers_are_push_schedule_and_dispatch_only(self):
        on = WF.split('\npermissions:')[0]
        self.assertNotRegex(on, r'pull_request')
        self.assertNotRegex(on, r'workflow_run')
        self.assertEqual(sorted(re.findall(r'^  (\w+):', on, re.M)), ['push', 'schedule', 'workflow_dispatch'])
        self.assertIn('branches: [main]', on)

    def test_permissions_are_minimal(self):
        top = re.search(r'^permissions:\n  contents: read\n', WF, re.M)
        self.assertTrue(top, 'top-level permissions: contents read only')
        job = re.search(r'    permissions:\n((?:      .*\n)+)', WF).group(1)
        self.assertEqual(sorted(job.split()), ['contents:', 'packages:', 'read', 'write'])
        self.assertNotRegex(WF, r'secrets\.(?!GITHUB_TOKEN)')

    def test_job_runs_only_on_main_in_an_environment(self):
        self.assertIn("if: github.ref == 'refs/heads/main'", WF)
        self.assertNotIn('environment:', WF.split('\njobs:')[1], 'an environment guards nothing here (gina, 29051)')

    def test_every_action_is_pinned_by_sha(self):
        uses = re.findall(r'uses: (\S+)', WF)
        self.assertTrue(uses)
        for u in uses:
            self.assertRegex(u, r'@[0-9a-f]{40}$', u)

    def test_no_credential_is_kept_or_built_in(self):
        self.assertIn('persist-credentials: false', WF)
        self.assertNotIn('secrets:', WF)
        self.assertEqual(WF.count('provenance: false'), WF.count('uses: docker/build-push-action'))
        self.assertEqual(WF.count('sbom: false'), WF.count('uses: docker/build-push-action'))
        self.assertNotRegex(WF, r'ts\.net')

    def test_the_four_images_and_the_check_before_the_push(self):
        self.assertIn('[claude, codex, opencode, copilot]', WF)
        self.assertIn('ghcr.io/${{ github.repository_owner }}/bot_board-harness-${{ matrix.harness }}', WF)
        self.assertLess(WF.index('deploy/check-harness-image check:local'), WF.index('push: true'))

    def test_the_check_and_the_push_share_a_cache_and_a_dated_tag_is_pushed(self):
        self.assertEqual(WF.count('cache-from: type=gha,scope=harness-${{ matrix.harness }}'), 2)
        self.assertEqual(WF.count('cache-to: type=gha,scope=harness-${{ matrix.harness }},mode=max'), 2)
        self.assertIn('${{ env.IMAGE }}:${{ env.STAMP }}', WF)

    def test_both_builds_install_the_version_resolved_once(self):
        self.assertEqual(WF.count('HARNESS_VERSION=${{ env.HARNESS_VERSION }}'), 2)
        self.assertIn('[[ $v =~ ^[0-9][0-9A-Za-z.+-]*$ ]]', WF)
        self.assertNotIn('grep -Eq', WF.split('resolve the CLI version')[1].split('load: true')[0])
        self.assertIn('shell: bash', WF.split('resolve the CLI version')[1].split('run:')[0])
        self.assertLess(WF.index('npm view'), WF.index('load: true'))

    def test_the_comment_names_the_ruleset_as_the_control(self):
        head = WF.split('\nname:')[0]
        self.assertIn('THE CONTROL is a repository ruleset', head)
        self.assertIn('would guard nothing', head)

    def test_check_script_has_the_generic_secret_name_match(self):
        s = (ROOT / 'deploy/check-harness-image').read_text()
        self.assertIn("(TOKEN|SECRET|PASSWORD|API_KEY|CREDENTIAL)[A-Z_]*=", s)

    def test_the_harness_to_package_map_is_the_same_in_three_places(self):
        pairs = {'claude': '@anthropic-ai/claude-code', 'codex': '@openai/codex',
                 'opencode': 'opencode-ai', 'copilot': '@github/copilot'}
        docker = (ROOT / 'deploy/harness.Dockerfile').read_text()
        script = (ROOT / 'deploy/check-harness-image').read_text()
        for h, pkg in pairs.items():
            self.assertRegex(WF, r'%s\)\s+pkg=%s ;;' % (h, re.escape(pkg)))
            self.assertRegex(script, r'%s\)\s+pkg=%s ;;' % (h, re.escape(pkg)))
            self.assertRegex(docker, r'%s\)\s+(?:npm_config_ignore_scripts=false )?npm install -g "%s\$\{v\}"' % (h, re.escape(pkg)))

    def test_codex_gets_the_apache_text_because_its_package_ships_no_licence_file(self):
        docker = (ROOT / 'deploy/harness.Dockerfile').read_text()
        self.assertIn('LICENSE-2.0.txt -o "$(npm root -g)/@openai/codex/LICENSE"', docker)

    def test_build_context_is_three_files(self):
        ig = (ROOT / 'deploy/harness.Dockerfile.dockerignore').read_text()
        lines = [l for l in ig.splitlines() if l and not l.startswith('#')]
        self.assertEqual(lines, ['*', '!requirements.txt', '!requirements-test.txt', '!deploy/test-deps.sh'])
        copies = re.findall(r'^COPY (.+) /tmp/$', (ROOT / 'deploy/harness.Dockerfile').read_text(), re.M)
        self.assertEqual(copies, ['requirements.txt requirements-test.txt deploy/test-deps.sh'])

    def test_check_script_names_the_harnesses_and_is_executable(self):
        p = ROOT / 'deploy/check-harness-image'
        self.assertTrue(p.stat().st_mode & 0o111)
        s = p.read_text()
        for h in ('claude', 'codex', 'opencode', 'copilot'):
            self.assertIn(h + ')', s)


if __name__ == '__main__':
    unittest.main()

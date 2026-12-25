import contextlib
import io
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from vibeguard.analyzer import CodeAnalyzer
from vibeguard.cli import main
from vibeguard.config import GuardConfig
from vibeguard.evaluation import evaluate_project
from vibeguard.mcp import MCPServer, install_cursor_config
from vibeguard.snapshot import ProjectSnapshot, SnapshotEngine


class Consolidation(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.root = self.base / 'project'
        self.src = self.root / 'src with spaces' / 'nível' / 'a.py'
        self.src.parent.mkdir(parents=True)
        self.src.write_text('def original(): return 1\n')
        self.engine = SnapshotEngine(str(self.root))

    def git(self, *args):
        subprocess.run(['git', '-c', 'user.name=Test', '-c', 'user.email=test@example.invalid',
                        *args], cwd=self.root, check=True, capture_output=True)

    def commit(self):
        self.git('init')
        self.engine.save_baseline()
        self.git('add', '.')
        self.git('commit', '-m', 'reference')

    def test_nested_index_and_diff(self):
        self.commit()
        self.src.write_text('def broken(:\n')
        self.git('add', '.')
        for flags in ({}, {'diff': True}, {'staged': True}):
            r, _ = evaluate_project(self.root, **flags)
            self.assertIn('stub_injected', [f.category for f in r.findings])
            self.assertEqual(r.findings[0].file_path, 'src with spaces/nível/a.py')

    def test_reference_cannot_be_replaced_by_candidate(self):
        self.commit()
        self.src.write_text('def replacement(): return 2\n')
        self.git('add', '.')
        self.engine.save_baseline()
        for staged in (False, True):
            if staged:
                self.git('add', '.')
            self.assertTrue(evaluate_project(self.root, staged=True)[0].has_blocking_errors)

    def test_git_status_error(self):
        self.commit()
        run = subprocess.run

        def fail(args, **kwargs):
            if args[:2] == ['git', 'status']:
                return subprocess.CompletedProcess(args, 1, b'', b'failed')
            return run(args, **kwargs)

        with patch('subprocess.run', fail):
            for flags in ({'diff': True}, {'staged': True}):
                with self.assertRaisesRegex((RuntimeError, ValueError), 'failed'):
                    evaluate_project(self.root, **flags)

    def test_legacy_paths(self):
        data = {'files': {r'src\mod.py': {}}}
        self.assertIn('src/mod.py', ProjectSnapshot.from_dict(data).files)
        data['files']['src/mod.py'] = {}
        with self.assertRaises(ValueError):
            ProjectSnapshot.from_dict(data)

    @unittest.skipIf(os.name == 'nt', 'POSIX literal filename')
    def test_literal_backslash(self):
        name = r'a\b.py'
        (self.root / name).write_text('x = 1')
        self.engine.save_baseline()
        self.assertIn(name, self.engine.load_baseline().files)

    def test_link(self):
        try:
            (self.root / 'alias.py').symlink_to(self.src)
        except OSError:
            self.skipTest('symlinks unavailable')
        with self.assertRaises(ValueError):
            self.engine.create_snapshot()

    def test_snapshot_cache_reuses_unchanged_analysis_without_disk_writes(self):
        for index in range(6):
            (self.root / f'module_{index}.py').write_text(f'def keep_{index}(): return {index}\n')

        with patch('vibeguard.snapshot.CodeAnalyzer.analyze_file', wraps=CodeAnalyzer.analyze_file) as analyze:
            first = self.engine.create_snapshot()
            self.assertEqual(analyze.call_count, 7)
            first.files['src with spaces/nível/a.py']['symbols'].clear()

            second = self.engine.create_snapshot()
            self.assertEqual(analyze.call_count, 7)
            self.assertTrue(second.files['src with spaces/nível/a.py']['symbols'])

            changed = self.root / 'module_2.py'
            changed.write_text('def changed(): return 99\n')
            third = self.engine.create_snapshot()
            self.assertEqual(analyze.call_count, 8)
            self.assertIn('changed', [symbol['name'] for symbol in third.files['module_2.py']['symbols']])

        self.assertFalse((self.root / '.vibeguard').exists())

    def test_invalid_rule(self):
        for kind in ('security', 'pure_function', 'immutability', 'unknown', 'forbidden_import'):
            with self.assertRaises(ValueError):
                GuardConfig.from_dict({'rules': [dict(id='r', description='r', rule_type=kind)]})

    def test_mcp_scope(self):
        server = MCPServer(str(self.root), permissions={'vibeguard_baseline', 'vibeguard_checkpoint', 'vibeguard_rewind'},
                           approve_rewind=lambda *_: True)
        for tool in server.list_tools():
            with self.assertRaises(ValueError):
                server.call_tool(tool['name'], {'project_root': str(self.base),
                                               'file_path': 'x.py', 'content': 'x=1'})
        self.assertFalse((self.base / '.vibeguard').exists())

    def test_readonly(self):
        server = MCPServer(str(self.root), permissions=())
        self.assertEqual(len(server.list_tools()), 5)
        with self.assertRaises(ValueError):
            server.call_tool('vibeguard_baseline', {})

    def test_merge(self):
        target = self.root / '.cursor/mcp.json'
        target.parent.mkdir()
        for raw in ('{', '[]', '{"mcpServers":[]}'):
            target.write_text(raw)
            with self.assertRaises(ValueError):
                install_cursor_config(self.root)
            self.assertEqual(target.read_text(), raw)
        target.write_text('{"other":1}')
        with patch('os.replace', side_effect=OSError):
            with self.assertRaises(OSError):
                install_cursor_config(self.root)
        self.assertEqual(target.read_text(), '{"other":1}')
        install_cursor_config(self.root)
        self.assertEqual(json.loads(target.read_text())['other'], 1)
        before = list(target.parent.iterdir())
        install_cursor_config(self.root)
        self.assertEqual(before, list(target.parent.iterdir()))
        self.assertTrue(any(p.read_text() == '{"other":1}' for p in before))

    def test_ci_json(self):
        for flags, code, status in [([], 0, 'PASS'), (['--require-baseline'], 1, 'ERROR')]:
            with contextlib.redirect_stdout(io.StringIO()) as buf:
                result = main(['ci', '--project', str(self.root), '--no-comment-pr',
                               '--no-create-patch', '--json', *flags])
            self.assertEqual(result, code)
            self.assertEqual(json.loads(buf.getvalue())['status'], status)

    def test_status_and_coverage(self):
        self.commit()
        self.assertEqual(evaluate_project(self.root, staged=True)[0].status, 'SKIPPED')
        (self.root / 'file.js').write_text('function f(x) { if (x) return 1; return 0; }')
        rule = dict(id='cc', rule_type='max_complexity', description='limit', parameters={'max': 1})
        config = GuardConfig.from_dict({'rules': [rule]})
        report, _ = evaluate_project(self.root, config)
        self.assertTrue(report.has_blocking_errors)
        self.assertEqual(report.status, 'FAIL')
        self.assertEqual(report.coverage['rules_incompatible'], [])
        self.assertEqual(report.coverage['rules_applied'], ['cc'])
        self.assertEqual(report.coverage['analyzed'], 2)
        self.assertEqual(report.coverage['files_with_baseline'], 1)

    def test_rules_positive_negative(self):
        self.src.write_text('import math\ndef f(x):\n if x: return math.pi\n return 1')
        for kind, trigger, safe in [('max_complexity', {'max': 1}, {'max': 3}),
                                    ('max_lines', {'max': 1}, {'max': 10}),
                                    ('forbidden_import', {'forbidden': ['math']}, {'forbidden': ['sys']})]:
            for params, expected in [(trigger, 'FAIL'), (safe, 'PASS')]:
                rule = dict(id='r', description='r', rule_type=kind, parameters=params)
                config = GuardConfig.from_dict({'rules': [rule]})
                self.assertEqual(evaluate_project(self.root, config)[0].status, expected)

    def test_mcp_extra_project_and_subproject_checkpoint(self):
        self.commit()
        other = self.base / 'other'
        other.mkdir()
        server = MCPServer(str(self.root), allowed_roots=[other, self.src.parent],
                           permissions={'vibeguard_baseline', 'vibeguard_checkpoint'})
        server.call_tool('vibeguard_baseline', {'project_root': str(other)})
        self.assertTrue((other / '.vibeguard/baseline.json').exists())
        with self.assertRaises(ValueError):
            server.call_tool('vibeguard_checkpoint', {'project_root': str(self.src.parent)})

    def test_staged_rename_and_delete(self):
        self.commit()
        self.git('mv', str(self.src), str(self.root / 'moved.py'))
        for flags in ({'staged': True}, {'diff': True}):
            report, _ = evaluate_project(self.root, **flags)
            self.assertEqual(report.status, 'FAIL')
            self.assertEqual(report.findings[0].file_path, self.src.relative_to(self.root).as_posix())

    def test_invalid_baseline_ci(self):
        (self.root / 'bad.json').write_text('{')
        with contextlib.redirect_stdout(io.StringIO()) as output:
            rc = main(['ci', '--project', str(self.root), '--baseline', 'bad.json', '--json'])
        self.assertEqual(rc, 1)
        self.assertEqual(json.loads(output.getvalue())['status'], 'ERROR')

    def test_build_requirement(self):
        (self.root / 'pyproject.toml').write_text('[build-system]\nrequires = ["fixturebuilder>=61"]')
        self.src.write_text('import fixturebuilder')
        self.assertEqual(evaluate_project(self.root)[0].status, 'PASS')

    def test_unreadable_index(self):
        self.commit()
        run = subprocess.run

        def fail(args, **kwargs):
            if args[:2] == ['git', 'checkout-index']:
                return subprocess.CompletedProcess(args, 1, '', 'index unavailable')
            return run(args, **kwargs)

        with patch('subprocess.run', fail), self.assertRaisesRegex(ValueError, 'index unavailable'):
            evaluate_project(self.root, staged=True)

    def test_baseline_only_removal_is_blocked(self):
        self.commit()
        self.git('rm', '.vibeguard/baseline.json')
        with self.assertRaisesRegex(ValueError, 'baseline'):
            evaluate_project(self.root, staged=True)

    def test_readonly_stdio(self):
        request = dict(jsonrpc='2.0', id=1, method='tools/list')
        with patch('sys.stdin', io.StringIO(json.dumps(request) + '\n')), contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(main(['mcp', '--project', str(self.root), '--read-only']), 0)
        self.assertEqual(len(json.loads(out.getvalue())['result']['tools']), 5)

    def test_default_permissions_deny_all_writes(self):
        server = MCPServer(str(self.root), approve_rewind=lambda *_: True)
        self.assertEqual(len(server.list_tools()), 5)
        for operation in ('baseline', 'checkpoint', 'rewind'):
            with self.assertRaises(ValueError):
                server.call_tool('vibeguard_' + operation, {'approved': True})
        self.assertFalse((self.root / '.vibeguard').exists())

    def test_cli_permissions_are_individual_and_host_only(self):
        request = dict(jsonrpc='2.0', id=1, method='tools/list')
        for flags, expected in [
            ([], set()),
            (['--allow-root', str(self.base)], set()),
            (['--allow-write', 'checkpoint'], {'vibeguard_checkpoint'}),
            (['--allow-write', 'baseline', '--allow-write', 'checkpoint'],
             {'vibeguard_baseline', 'vibeguard_checkpoint'}),
        ]:
            with patch('sys.stdin', io.StringIO(json.dumps(request) + '\n')), contextlib.redirect_stdout(io.StringIO()) as out:
                self.assertEqual(main(['mcp', '--project', str(self.root)] + flags), 0)
            tools = {tool['name'] for tool in json.loads(out.getvalue())['result']['tools']}
            self.assertEqual(len(tools), 5 + len(expected))
            self.assertEqual(tools & {'vibeguard_baseline', 'vibeguard_checkpoint', 'vibeguard_rewind'}, expected)

    def test_rewind_requires_host_approval_even_when_requested(self):
        for callback in (None, lambda *_: False):
            server = MCPServer(str(self.root), permissions=['vibeguard_rewind'], approve_rewind=callback)
            with self.assertRaises(ValueError), patch('vibeguard.rewind.CheckpointManager') as manager:
                server.call_tool('vibeguard_rewind', {'approved': True, 'confirm': True})
            manager.assert_not_called()

    def ci(self, *options):
        with contextlib.redirect_stdout(io.StringIO()) as buf:
            code = main(['ci', '--project', str(self.root), '--no-comment-pr', '--no-create-patch',
                         '--no-fail-on-drift', *options])
        return code, buf.getvalue()

    def test_only_api_breakage_may_be_advisory(self):
        self.commit()
        self.src.write_text('def replacement(): return 2\n')
        code, raw = self.ci('--json')
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(raw)['status'], 'FAIL')
        for statement, category in [
            ('import missing_vibeguard_dependency_123', 'hallucinated_import'),
            ('def broken(:', 'stub_injected'),
            ("key = 'sk_" + "live_" + "1234567890abcdef1234567890'", 'secret_leak'),
        ]:
            with self.subTest(category=category):
                self.src.write_text(statement + '\n')
                code, raw = self.ci('--json')
                self.assertEqual(code, 1)
                categories = {f['category'] for f in json.loads(raw)['findings']}
                self.assertTrue({category, 'api_breakage'}.issubset(categories))
                self.assertEqual(self.ci()[0], 1)

    def test_no_fail_does_not_waive_rules_or_operational_errors(self):
        self.assertEqual(self.ci('--require-baseline', '--json')[0], 1)
        rule = dict(id='r', description='r', rule_type='max_lines', parameters={'max': 1})
        policy = self.root / '.vibeguard.json'
        policy.write_text(json.dumps({'rules': [rule]}))
        self.src.write_text('x=1\ny=2\n')
        self.assertEqual(self.ci('--json')[0], 1)
        rule['rule_type'] = 'max_complexity'
        policy.write_text(json.dumps({'rules': [rule]}))
        (self.root / 'file.js').write_text('function f(x) { if (x) return 1; return 0; }')
        code, raw = self.ci('--json')
        self.assertEqual((code, json.loads(raw)['status']), (1, 'FAIL'))

    def test_pr_reference_uses_base_commit_instead_of_candidate(self):
        self.commit()
        approved = self.base / 'approved.json'
        with approved.open('wb') as dest:
            subprocess.run(['git', 'show', 'HEAD:.vibeguard/baseline.json'], cwd=self.root,
                           check=True, stdout=dest)
        self.src.write_text('def replacement(): return 2\n')
        self.engine.save_baseline()
        self.assertEqual(json.loads(self.ci('--json')[1])['status'], 'PASS')
        _, raw = self.ci('--require-baseline', '--baseline', str(approved), '--json')
        self.assertEqual(json.loads(raw)['findings'][0]['category'], 'api_breakage')

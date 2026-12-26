import mailbox
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing, redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from EML2MBOX import eml_to_mbox


class DestinationTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.source = self.root / 'input.EML'
        self.data = b'Subject: Example\nMessage-ID: <one@example.org>\n\nBody\n'
        self.source.write_bytes(self.data)
        self.archive = self.root / 'output.mbox'

    def assert_original(self):
        self.assertEqual(self.source.read_bytes(), self.data)
        self.assertFalse((self.root / 'Example.eml').exists())

    def link(self, target, link, symbolic=False):
        try:
            if symbolic:
                link.symlink_to(target)
            else:
                os.link(target, link)
        except OSError as error:
            self.skipTest(str(error))

    def test_invalid_destinations_do_not_prompt_or_rename(self):
        for path in ('', '  ', '.', '..', str(self.root), str(self.root / 'new') + os.sep):
            with self.subTest(path=path), patch('builtins.input') as prompt:
                eml_to_mbox(self.root, path)
                prompt.assert_not_called()
                self.assert_original()
                self.assertFalse((self.root / 'new').exists())

    def test_existing_symlink_to_source_is_rejected_before_confirmation(self):
        self.link(self.source, self.archive, symbolic=True)
        with patch('builtins.input') as prompt:
            eml_to_mbox(self.root, self.archive)
            prompt.assert_not_called()
        self.assert_original()

    def test_output_becomes_source_alias_during_confirmation(self):
        for symbolic in (False, True):
            for existing in (False, True):
                with self.subTest(symbolic=symbolic, existing=existing):
                    if existing:
                        self.archive.touch()

                    def confirm(prompt):
                        if existing:
                            self.archive.unlink()
                        self.link(self.source, self.archive, symbolic)
                        return 'y'

                    with patch('builtins.input', side_effect=confirm) as prompt:
                        eml_to_mbox(self.root, self.archive)
                        prompt.assert_called_once()
                    self.assert_original()
                    self.assertEqual(self.archive.read_bytes(), self.data)
                    self.archive.unlink()

    def test_output_swapped_at_mailbox_open(self):
        real_mbox = mailbox.mbox

        def swap(path, *args, **kwargs):
            self.archive.unlink()
            self.link(self.source, self.archive)
            return real_mbox(path, *args, **kwargs)

        with patch('builtins.input', return_value='y'), patch('mailbox.mbox', side_effect=swap) as opened:
            eml_to_mbox(self.root, self.archive)
            opened.assert_called_once()
        self.assert_original()
        self.assertEqual(self.archive.read_bytes(), self.data)

    def test_source_replaced_during_confirmation(self):
        def confirm(prompt):
            self.source.rename(self.root / 'old.eml')
            self.source.write_bytes(b'Subject: Replacement\n\nNew\n')
            return 'y'

        with patch('builtins.input', side_effect=confirm):
            eml_to_mbox(self.root, self.archive)
        self.assertEqual((self.root / 'old.eml').read_bytes(), self.data)
        self.assertEqual(self.source.read_bytes(), b'Subject: Replacement\n\nNew\n')
        self.assertFalse(self.archive.exists())

    def test_unreadable_entry_does_not_block_conversion(self):
        problem = self.root / 'denied.eml'
        problem.write_bytes(b'Subject: Denied\n\nTest\n')
        real_stat = os.stat

        def stat(path, *args, **kwargs):
            if path == str(problem):
                raise PermissionError(path)
            return real_stat(path, *args, **kwargs)

        with patch('os.stat', side_effect=stat), patch('builtins.input', return_value='y'):
            eml_to_mbox(self.root, self.archive)
        self.assertTrue(problem.exists())
        with closing(mailbox.mbox(self.archive, create=False)) as box:
            self.assertEqual([msg['Subject'] for msg in box], ['Example'])

    def test_invalid_link_is_skipped(self):
        loop = self.root / 'loop.eml'
        self.link(loop, loop, symbolic=True)
        with patch('builtins.input', return_value='y'):
            eml_to_mbox(self.root, self.archive)
        with closing(mailbox.mbox(self.archive, create=False)) as box:
            self.assertEqual([msg['Subject'] for msg in box], ['Example'])

    def test_only_invalid_entries_do_not_create_output(self):
        self.source.unlink()
        (self.root / 'folder.eml').mkdir()
        loop = self.root / 'loop.eml'
        self.link(loop, loop, symbolic=True)
        with patch('builtins.input') as prompt:
            eml_to_mbox(self.root, self.archive)
            prompt.assert_not_called()
        self.assertFalse(self.archive.exists())

    def test_duplicate_subject_with_free_target(self):
        second = self.root / 'second.EmL'
        other = self.data.replace(b'one@', b'two@')
        second.write_bytes(other)
        (self.root / 'folder.eml').mkdir()
        with patch('builtins.input', return_value='y'):
            eml_to_mbox(self.root, self.archive)
        self.assertTrue((self.root / 'Example.eml').is_file())
        sources = [p.read_bytes() for p in self.root.iterdir()
                   if p.is_file() and p.suffix.lower() == '.eml']
        self.assertCountEqual(sources, [self.data, other])
        with closing(mailbox.mbox(self.archive, create=False)) as box:
            self.assertCountEqual([msg['Message-ID'] for msg in box],
                                  ['<one@example.org>', '<two@example.org>'])

    def test_failed_add_preserves_filename(self):
        with redirect_stdout(StringIO()) as output, patch('builtins.input', return_value='y'), patch.object(
                mailbox.mbox, 'add', side_effect=OSError('write failed')):
            eml_to_mbox(self.root, self.archive)
        self.assert_original()
        self.assertIn('Files failed: 1', output.getvalue())
        self.assertNotIn('Conversion completed!', output.getvalue())

    def run_cli(self, output, answer):
        result = subprocess.run(
            [sys.executable, '-X', 'utf8', str(Path(__file__).with_name('EML2MBOX.py').resolve())],
            cwd=self.root, input=f'.\n{output}\n{answer}\n', capture_output=True,
            encoding='utf-8', timeout=15, check=True)
        self.assertEqual(result.stderr, '')
        prompts = (
            'Enter the directory containing EML files (without any quotes): '
            'Enter the output MBOX file path (e.g., /path/to/output.mbox, without any quotes): '
            '\nWARNING: This program will rename all EML filenames in the MBOX file based on the email header.\n'
            'This application respects user privacy, and nothing is shared.\n'
            "Type 'y' to confirm that you understand the implications: "
        )
        self.assertIn(prompts, result.stdout)
        return result.stdout.split(prompts, 1)[1]

    def test_cli_cancel_and_append_existing_archive(self):
        with closing(mailbox.mbox(self.archive)) as box:
            box.add(b'Subject: Existing\n\nOriginal\n')
        original = self.archive.read_bytes()
        self.assertEqual(self.run_cli(self.archive, 'n'), 'Operation cancelled.\n')
        self.assert_original()
        self.assertEqual(self.archive.read_bytes(), original)
        result = self.run_cli(self.archive.name, 'Y')
        self.assertEqual(result, '\n|' + '█' * 50 + '| 100.00%\nConversion completed!\n'
                         'Total files processed: 1\nTotal files renamed: 1\n')
        self.assertTrue(self.archive.read_bytes().startswith(original))
        self.assertEqual((self.root / 'Example.eml').read_bytes(), self.data)
        with closing(mailbox.mbox(self.archive, create=False)) as box:
            self.assertEqual([(msg['Subject'], msg.get_payload()) for msg in box],
                             [('Existing', 'Original\n'), ('Example', 'Body\n')])

    def test_cli_nested_relative_destination(self):
        path = Path('nested folder') / 'sub' / 'out'
        self.run_cli(path, 'n')
        self.assertFalse((self.root / 'nested folder').exists())
        self.run_cli(path, 'y')
        with closing(mailbox.mbox(self.root / path, create=False)) as box:
            self.assertEqual([msg['Message-ID'] for msg in box], ['<one@example.org>'])


if __name__ == '__main__':
    unittest.main()

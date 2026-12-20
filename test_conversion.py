import mailbox
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from EML2MBOX import eml_to_mbox


class ConversionTest(unittest.TestCase):
    def test_output_filename_in_current_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'input.eml').write_bytes(b'Subject: Example\n\nBody\n')
            previous = os.getcwd()
            try:
                os.chdir(root)
                with patch('builtins.input', return_value='y'):
                    eml_to_mbox('.', 'output.mbox')
            finally:
                os.chdir(previous)
            box = mailbox.mbox(str(root / 'output.mbox'), create=False)
            try:
                self.assertEqual([msg['Subject'] for msg in box], ['Example'])
            finally:
                box.close()

    def test_no_output_before_confirmation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            archive = root / 'new' / 'output.mbox'
            eml_to_mbox(str(root), str(archive))
            self.assertFalse(archive.parent.exists())
            (root / 'input.eml').write_bytes(b'Subject: Example\n\nBody\n')
            with patch('builtins.input', return_value='n'):
                eml_to_mbox(str(root), str(archive))
            self.assertFalse(archive.parent.exists())

    def test_output_must_not_be_an_input_message(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / 'input.EML'
            data = b'Subject: Example\n\nBody\n'
            source.write_bytes(data)
            with patch('builtins.input', return_value='y'):
                eml_to_mbox(str(root), str(source))
            self.assertEqual(list(root.iterdir()), [source])
            self.assertEqual(source.read_bytes(), data)

    def test_output_alias_does_not_append_to_source(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / 'input.eml'
            data = b'Subject: Example\n\nBody\n'
            source.write_bytes(data)
            archive = root / 'output.mbox'
            try:
                os.link(source, archive)
            except OSError as error:
                self.skipTest(str(error))
            with patch('builtins.input', return_value='y'):
                eml_to_mbox(str(root), str(archive))
            self.assertEqual(source.read_bytes(), data)
            self.assertEqual(archive.read_bytes(), data)

    def test_directory_with_eml_suffix_is_not_a_message(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'folder.eml').mkdir()
            archive = root / 'output.mbox'
            with patch('builtins.input', return_value='y'):
                eml_to_mbox(str(root), str(archive))
            self.assertFalse(archive.exists())

    def test_unique_subject_still_renames(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / 'first.eml'
            data = b'Subject: Unique\n\nBody\n'
            source.write_bytes(data)
            with patch('builtins.input', return_value='y'):
                eml_to_mbox(str(root), str(root / 'nested' / 'out.mbox'))
            self.assertTrue((root / 'nested' / 'out.mbox').is_file())
            self.assertFalse(source.exists())
            self.assertEqual((root / 'Unique.eml').read_bytes(), data)

    def test_duplicate_subjects_preserve_sources_and_messages(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            archive = root / 'output.mbox'
            sources = {}
            for name in ('first.eml', 'second.EML', 'third.EmL', 'Shared.eml'):
                data = f'Subject: Shared\nMessage-ID: <{Path(name).stem}@example.org>\n\n{name}\n'.encode()
                path = root / name
                path.write_bytes(data)
                sources[path] = data

            with patch('builtins.input', return_value='y'):
                eml_to_mbox(str(root), str(archive))

            for path, data in sources.items():
                self.assertEqual(path.read_bytes(), data)
            box = mailbox.mbox(str(archive), create=False)
            try:
                self.assertCountEqual(
                    [msg['Message-ID'] for msg in box],
                    [f'<{path.stem}@example.org>' for path in sources],
                )
            finally:
                box.close()


if __name__ == '__main__':
    unittest.main()

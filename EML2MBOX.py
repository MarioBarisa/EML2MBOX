import os
import mailbox
import stat
from contextlib import closing
from email import policy
from email.parser import BytesParser
import sys
import logging

# Set up logging
logging.basicConfig(filename='eml_to_mbox.log', level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')

def print_banner():
    banner = r"""
 .----------------.  .----------------.  .----------------.  .----------------.  .----------------.  .----------------.  .----------------.  .----------------. 
| .--------------. || .--------------. || .--------------. || .--------------. || .--------------. || .--------------. || .--------------. || .--------------. |
| |  _________   | || | ____    ____ | || |   _____      | || |    _____     | || | ____    ____ | || |   ______     | || |     ____     | || |  ____  ____  | |
| | |_   ___  |  | || ||_   \  /   _|| || |  |_   _|     | || |   / ___ `.   | || ||_   \  /   _|| || |  |_   _ \    | || |   .'    `.   | || | |_  _||_  _| | |
| |   | |_  \_|  | || |  |   \/   |  | || |    | |       | || |  |_/___) |   | || |  |   \/   |  | || |    | |_) |   | || |  /  .--.  \  | || |   \ \  / /   | |
| |   |  _|  _   | || |  | |\  /| |  | || |    | |   _   | || |   .'____.'   | || |  | |\  /| |  | || |    |  __'.   | || |  | |    | |  | || |    > `' <    | |
| |  _| |___/ |  | || | _| |_\/_| |_ | || |   _| |__/ |  | || |  / /____     | || | _| |_\/_| |_ | || |   _| |__) |  | || |  \  `--'  /  | || |  _/ /'`\ \_  | |
| | |_________|  | || ||_____||_____|| || |  |________|  | || |  |_______|   | || ||_____||_____|| || |  |_______/   | || |   `.____.'   | || | |____||____| | |
| |              | || |              | || |              | || |              | || |              | || |              | || |              | || |              | |
| '--------------' || '--------------' || '--------------' || '--------------' || '--------------' || '--------------' || '--------------' || '--------------' |
 '----------------'  '----------------'  '----------------'  '----------------'  '----------------'  '----------------'  '----------------'  '----------------' 
                       A simple EML to MBOX converter by Mario Bariša (https://barisa.me)
    """
    print(banner)

def print_progress_bar(iteration, total, length=50):
    percent = (iteration / total) * 100
    filled_length = int(length * iteration // total)
    bar = '█' * filled_length + '-' * (length - filled_length)
    sys.stdout.write(f'\r|{bar}| {percent:.2f}%')
    sys.stdout.flush()


def find_messages(directory):
    messages = {}
    with os.scandir(directory) as entries:
        for entry in entries:
            if not entry.name.lower().endswith('.eml'):
                continue
            try:
                # DirEntry.stat() can omit file identity on Windows.
                info = os.stat(entry.path)
            except OSError as error:
                logging.warning("Skipping %s: %s", entry.name, error)
                continue
            if stat.S_ISREG(info.st_mode):
                messages[entry.name] = info
    return messages


def check_output(info, messages):
    if not stat.S_ISREG(info.st_mode):
        raise ValueError("The output MBOX path must name a regular file.")
    if any(os.path.samestat(info, source) for source in messages.values()):
        raise ValueError("The output MBOX file must be different from the input EML files.")


def validate_output(path, messages):
    if not os.path.basename(path).strip() or os.path.basename(path) in ('.', '..'):
        raise ValueError("Please enter an output MBOX filename.")
    path = os.path.abspath(os.path.expanduser(path))
    try:
        info = os.stat(path)
    except FileNotFoundError:
        return path
    check_output(info, messages)
    return path


def eml_to_mbox(eml_directory, mbox_file):
    try:
        messages = find_messages(eml_directory)
        if not messages:
            print("No EML files found in the specified directory.")
            return
        mbox_file = validate_output(mbox_file, messages)
    except (OSError, ValueError) as error:
        print(error)
        return

    print("\nWARNING: This program will rename all EML filenames in the MBOX file based on the email header.")
    print("This application respects user privacy, and nothing is shared.")

    # Confirmation from the user
    confirmation = input("Type 'y' to confirm that you understand the implications: ")
    if confirmation.lower() != 'y':
        print("Operation cancelled.")
        return

    try:
        # Files can change while the confirmation prompt is on screen.
        current = find_messages(eml_directory)
        validate_output(mbox_file, current)
        for name, original in messages.items():
            if name not in current or not os.path.samestat(original, current[name]):
                raise ValueError(f"Input changed during confirmation: {name}")
        os.makedirs(os.path.dirname(mbox_file), exist_ok=True)
        # Exclusive creation avoids mailbox's truncating fallback for a missing file.
        try:
            with open(mbox_file, 'xb'):
                pass
        except FileExistsError:
            pass

        with closing(mailbox.mbox(mbox_file, create=False)) as mbox:
            # mbox has no public fileno(). Check the handle it actually writes to.
            output = os.fstat(mbox._file.fileno())
            check_output(output, current)
            if not mbox._file.writable():
                raise PermissionError(f"Cannot write to {mbox_file}")
            renamed_files_count, failures = convert_messages(eml_directory, messages, mbox)
    except (OSError, ValueError, mailbox.Error) as error:
        print(error)
        return

    total_files = len(messages) - failures
    if failures:
        print(f"\nConversion finished with errors. Files failed: {failures}")
    else:
        print("\nConversion completed!")
    print(f"Total files processed: {total_files}")
    print(f"Total files renamed: {renamed_files_count}")
    logging.info(f"Conversion completed: {total_files} files processed, {renamed_files_count} files renamed.")


def convert_messages(eml_directory, messages, mbox):
    total_files = len(messages)
    renamed_files_count = 0
    failures = 0

    # Iterate through all EML files in the specified directory
    for i, filename in enumerate(messages):
        eml_path = os.path.join(eml_directory, filename)

        try:
            # Read the EML file
            with open(eml_path, 'rb') as eml_file:
                if not os.path.samestat(messages[filename], os.fstat(eml_file.fileno())):
                    raise ValueError("Input file changed during conversion")
                msg = BytesParser(policy=policy.default).parse(eml_file)

            # Keep the original filename if archiving fails.
            mbox.add(msg)

            # Get the subject header to use as the new filename
            subject = msg['subject']
            if subject:
                # Clean the subject to create a valid filename
                subject = ''.join(c if c.isalnum() or c in (' ', '.', '_', '-') else '_' for c in subject)
                new_filename = f"{subject}.eml"
                new_eml_path = os.path.join(eml_directory, new_filename)

                # The target may be another message still waiting to be read.
                if not os.path.lexists(new_eml_path):
                    try:
                        os.rename(eml_path, new_eml_path)
                    except OSError as error:
                        logging.warning("Keeping original filename %s: %s", filename, error)
                    else:
                        renamed_files_count += 1
                        logging.info(f"Renamed file: {filename} to {new_filename}")

            # Update progress bar
            print_progress_bar(i + 1, total_files)

        except Exception as e:
            failures += 1
            print(f"\nError processing file {filename}: {e}")
            logging.error(f"Error processing file {filename}: {e}")

    return renamed_files_count, failures


if __name__ == "__main__":
    print_banner()
    # Specify the directory containing EML files and the output MBOX file
    eml_directory = input("Enter the directory containing EML files (without any quotes): ")
    mbox_file = input("Enter the output MBOX file path (e.g., /path/to/output.mbox, without any quotes): ")

    eml_to_mbox(eml_directory, mbox_file)

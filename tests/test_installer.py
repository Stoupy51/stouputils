""" Programs installed from archives, folders and addresses, always into a throwaway folder and never into the PATH. """
# Imports
import os
import sys
import tarfile
import threading
import zipfile
from contextlib import nullcontext
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

import pytest

from stouputils.installer import add_to_path_windows, check_executable, get_install_path, install_program


# Functions
@pytest.fixture
def program(tmp_path: Path) -> Path:
	(tmp_path / "source/tool-1.0/bin").mkdir(parents=True)
	(tmp_path / "source/tool-1.0/bin/tool").write_text("#!/bin/sh\necho ready\n")
	(tmp_path / "source/tool-1.0/bin/tool").chmod(0o755)
	return tmp_path / "source/tool-1.0"


def install(source: str, folder: Path) -> Path:
	""" Install into a folder that exists, and give the program found there. """
	folder.mkdir()
	assert install_program(source, str(folder), program_name="tool", add_path=False)
	return folder / "bin/tool"


def test_a_folder_installs_into_one_that_exists(program: Path, tmp_path: Path) -> None:
	assert install(str(program), tmp_path / "installed").is_file()


def test_a_program_unzipped_can_be_run(program: Path, tmp_path: Path) -> None:
	with zipfile.ZipFile(tmp_path / "tool.zip", "w") as archive:
		archive.write(program / "bin/tool", "tool-1.0/bin/tool")
	assert os.access(install(str(tmp_path / "tool.zip"), tmp_path / "installed"), os.X_OK)


def test_a_tar_installs_from_its_address(program: Path, tmp_path: Path) -> None:
	with tarfile.open(tmp_path / "tool.tar.xz", "w:xz") as archive:
		archive.add(program, "tool-1.0")
	server = ThreadingHTTPServer(("127.0.0.1", 0), partial(SimpleHTTPRequestHandler, directory=str(tmp_path)))
	threading.Thread(target=server.serve_forever, daemon=True).start()
	try:
		assert install(f"http://127.0.0.1:{server.server_port}/tool.tar.xz?raw=true", tmp_path / "installed").is_file()
	finally:
		server.shutdown()
		server.server_close()


def test_macos_installs_as_linux_does(monkeypatch: pytest.MonkeyPatch) -> None:
	monkeypatch.setattr("builtins.input", lambda: "")
	assert get_install_path("tool", platform_str="Darwin", ask_global=2).endswith("/tool")


def test_the_path_of_the_user_is_completed_whatever_its_case(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	""" Windows reads a value under any case, and keeps the one it was first written in. The registry is a stand-in. """
	written: list[str] = []

	def open_key(*_: object) -> nullcontext[None]:
		return nullcontext()

	def query(_: object, name: str) -> tuple[str, int]:
		assert name.upper() == "PATH"
		return "C:\\Tools;", 2

	def write(*arguments: object) -> None:
		written.append(str(arguments[-1]))
	registry = SimpleNamespace(HKEY_CURRENT_USER=1, KEY_READ=1, KEY_WRITE=2, REG_EXPAND_SZ=2)
	registry.OpenKey, registry.QueryValueEx, registry.SetValueEx = open_key, query, write
	monkeypatch.setitem(sys.modules, "winreg", registry)
	monkeypatch.chdir(tmp_path)
	add_to_path_windows("new")
	assert written == ["C:\\Tools;new"]


def test_a_path_typed_from_the_home_folder_leads_there(monkeypatch: pytest.MonkeyPatch) -> None:
	monkeypatch.setattr("builtins.input", lambda: "~/tool")
	assert Path(get_install_path("tool", ask_global=2)) == Path.home() / "tool"


def test_a_program_that_answers_on_its_error_output_is_found(tmp_path: Path) -> None:
	""" As FFmpeg does. Windows reads the script too, its name ending with ``.bat``, and only complains about the first line. """
	(tmp_path / "tool.bat").write_text("#!/bin/sh\necho tool version 1>&2\n")
	(tmp_path / "tool.bat").chmod(0o755)
	check_executable(str(tmp_path / "tool.bat"), "tool version", {})


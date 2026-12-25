""" The upscaler, with a stand-in for its executable, and the documentation builder. """
# Imports
import runpy
import shutil
import subprocess
import sys
import tomllib
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from PIL import Image

import stouputils as stp
from stouputils.applications.automatic_docs import get_zensical_config_content, sphinx_docs
from stouputils.applications.automatic_docs.sphinx import builder
from stouputils.applications.upscaler import get_recommended_bitrate, upscale, upscale_folder, upscale_video
from stouputils.applications.upscaler.config import Config

# Constants
STAND_IN: str = """
import sys
from pathlib import Path
from PIL import Image
source, target = map(Path, sys.argv[1:3])
for image in source.iterdir() if source.is_dir() else [source]:
	print(image.name, file=open(Path(__file__).with_suffix(".log"), "a"))
	Image.open(image).resize((32, 32)).save(target / f"{image.stem}.png" if target.is_dir() else target)
"""
""" Program that enlarges images as waifu2x is asked to, and writes the name of each one in a log. """


# Functions
@pytest.fixture
def log(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
	(tmp_path / "stand_in.py").write_text(STAND_IN)
	monkeypatch.setattr(Config, "UPSCALER_EXECUTABLE", sys.executable)
	monkeypatch.setattr(Config, "UPSCALER_ARGS", (str(tmp_path / "stand_in.py"), "INPUT_PATH", "OUTPUT_PATH", "UPSCALE_RATIO"))
	monkeypatch.setattr(Config, "upscaler_executable_checked", True)
	return tmp_path / "stand_in.log"


def test_an_image_keeps_the_name_it_is_given(log: Path, tmp_path: Path) -> None:
	Image.new("RGB", (4, 4)).save(tmp_path / "in.png")
	upscale(str(tmp_path / "in.png"), str(tmp_path / "out.png"), 2)
	assert (tmp_path / "out.png").is_file()


@pytest.mark.parametrize("at_once", ["at once", "one by one"])
def test_a_folder_is_resumed_and_keeps_transparency(log: Path, tmp_path: Path, at_once: str) -> None:
	for folder in ("in", "out"):
		(tmp_path / folder).mkdir()
	Image.new("RGB", (4, 4)).save(tmp_path / "in/opaque.png")
	Image.new("RGBA", (4, 4)).save(tmp_path / "in/transparent.png")
	for _ in range(2):
		upscale_folder(str(tmp_path / "in"), str(tmp_path / "out"), 2, slightly_faster_mode=at_once == "at once")
	assert sorted(path.name for path in (tmp_path / "out").iterdir()) == ["opaque.jpg", "transparent.png"]
	assert sorted(log.read_text().split()) == ["opaque.png", "transparent.png"]


@pytest.mark.parametrize("at_once", ["at once", "one by one"])
def test_an_image_cut_short_by_an_interruption_is_done_again(log: Path, tmp_path: Path, at_once: str) -> None:
	for folder in ("in", "out"):
		(tmp_path / folder).mkdir()
		for name in ("cut.png", "whole.png"):
			Image.new("RGB", (4, 4)).save(tmp_path / folder / name)
	cut: Path = tmp_path / "out/cut.png"
	cut.write_bytes(cut.read_bytes()[:-20])
	upscale_folder(str(tmp_path / "in"), str(tmp_path / "out"), 2, slightly_faster_mode=at_once == "at once")
	assert sorted(path.name for path in (tmp_path / "out").iterdir()) == ["cut.jpg", "whole.jpg"]
	assert log.read_text().split() == ["cut.png"]


@pytest.fixture
def studio(log: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
	""" The folders of the video upscaler, which encodes on the processor. """
	if shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None:
		pytest.skip("FFmpeg makes the videos")
	for folder in ("input", "progress", "output"):
		(tmp_path / folder).mkdir()
	monkeypatch.setattr(Config, "ffmpeg_executable_checked", True)
	monkeypatch.setattr(Config, "SLIGHTLY_FASTER_MODE", True)
	monkeypatch.setattr(Config, "FFMPEG_ARGS", ("-c:v", "mpeg4", "-map", "0:v:0", "-y"))
	monkeypatch.setattr(sys, "argv", ["upscaler", "--upscale", "2"])
	return tmp_path


def film(path: Path, frames: int = 12) -> None:
	""" Write a video with transparency at 24 frames a second. """
	source: list[str] = ["-f", "lavfi", "-i", "testsrc=size=16x16:rate=24", "-frames:v", str(frames)]
	subprocess.run(["ffmpeg", "-v", "error", "-y", *source, "-c:v", "qtrle", "-pix_fmt", "argb", "-f", "mov", str(path)], check=True)


def upscaled_frames(studio: Path, name: str) -> int | None:
	""" How many frames a video has once upscaled, None when it is not. """
	upscale_video(name, *(str(studio / folder) for folder in ("input", "progress", "output")))
	if not (studio / "output" / name).exists():
		return None
	command: list[str] = ["ffprobe", "-v", "error", "-count_frames", "-show_entries", "stream=nb_read_frames", "-of", "csv=p=0"]
	return int(subprocess.run([*command, str(studio / "output" / name)], capture_output=True, text=True, check=True).stdout)


def test_a_video_is_upscaled_whole_whatever_its_name(studio: Path) -> None:
	film(studio / "input/100% real.mov")
	assert upscaled_frames(studio, "100% real.mov") == 12


def test_a_file_that_is_no_video_is_left_out(studio: Path) -> None:
	(studio / "input/desktop.ini").write_text("not a video")
	assert upscaled_frames(studio, "desktop.ini") is None


def test_a_video_that_failed_does_not_pass_for_done(studio: Path) -> None:
	film(studio / "input/a.webm")
	assert upscaled_frames(studio, "a.webm") is None
	assert not any((studio / "output").iterdir())


def test_a_video_started_over_forgets_the_frames_of_the_one_before(studio: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	monkeypatch.setattr("builtins.input", lambda: "n")
	for frames in (20, 5):
		film(studio / "input/a.mov", frames)
		(studio / "output/a.mov").unlink(missing_ok=True)
		assert upscaled_frames(studio, "a.mov") == frames


def test_the_bitrate_follows_the_frame_rate(studio: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	commands: list[list[str]] = []
	run: Any = subprocess.run

	def spy(command: list[str], **options: Any) -> Any:
		commands.append(command)
		return run(command, **options)
	film(studio / "input/a.mov")
	monkeypatch.setattr(subprocess, "run", spy)
	upscaled_frames(studio, "a.mov")
	assert any(f"{get_recommended_bitrate((32, 32), 24)}k" in command for command in commands)


@pytest.mark.parametrize("colors", [(), ((1.0, 0.5, 0.0),), ((1.0, 0.5, 0.0, 0.5),)])
def test_segments_are_exported_with_or_without_colors(tmp_path: Path, colors: tuple[tuple[float, ...], ...]) -> None:
	pytest.importorskip("skimage")
	cube = np.zeros((4, 4, 4), dtype=bool)
	cube[1:3, 1:3, 1:3] = True
	stp.numpy_segments_to_obj(str(tmp_path / "a.obj"), [(cube, color) for color in colors] or [cube])
	assert "\nf " in (tmp_path / "a.obj").read_text()


def test_the_single_channel_of_a_volume_makes_a_gif(tmp_path: Path) -> None:
	stp.numpy_to_gif(str(tmp_path / "a.gif"), np.zeros((3, 8, 8, 1)))
	assert (tmp_path / "a.gif").is_file()


@pytest.fixture
def documented(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[..., list[str]]:
	""" Builds the documentation of a package without running Sphinx, and gives the folders it would write. """
	def document(**options: Any) -> list[str]:
		built: list[str] = []

		def build(build_dir: str, **_: str) -> None:
			built.append(Path(build_dir).name)
			Path(build_dir).mkdir(parents=True)
		sphinx_docs(str(tmp_path), "demo", get_versions_function=nothing, generate_docs_function=build, **options)
		return built

	def nothing(*_: object) -> list[str]:
		return []
	(tmp_path / "README.md").write_text("# Demo")
	monkeypatch.setattr(builder, "check_dependencies", nothing)
	return document


def test_the_documentation_of_a_development_version_has_its_own_folder(documented: Callable[..., list[str]]) -> None:
	assert documented(version="v1.0.0dev2") == ["v1.0.0dev2"]


def test_sphinx_is_told_what_it_was_asked(
	documented: Callable[..., list[str]], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
	documented(author='Jean "Stoupy"', skip_undocumented=False)
	monkeypatch.setattr(sys, "path", [*sys.path])
	settings: dict[str, Any] = runpy.run_path(str(tmp_path / "docs/source/conf.py"))
	assert settings["author"] == 'Jean "Stoupy"'
	assert settings["autodoc_default_options"]["undoc-members"]
	assert sys.path[0] == tmp_path.as_posix()


def test_a_documentation_that_sphinx_cannot_build_is_an_error(tmp_path: Path) -> None:
	pytest.importorskip("sphinx")
	with pytest.raises(RuntimeError, match="could not build"):
		builder.generate_documentation(str(tmp_path / "missing"), str(tmp_path), str(tmp_path / "demo"), str(tmp_path / "html"))


def test_zensical_is_told_a_name_with_quotes() -> None:
	config: str = get_zensical_config_content("demo", "demo", "docs", "site", 'Jean "Stoupy"', "1.0.0", "2026", "", "")
	assert tomllib.loads(config)["project"]["site_author"] == 'Jean "Stoupy"'


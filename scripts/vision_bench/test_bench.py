"""Dataset conversion and split rules. Training and scoring need the GPU packages; see README.md."""

from __future__ import annotations

import os
import zipfile
from pathlib import Path

import bench
import pytest

CLASSES = ["helmet", "head"]


def _voc(folder: Path, stem: str, objects: str, size: str = "<width>200</width><height>100</height>") -> Path:
    (folder / f"{stem}.jpg").write_bytes(stem.encode())
    path = folder / f"{stem}.xml"
    path.write_text(f"<annotation><size>{size}</size>{objects}</annotation>", encoding="utf-8")
    return path


def _box(name: str, x1: int, y1: int, x2: int, y2: int) -> str:
    return (
        f"<object><name>{name}</name><bndbox><xmin>{x1}</xmin><ymin>{y1}</ymin>"
        f"<xmax>{x2}</xmax><ymax>{y2}</ymax></bndbox></object>"
    )


def test_voc_boxes_are_normalised_and_unknown_classes_dropped(tmp_path: Path) -> None:
    path = _voc(tmp_path, "a", _box("head", 50, 25, 150, 75) + _box("person", 0, 0, 200, 100))
    assert bench.voc_boxes(path, CLASSES) == ["1 0.500000 0.500000 0.500000 0.500000"]


def test_voc_boxes_are_clipped_and_empty_ones_dropped(tmp_path: Path) -> None:
    path = _voc(tmp_path, "a", _box("helmet", 100, 0, 400, 100) + _box("helmet", 250, 0, 300, 100))
    assert bench.voc_boxes(path, CLASSES) == ["0 0.750000 0.500000 0.500000 1.000000"]


def test_voc_without_image_size_is_an_error(tmp_path: Path) -> None:
    path = _voc(tmp_path, "a", _box("helmet", 0, 0, 1, 1), size="")
    with pytest.raises(ValueError, match="missing image size"):
        bench.voc_boxes(path, CLASSES)


def test_same_bytes_always_land_in_the_same_split() -> None:
    splits = [bench.split_for(str(i).encode()) for i in range(2000)]
    assert splits == [bench.split_for(str(i).encode()) for i in range(2000)]
    assert 0.17 < splits.count("test") / 2000 < 0.23
    assert 0.08 < splits.count("valid") / 2000 < 0.12


def test_prepare_keeps_every_image_and_round_trips_class_names(tmp_path: Path) -> None:
    voc = tmp_path / "voc"
    voc.mkdir()
    for i in range(40):
        _voc(voc, f"{i:03}", _box("helmet", 0, 0, 100, 50))
    (voc / "039.jpg").unlink()
    out = tmp_path / "data"

    report = bench.prepare(voc, out, CLASSES)

    assert sum(c.get("images", 0) for c in report["counts"].values()) == 39
    assert report["annotations_without_image"] == 1
    assert bench.load_classes(out) == CLASSES
    for split in bench.SPLITS:
        images = {p.stem for p in (out / split / "images").iterdir()}
        assert images == {p.stem for p in (out / split / "labels").iterdir()}


def test_prepare_refuses_to_mix_into_an_existing_dataset(tmp_path: Path) -> None:
    (tmp_path / "keep.txt").write_text("x", encoding="utf-8")
    with pytest.raises(SystemExit, match="not empty"):
        bench.prepare(tmp_path, tmp_path, CLASSES)


def test_existing_weights_become_absolute_and_release_names_pass_through(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    Path("best.pth").write_bytes(b"x")
    assert bench.local_path("best.pth") == str((tmp_path / "best.pth").resolve())
    assert bench.local_path("rf-detr-nano.pth") == "rf-detr-nano.pth"


def _checkpoint(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("data", text)


def _read(path: Path) -> str:
    with zipfile.ZipFile(path) as z:
        return z.read("data").decode()


def test_a_checkpoint_cut_short_is_replaced_by_the_saved_one(tmp_path: Path) -> None:
    run, saved, names = tmp_path / "run", tmp_path / "saved", ("last.pt",)
    with bench.checkpoints(run, saved, names, minutes=60):
        assert not (run / "last.pt").exists()
        _checkpoint(run / "last.pt", "epoch 3")
    (run / "last.pt").write_bytes(b"")  # the machine stopped during the next write

    with bench.checkpoints(run, saved, names, minutes=60):
        assert _read(run / "last.pt") == "epoch 3"


def test_a_half_written_checkpoint_never_overwrites_a_good_one(tmp_path: Path) -> None:
    run, saved = tmp_path / "run", tmp_path / "saved"
    _checkpoint(run / "last.pt", "epoch 3")
    bench.save_checkpoints(run, saved, ("last.pt",))
    whole = (run / "last.pt").read_bytes()
    (run / "last.pt").write_bytes(whole[: len(whole) // 2])
    os.utime(run / "last.pt", (4e9, 4e9))

    bench.save_checkpoints(run, saved, ("last.pt",))

    assert _read(saved / "last.pt") == "epoch 3"

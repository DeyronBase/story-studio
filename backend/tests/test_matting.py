"""Параллакс без моделей вырезки: программа не падает — кадр двигается целиком, без вырезки."""
import numpy as np

from storystudio import matting, parallax


def test_without_models_falls_back(home, tmp_path):
    img = np.full((120, 200, 3), 90, np.uint8)
    img[40:80, 80:120] = 200
    assert not matting.available()
    assert parallax._layers(img, np.zeros((120, 200), np.float32), tmp_path / "x.png") is None
    frames = list(parallax.frames(img, np.random.rand(120, 200).astype(np.float32), 3, "right", 160, 90, image=tmp_path / "x.png"))
    assert len(frames) == 3 and frames[0].shape == (90, 160, 3)

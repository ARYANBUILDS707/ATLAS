"""Before/after imagery, status masks and detector masks for one processed real scene (D125).

  uv run python ../scripts/sar_preprocessing/figures.py PROC_DIR OUT_DIR NAME
"""

import sys
from pathlib import Path

import matplotlib
import numpy as np
import rasterio
from matplotlib.colors import ListedColormap

matplotlib.use("Agg")
from matplotlib import pyplot as plt  # noqa: E402

STEP = 4
STATUS_COLOURS = ["#000000", "#ff00ff", "#1b9e77", "#e6ab02", "#d95f02", "#7570b3"]
STATUS_LABELS = ["outside footprint", "missing", "reliable", "SNR < 0 dB", "noise floor",
                 "noise unknown"]


def db(path, band, linear=False):
    with rasterio.open(path) as f:
        a = f.read(band)[::STEP, ::STEP].astype(np.float64)
    if linear:
        with np.errstate(divide="ignore", invalid="ignore"):
            a = np.where(a > 0, 10 * np.log10(a), np.nan)
    return a


def main(proc: Path, out: Path, name: str):
    out.mkdir(parents=True, exist_ok=True)
    fig, axes = plt.subplots(2, 4, figsize=(20, 10))
    for r, (band, pol) in enumerate(((1, "VV"), (2, "VH"))):
        imgs = [("A with noise", db(proc / "A_with-noise.tif", band)),
                ("B noise removed, original (NaN)", db(proc / "B_nr-nan.tif", band)),
                ("C noise removed, SNAP clip", db(proc / "C_nr-snap-clip_linear.tif", band, True))]
        lo, hi = np.nanpercentile(imgs[0][1], [2, 98])
        lo -= 6  # show the darker noise-removed values on the same scale
        for c, (title, img) in enumerate(imgs):
            ax = axes[r, c]
            ax.set_facecolor("#ff00ff")  # NaN shows magenta
            ax.imshow(img, cmap="gray", vmin=lo, vmax=hi)
            ax.set_title(f"{pol}: {title}")
        with rasterio.open(proc / "status.tif") as f:
            st = f.read(band)[::STEP, ::STEP].astype(float)
        st[st == 255] = np.nan
        axes[r, 3].imshow(st, cmap=ListedColormap(STATUS_COLOURS), vmin=-0.5, vmax=5.5,
                          interpolation="nearest")
        axes[r, 3].set_title(f"{pol} measurement status")
    handles = [plt.Rectangle((0, 0), 1, 1, color=c) for c in STATUS_COLOURS]
    fig.legend(handles, STATUS_LABELS, loc="lower center", ncol=6)
    for ax in axes.flat:
        ax.set_axis_off()
    fig.suptitle(f"{name}: real Sentinel-1, magenta = NaN (no value). Grey scale "
                 f"{lo:.0f} to {hi:.0f} dB")
    fig.tight_layout(rect=(0, 0.05, 1, 0.97))
    fig.savefig(out / f"{name}_imagery_status.png", dpi=70)
    plt.close(fig)

    masks = sorted(proc.glob("mask_*.tif"))
    if masks:
        dets = sorted({m.stem.split("_", 1)[1].rsplit("_", 1)[0] for m in masks})
        keys = "ABC"
        vv = db(proc / "A_with-noise.tif", 1)
        lo, hi = np.nanpercentile(vv, [2, 98])
        fig, axes = plt.subplots(len(dets), 3, figsize=(15, 5 * len(dets)), squeeze=False)
        for i, det in enumerate(dets):
            for j, k in enumerate(keys):
                ax = axes[i, j]
                ax.set_axis_off()
                path = proc / f"mask_{det}_{k}.tif"
                if not path.exists():
                    ax.set_title(f"{det} on {k}: not run")
                    continue
                with rasterio.open(path) as f:
                    m = f.read(1)[::STEP, ::STEP]
                ax.imshow(vv, cmap="gray", vmin=lo, vmax=hi)
                ax.imshow(np.ma.masked_where(m != 1, m), cmap="autumn", alpha=0.8)
                ax.set_title(f"{det} on {k}: {float((m == 1).mean()) * 100:.2f}% flagged")
        fig.suptitle(f"{name}: unreviewed candidate masks by preprocessing variant (not oil)")
        fig.tight_layout()
        fig.savefig(out / f"{name}_detectors.png", dpi=60)
        plt.close(fig)


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3])

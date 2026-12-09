"""Kaggle dataset links as the data source: downloaded in the cloud, never through the user's computer.
Public datasets need no Kaggle account (checked with kagglehub 1.0.3)."""
from __future__ import annotations

import re

_NAME = r"([A-Za-z0-9_\-]+)/([A-Za-z0-9_\-.]+)"
_FORMS = (rf"kaggle\.com/datasets/{_NAME}",                      # the address bar
          rf"^kaggle:{_NAME}$",                                  # short form for job.toml
          rf"dataset_download\(\s*['\"]{_NAME}['\"]")              # the snippet Kaggle's Download button copies


def kaggle_handle(data: str) -> str | None:
    """"owner/name" if `data` points at a Kaggle dataset, else None (a local folder)."""
    for form in _FORMS:
        m = re.search(form, (data or "").strip())
        if m:
            return f"{m[1]}/{m[2].rstrip('.')}"
    return None


def kaggle_problem(data: str) -> str | None:
    """Why a Kaggle link can't be used, or None."""
    if kaggle_handle(data) or "kaggle.com/" not in (data or ""):
        return None
    if re.search(r"kaggle\.com/(competitions|c)/", data):
        return ("Competition data needs a Kaggle sign-in, which gpuflare doesn't do. Download it from Kaggle, "
                "unzip it and choose that folder.")
    return "That Kaggle link isn't a dataset. A dataset link looks like kaggle.com/datasets/owner/name."

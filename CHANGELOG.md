# Changelog

What changes for someone who installs the package. Every update to the project, by keyword, is on the website's [Update History](https://qccd.academy/history/).

The package follows [semantic versioning](https://semver.org/). Until 1.0, a minor version may change the Python interface.

## Unreleased

- The project's new home is [QCCDStudio/qccdstudio](https://github.com/QCCDStudio/qccdstudio). Old links keep working.
- Python 3.10, 3.11 and 3.12 read every file again.
- A fresh `pip install -e ".[agent]"` has a working BP-OSD decoder again (`ldpc` is held below 3).
- `pip install -e ".[site]"` brings what the website build needs.

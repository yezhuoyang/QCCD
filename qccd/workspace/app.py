"""`Workspace` = the design core + collaboration + results + runs + the logical error rate and the
Compiler board + agent reviews on this computer + the official leaderboard (publications) + files
saved for the person (exports), as one application object."""

from __future__ import annotations

from .collab import CollabMixin
from .core import WorkspaceCore, WorkspaceError, new_id
from .exports import ExportsMixin
from .goal3tasks import TasksMixin
from .publications import PublicationsMixin
from .qecjobs import QecMixin
from .results import ResultsMixin
from .reviews import ReviewsMixin
from .runs import RunsMixin

__all__ = ["Workspace", "WorkspaceError", "new_id"]


class Workspace(CollabMixin, ResultsMixin, RunsMixin, QecMixin, ReviewsMixin, PublicationsMixin, ExportsMixin, TasksMixin,
                WorkspaceCore):
    """The application layer every door (Studio, MCP, CLI, file import) calls."""

    def _after_init(self) -> None:
        self._results_init()

    def __init__(self, root, *, release_dirs=None, recover: bool = False):
        super().__init__(root, release_dirs=release_dirs, recover=recover)

    def close(self) -> None:
        self._closed = True               # stops the cancellation watchers before the database closes
        self._reviews_close()
        try:
            self._pool.shutdown(wait=False, cancel_futures=True)
        except Exception:
            pass
        super().close()

import pytest

from app.config import Settings
from app.context import Context
from app.db import init_db, session_scope


@pytest.fixture()
def settings(tmp_path):
    return Settings(
        _env_file=None,
        database_url=f"sqlite:///{tmp_path}/test.db",
        output_dir=tmp_path / "out",
        video_width=216,
        video_height=384,
        video_fps=8,
        distill_every_n_feedback=2,
    )


@pytest.fixture()
def ctx(settings):
    init_db(settings.database_url)
    return Context.build(settings, dry_run=True)


@pytest.fixture()
def session(ctx):
    with session_scope() as s:
        yield s

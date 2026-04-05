from pathlib import Path

from companion.config import Settings
from companion.tools.filesystem_tools import FilesystemTools


def test_list_allowed_roots(tmp_path: Path) -> None:
    settings = Settings(
        allowed_roots=[str(tmp_path)],
        lm_studio_chat_model="chat-model",
        lm_studio_embed_model="embed-model",
    )
    tools = FilesystemTools(settings)
    assert tools.list_allowed_roots() == [str(tmp_path.resolve())]

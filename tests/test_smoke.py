"""冒烟测试：确认包能导入、解释器版本正确。"""

import sys

import agent_dev


def test_package_importable() -> None:
    """包能被正常导入，且版本号与 pyproject.toml 一致。"""
    assert agent_dev.__version__ == "0.1.0"


def test_python_version() -> None:
    """运行环境是 Python 3.11+。"""
    assert sys.version_info >= (3, 11)

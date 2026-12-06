"""ScienceGym: Executable paper-to-robot laboratory manipulation benchmark."""
from sciencegym.env.sciencegym_env import ScienceGymEnv, make_env
from sciencegym.schema.paper_compiler import compile_paper, list_available_papers
from sciencegym.embodiments.catalog import list_embodiments
from sciencegym.backends import list_backends

__all__ = [
    'ScienceGymEnv',
    'make_env',
    'compile_paper',
    'list_available_papers',
    'list_embodiments',
    'list_backends',
]

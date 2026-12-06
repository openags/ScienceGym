from sciencegym.backends.base import RuntimePhysicsAudit, SimBackend
from sciencegym.backends.kinematic_backend import KinematicBackend
from sciencegym.backends.mujoco_backend import MuJoCoBackend
from sciencegym.backends.isaacsim_backend import IsaacSimBackend

BACKEND_REGISTRY = {
    'kinematic': KinematicBackend,
    'mujoco': MuJoCoBackend,
    'isaacsim': IsaacSimBackend,
}


def list_backends() -> list[str]:
    return sorted(BACKEND_REGISTRY)


def create_backend(name: str, **kwargs) -> SimBackend:
    if name not in BACKEND_REGISTRY:
        raise KeyError(f'Unknown backend={name!r}. Valid: {list_backends()}')
    return BACKEND_REGISTRY[name](**kwargs)


__all__ = [
    'RuntimePhysicsAudit',
    'SimBackend',
    'KinematicBackend',
    'MuJoCoBackend',
    'IsaacSimBackend',
    'create_backend',
    'list_backends',
]

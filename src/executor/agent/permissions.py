"""Shared filesystem permissions for bounded execution agents."""

from collections.abc import Sequence

from deepagents import FilesystemPermission

from executor.workspace import ExecutionWorkspace

DEFAULT_SKILLS_PATH = "/skills"


def filesystem_permissions(
    workspace: ExecutionWorkspace,
    *,
    skill_names: Sequence[str] = (),
    allow_memory_write: bool = True,
    allow_resources: bool = True,
) -> list[FilesystemPermission]:
    """Return fail-closed model-initiated workspace permissions."""

    resources_path = "/" + workspace.resources_directory.relative_to(
        workspace.root
    ).as_posix()
    memory_path = "/" + workspace.memory_path.relative_to(
        workspace.root
    ).as_posix()
    history_path = "/" + workspace.history_path.relative_to(
        workspace.root
    ).as_posix()
    agents_path = "/" + workspace.agents_directory.relative_to(
        workspace.root
    ).as_posix()
    complete_marker_path = "/" + workspace.complete_marker_path.relative_to(
        workspace.root
    ).as_posix()
    skill_paths: list[str] = []
    if skill_names:
        skill_paths.append(DEFAULT_SKILLS_PATH)
    for name in skill_names:
        skill_path = f"{DEFAULT_SKILLS_PATH}/{name}"
        skill_paths.extend([skill_path, f"{skill_path}/**"])
    readable_paths = [memory_path, history_path, *skill_paths]
    if allow_resources:
        readable_paths.extend([resources_path, f"{resources_path}/**"])
    permissions = [
        FilesystemPermission(
            operations=["read"],
            paths=readable_paths,
            mode="allow",
        ),
        FilesystemPermission(
            operations=["read"],
            paths=[
                agents_path,
                f"{agents_path}/**",
                complete_marker_path,
            ],
            mode="deny",
        ),
        FilesystemPermission(
            operations=["read"],
            paths=["/**"],
            mode="deny",
        ),
    ]
    if allow_memory_write:
        permissions.append(
            FilesystemPermission(
                operations=["write"],
                paths=[memory_path],
                mode="allow",
            )
        )
    permissions.extend(
        [
            FilesystemPermission(
                operations=["write"],
                paths=[
                    agents_path,
                    f"{agents_path}/**",
                    complete_marker_path,
                ],
                mode="deny",
            ),
            FilesystemPermission(
                operations=["write"],
                paths=["/**"],
                mode="deny",
            ),
        ]
    )
    return permissions

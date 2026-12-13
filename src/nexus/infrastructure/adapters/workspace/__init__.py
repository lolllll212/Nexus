"""Workspace adapters - disposable checkouts for isolated command runs."""

from nexus.infrastructure.adapters.workspace.git_worktree import GitWorktreeSandbox

__all__ = ["GitWorktreeSandbox"]
